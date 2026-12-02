# Captain decision packet · December 2, 2026

**Take-profit verdict: the tested five-contract rules missed the $1 net per market goal and lost money in the chronological holdout.** Keep the paper-only boundary. Distance is informative for pricing. Neither rule supports promotion.

| November 27–December 1 UTC | Distance | Distance plus velocity |
|---|---:|---:|
| Scheduled windows | 480 | 480 |
| Observed windows | 456 | 456 |
| Closed positions | 395 | 335 |
| Unresolved exits | 1 | 2 |
| Windows achieving $1 net | 158 (32.9%) | 141 (29.4%) |
| Rate conditional on entry | 39.9% | 41.8% |
| Closed positions losing money | 225 | 184 |
| Net on closed positions | −$133.32 | −$79.45 |
| Net per scheduled window, realized component | −$0.28 | −$0.17 |
| Worst closed position | −$2.65 | −$2.80 |
| Maximum realized drawdown | $133.32 | $100.31 |
| Hit rate with added latency and slippage | 24.0% | 21.7% |

Even assigning a success to every missing window and unresolved exit, the sampled-rule rates reach at most 38.1% and 34.8%. Forced one-contract sizing yielded zero $1 exits. Archived v7 recorded seven trades in eleven common earlier markets and zero $1 net exits at five contracts, totaling −$4.35 under the same fee scenario. The distance and velocity rules reached $1 in five and four of those markets. v7's distinct model, spot feed and faster polling limit direct comparisons.

**Pricing:** Mean within-contract rank correlation was +0.686 across 456 holdout contracts (day-resampled 95% interval 0.655–0.709). Within ±$20, the YES midpoint was 45–55¢ in 39.7% of sampled observations after giving contracts equal weight (interval 36.8–42.2%). At $15–25 below target, mean YES bid/ask was 40.5/41.4¢ and 29.8% were near even. At $15–25 above, it was 59.8/60.8¢ and 23.8% were near even. Beyond $25 in either direction only 4.9% were near even. See results.json for time and volatility strata. The synchronized archive had 554 Coinbase spot/index matches within ten seconds; median spot minus index was −$1.58.

**Prediction:** Adding trailing velocity reduced next-tick price-change RMSE from 6.77¢ to 6.36¢ across the holdout and from 11.86¢ to 11.58¢ in the final minute. Adding prior-market closing velocity reduced next-market opening RMSE from 3.321¢ to 3.307¢ on 413 held-out pairs. That observed rollover improvement is small. Five holdout days, missing depth and median sampling of 16.7 seconds limit inference.

**Phase A verdict:** Frozen inventory met the attempt floor (16 verified calendar days, 892 distinct labeled contracts). The original tick-coded diagnostic failed on 7,287 actionable observations (CPCV rejected 86.7% of splits, DSR 0). The first-actionable-per-contract after-cost settlement replay passed on 828 contracts (33.3% rejected, DSR ~1.0, holdout Brier 0.160). All matched labeled rows were verified, so the two source cohorts coincide. Joined outcomes span only eleven days. This is mixed retrospective evidence with sensitivity to the return definition. Keep promotion on hold pending forward replication. Phase A settlement returns and early-exit returns measure different strategies.

**Quality and operations:** See METHOD.md, results.json, coverage.csv, the four Phase A reports, TESTING.md and the NorthStar review report. Both scheduled paper clocks read day 16 on Dec 2. Hourly 30-day/OOS validation, weekly-retrain OOM issue #4, the Compass experiment handoff and the Sellbird cohort remain on the existing backlog. Revert this research PR to roll back. The source bundle is retained on the Captain's host.
