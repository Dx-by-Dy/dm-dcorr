obj-m := dm-dcorr.o

dm-dcorr-objs := src/dm-dcorr.o src/log.o src/superblock.o src/data_crc.o src/read.o src/cache.o src/writeback.o src/parity.o src/sync.o src/metadata.o src/metadata_trail.o src/written.o src/bitmap.o src/stripe_log.o src/gf.o src/new_parity.o src/rebuild.o

# The tracepoints, src/trace.h, are included by define_trace.h from the include path
ccflags-y += -I$(src)/src

ifdef DCORR_DEBUG_ENABLED
    ccflags-y += -DDCORR_DEBUG_ENABLED
endif

# The smallest pools, see src/pools.h: make small, or deploy/vm.sh reinit -s
ifdef DCORR_SMALL_POOLS
    ccflags-y += -DDCORR_SMALL_POOLS
endif

KDIR := /lib/modules/$(shell uname -r)/build
PWD  := $(shell pwd)

# The checks run only in the development VM, through deploy/vm.sh check: on the host they would leave
# objects in the tree and check without the sparse the VM has. A user builds the driver with plain make.
IN_VM := $(shell systemd-detect-virt --vm --quiet 2>/dev/null && echo yes)
ifneq ($(IN_VM),yes)
ifneq ($(filter check,$(MAKECMDGOALS)),)
$(error Not in the VM: run deploy/vm.sh check)
endif
endif

# dcorrsetup, in userspace. The layout comes from src/dcorr-format.h, shared with the driver.
TOOL := tools/dcorrsetup
TOOL_CFLAGS := -std=gnu11 -O2 -Wall -Wextra -Werror -Isrc

all: $(TOOL)
	$(MAKE) -C $(KDIR) M=$(PWD) modules

tools: $(TOOL)

$(TOOL): tools/dcorrsetup.c src/dcorr-format.h
	cc $(TOOL_CFLAGS) -o $@ tools/dcorrsetup.c

debug: $(TOOL)
	$(MAKE) -C $(KDIR) M=$(PWD) modules DCORR_DEBUG_ENABLED=1

small: $(TOOL)
	$(MAKE) -C $(KDIR) M=$(PWD) modules DCORR_SMALL_POOLS=1

# Compiler warnings at W=1, sparse, the context analysis of Clang over the commands of that build
# (tools/context-analysis.py), and checkpatch. The project indents with 4 spaces and puts opening
# braces on their own line, so checkpatch's complaints about that are turned off.
CHECKPATCH_IGNORE := LEADING_SPACE,CODE_INDENT,OPEN_BRACE,SUSPECT_CODE_INDENT,SPDX_LICENSE_TAG

check: clean
	$(MAKE) -C $(KDIR) M=$(PWD) W=1 C=1 modules
	python3 tools/context-analysis.py $(KDIR) $(dm-dcorr-objs)
	cc $(TOOL_CFLAGS) -Wpedantic -o $(TOOL) tools/dcorrsetup.c
	perl $(KDIR)/scripts/checkpatch.pl --no-tree --terse --show-types --ignore $(CHECKPATCH_IGNORE) \
		--file src/*.c src/*.h tools/*.c

clean:
	$(MAKE) -C $(KDIR) M=$(PWD) clean
	rm -f $(TOOL)

.PHONY: all tools debug small check clean