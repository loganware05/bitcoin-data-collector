# BTC15 capture and replay
Started 2026-12-14 18:39 UTC. Limits 8 iterations, 2 failed cycles, 360 active minutes, zero purchases.
1. Approved scope, issue #55, registry, checkpoint, protocol and offline design. No failed cycles or spend.
2. Journal, transport and replay. 11 focused tests passed. Review aligned receipt order with original P1. No spend.
3. Full suite 179 passed, 1 failed. First failed cycle. Found a gap sample paired to a replacement book. NorthStar review flagged five imports and one cleanup handler.
4. Fixed gap handling and narrowed socket cleanup. 13 focused and 180 total passed. Reviewed final diff and NorthStar recheck. 1 failed cycle cumulative, 7 active minutes, no purchases.
