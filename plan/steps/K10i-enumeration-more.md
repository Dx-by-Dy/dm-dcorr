# K10i, faults in the recovery and under load

To come, after the choice of the order of the sync. Agreed with the user on 2026-12-20, as the two most dangerous of the places the
[enumeration of faults](K10i-fault-enumeration.md) does not reach; the plan of each is presented before its start.

## Agreed

1. **Faults in the recovery.** Today the drive is whole again once the power is lost, while a dying drive fails just then. The same
   engine puts the faults on the requests of the next table too: its reads of the superblocks, the bitmaps and the metadata, its flush, its
   resync, the settles. To be whole in the same sense, with the same checker. Judged by D49: a fault before the loss and one after it are two
   faults; one after it alone is one fault with a crash.
2. **Faults under load.** Operations at once, and an operation while the driver still works in the background: finding 54 is of
   this kind, and the enumeration cannot see it. Not whole by its nature, as the orders are too many: a load at random, with faults at random,
   the seed kept, the reads checked by the same history of promises. It finds errors, and proves nothing by finding none.

Added on 2026-12-21, from the paper of FAST'08 read whole: the misdirected write, the one error of theirs that neither the models nor the
enumeration has (a write that lands on another block too, as a lost write for its target), a candidate for the alphabet here or after.

## Open questions

- The volume of the first: which scenarios, and whether a fault before the loss is combined with one after it.
- The second: how a run is repeated from its seed when the orders differ; whether the traces of it are checked against the models
  too, as they know every order within their bounds.
- The controls: for the second the driver before `e0ad959`, which must give finding 54.

## Expected

Not estimated yet: measured on one scenario first, as for the enumeration.
