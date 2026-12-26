---------------------------- MODULE TableEnding ----------------------------
(* What a dying drive refuses while a suspend writes back all there is. A    *)
(* flush refused before it is asked of the sync alone (SyncDroppedTwice.cfg) *)
(* and, one of them, with a change of the table (TableBatchHandedOver.cfg);  *)
(* two of them anywhere before it are too many states to end.                *)
EXTENDS Table

RefusedAsItEnds == n'.failures > n.failures => table = "ending"
=============================================================================
