"""An emulated drive: a block device served by this process, with a volatile cache and faults the test chooses.

The device is an NBD device of the kernel whose other end is a thread here. A write without FUA goes into the
cache, a flush makes the whole cache durable, a write with FUA is durable when it completes. Every request is
numbered and kept with its data, so a test can say what happens to one of them, see Fault, and have the state of
the drive after any of them, see state_after. A loss of power leaves of the cache the sectors the test names; a
restart of the host leaves the drive as it was. This is what dm-flakey, dm-dust and dm-log-writes cannot do: refuse
the request chosen, drop a part of the cache at a refused flush, and keep the cache while the driver goes.
"""

import errno
import fcntl
import os
import socket
import struct
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass

from harness import SECTOR_SIZE, run

# linux/nbd.h
NBD_SET_SOCK, NBD_SET_BLKSIZE, NBD_DO_IT, NBD_CLEAR_SOCK = 0xAB00, 0xAB01, 0xAB03, 0xAB04
NBD_SET_SIZE_BLOCKS, NBD_DISCONNECT, NBD_SET_FLAGS = 0xAB07, 0xAB08, 0xAB0A
NBD_FLAGS = 1 << 0 | 1 << 2 | 1 << 3  # has flags, sends flushes and FUA
REQUEST = struct.Struct(">IHH8sQI")
REPLY = struct.Struct(">II8s")
REQUEST_MAGIC, REPLY_MAGIC = 0x25609513, 0x67446698
COMMANDS = {0: "read", 1: "write", 2: "disconnect", 3: "flush"}
COMMAND_FUA = 1 << 0
START_SECONDS = 10


@dataclass
class Fault:
    """What happens to a request instead of what it asks for.

    error: it completes with EIO. lands: a write reaches the drive all the same; without error and without lands
    the write is lost, acknowledged. drops: of a flush refused, whether the cache loses a sector; what it keeps the next
    flush makes durable.
    """

    error: bool = True
    lands: bool = False
    drops: object = None


@dataclass
class Request:
    index: int
    op: str  # "read", "write" or "flush"
    sector: int
    sectors: int
    fua: bool = False
    data: bytes = b""  # of a write
    fault: Fault | None = None

    def covers(self, sector):
        return self.sector <= sector < self.sector + self.sectors


class State:
    """What a drive holds: the medium, and the cache as the sectors written and not flushed."""

    def __init__(self, medium, cache=()):
        self.medium = bytearray(medium)
        self.cache = dict(cache)

    def copy(self):
        return State(self.medium, self.cache)

    def read(self, sector, count=1, durable=False):
        data = bytearray(self.medium[sector * SECTOR_SIZE : (sector + count) * SECTOR_SIZE])
        if not durable:
            for at in self.cache.keys() & set(range(sector, sector + count)):
                data[(at - sector) * SECTOR_SIZE : (at - sector + 1) * SECTOR_SIZE] = self.cache[at]
        return bytes(data)

    def _land(self, sector):
        self.medium[sector * SECTOR_SIZE : (sector + 1) * SECTOR_SIZE] = self.cache.pop(sector)

    def apply(self, request):
        """Does what the request did to the drive, its fault included."""
        fault = request.fault
        if request.op == "write" and (not fault or fault.lands):
            for i in range(request.sectors):
                self.cache[request.sector + i] = request.data[i * SECTOR_SIZE : (i + 1) * SECTOR_SIZE]
                if request.fua:
                    self._land(request.sector + i)
        elif request.op == "flush" and not fault:
            self.lose_power(lambda sector: True)
        elif request.op == "flush" and fault.drops:
            for sector in [sector for sector in self.cache if fault.drops(sector)]:
                del self.cache[sector]

    def lose_power(self, keeps=lambda sector: False):
        """Leaves on the medium the sectors of the cache that keeps names, and empties the cache."""
        for sector in list(self.cache):
            if keeps(sector):
                self._land(sector)
        self.cache.clear()


@dataclass
class Recording:
    """The requests a drive took, and the state it was in before the first of them."""

    base: State
    requests: list

    def state_after(self, index):
        """The state after the request of that number, or before the first for -1."""
        state = self.base.copy()
        for request in self.requests[: index + 1]:
            state.apply(request)
        return state


