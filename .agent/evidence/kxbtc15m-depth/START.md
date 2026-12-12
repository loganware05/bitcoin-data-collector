# P1 capture deployment · December 10

The host monitor wrote a matched decision and bilateral book at 06:07:35 UTC during pre-cohort verification. The decision used the CF Benchmarks index. Index-to-book receipt skew was 0.547 seconds. The REST book returned fixed-point dollar prices and fractional contract quantities. It supplied no exchange-origin timestamp in this sample. The CF index supplied a millisecond source timestamp. Raw payloads are retained on the host. The 192-window coverage gate uses only observations within the registered cohort.

Rollback backup and trial plist reside under ~/.local/share/northstar-depth-41/. Final scoring and rollback verification are scheduled for December 12 at 06:30 UTC.

NorthStar reported seven import-boundary findings (four distinct names, three repeated). Runtime import checks and the full suite verified that the module alias scanner, two ticker constants and _clamp_poll exist. The checker inferred incomplete exports. An incidental assertion incorrectly expected the opt-in series in the default ticker tuple; the defaults remain KXBTC and KXBTCD. The companion exception handler was narrowed and the suite and review rerun.
