
## Research clock #73
Offline stage A adds a bounded round and private audit for future operators. No change to existing jobs. Revert in reverse stage order.
Run python -m pytest tests/test_btc15_clock.py -q using injected child processes. Stage A passed 249 tests including a three-stall round in under 4.5 seconds. No network requested.