class Drive:
    """A drive of some sectors, zeroed, as the block device `path`; close() takes it away.

    faults is asked of each request, under the lock of the drive, and returns a Fault or None. requests holds
    those since the start or the last forget(), in the order the drive took them.
    """

    def __init__(self, sectors, path="/dev/nbd0"):
        self.path = path
        self.sectors = sectors
        self.faults = lambda request: None
        self.requests = []
        self._lock = threading.RLock()
        self._state = State(bytes(sectors * SECTOR_SIZE))
        self._base = self._state.copy()
        self._broken = None
        run("modprobe", "nbd", "max_part=0")
        # Over TCP: under a UNIX socket lockdep reports a cycle of locks of the kernel alone, and turns itself off
        with socket.create_server(("127.0.0.1", 0)) as server:
            there = socket.create_connection(server.getsockname())
            self._here, _ = server.accept()
        for end in (self._here, there):
            end.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._there = there
        self._fd = os.open(path, os.O_RDWR)
        fcntl.ioctl(self._fd, NBD_CLEAR_SOCK)
        fcntl.ioctl(self._fd, NBD_SET_SOCK, there.fileno())
        fcntl.ioctl(self._fd, NBD_SET_FLAGS, NBD_FLAGS)
        fcntl.ioctl(self._fd, NBD_SET_BLKSIZE, SECTOR_SIZE)
        fcntl.ioctl(self._fd, NBD_SET_SIZE_BLOCKS, sectors)
        self._threads = [threading.Thread(target=target, daemon=True) for target in (self._serve, self._attach)]
        for thread in self._threads:
            thread.start()
        self._wait_until_ready()

    def _queue(self, name, value=None):
        path = f"/sys/block/{os.path.basename(self.path)}/queue/{name}"
        if value is None:
            with open(path) as f:
                return f.read().strip()
        with open(path, "w") as f:
            f.write(value)
        return value

    def _size(self):
        with open(f"/sys/block/{os.path.basename(self.path)}/size") as f:
            return int(f.read())

    def _wait_until_ready(self):
        deadline = time.monotonic() + START_SECONDS
        # The attributes of the queue are still those of the drive before until the size is that of this one
        while (self._size(), self._queue("write_cache"), self._queue("fua")) != (self.sectors, "write back", "1"):
            assert time.monotonic() < deadline and not self._broken, f"{self.path} did not start: {self._broken}"
            time.sleep(0.01)
        # Each bio of the driver is a request of its own. The scheduler stays: lockdep reports its change too
        self._queue("nomerges", "2")

    def _attach(self):
        """Holds the device up until it is disconnected: the ioctl returns only then."""
        try:
            fcntl.ioctl(self._fd, NBD_DO_IT)
        except OSError as error:
            self._broken = self._broken or error

    def _receive(self, size):
        data = bytearray()
        while len(data) < size:
            piece = self._here.recv(size - len(data))
            if not piece:
                raise ConnectionError("the kernel closed the connection")
            data += piece
        return bytes(data)

    def _serve(self):
        try:
            while True:
                magic, flags, command, cookie, offset, length = REQUEST.unpack(self._receive(REQUEST.size))
                assert magic == REQUEST_MAGIC, f"not a request: {magic:#x}"
                op = COMMANDS[command]
                if op == "disconnect":
                    return
                assert offset % SECTOR_SIZE == 0 and length % SECTOR_SIZE == 0
                data = self._receive(length) if op == "write" else b""
                error, reply = self._take(op, offset // SECTOR_SIZE, length // SECTOR_SIZE,
                                          bool(flags & COMMAND_FUA), data)
                self._here.sendall(REPLY.pack(REPLY_MAGIC, error, cookie) + reply)
        except Exception as error:  # the test sees it at close(), its own I/O fails until then
            self._broken = error
            self._here.close()

    def _take(self, op, sector, sectors, fua, data):
        with self._lock:
            request = Request(len(self.requests), op, sector, sectors, fua, data)
            request.fault = self.faults(request)
            self.requests.append(request)
            self._state.apply(request)
            if request.fault and request.fault.error:
                return errno.EIO, b""
            return 0, self._state.read(sector, sectors) if op == "read" else b""

    def close(self):
        """Disconnects the device. Fails if the drive itself broke, as its answers were errors since."""
        for command in (NBD_DISCONNECT, NBD_CLEAR_SOCK):
            fcntl.ioctl(self._fd, command)
        for thread in self._threads:
            thread.join(START_SECONDS)
        os.close(self._fd)
        self._here.close()
        self._there.close()
        assert not any(thread.is_alive() for thread in self._threads), "the drive did not stop"
        if self._broken:
            raise RuntimeError("the emulated drive broke") from self._broken

    def forget(self):
        """Forgets the requests so far; the numbers start again at 0, from what the drive holds now."""
        with self._lock:
            self.requests = []
            self._base = self._state.copy()

    def state(self):
        with self._lock:
            return self._state.copy()

    def recording(self):
        """What the drive took since the start or the last forget(), which a later forget() leaves alone."""
        with self._lock:
            return Recording(self._base, list(self.requests))

    def state_after(self, index):
        return self.recording().state_after(index)

    def put(self, state):
        """Puts the drive into a state, and forgets the requests."""
        with self._lock:
            self._state = state.copy()
            self.forget()

    @contextmanager
    def host_gone(self, state=None):
        """The host goes at once: nothing it sends in the block, as it takes the driver down, counts, faults included.
        After it the drive is as it was, or in the state given."""
        state = state or self.state()
        faults, self.faults = self.faults, lambda request: None
        try:
            yield
        finally:
            self.put(state)
            self.faults = faults
