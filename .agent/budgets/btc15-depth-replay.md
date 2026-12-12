# btc15-depth-replay
Limits of 8 iterations, 360 active minutes and zero purchases.
1. Plan, issue #47 and isolation. 0 failed cycles, 3 active minutes, $0.
2. Archive reader and UI. Initial TypeScript check found findLastIndex needs ES2023. Replaced with ES2022 methods. 1 failed cycle, 9 active minutes, $0.
3. UI and paper outcomes implemented. TypeScript, production build and all 24 existing tests passed. 1 failed cycle total, 10 active minutes, $0.
4. Expanded suite passed 28/29. The new forecast test chose a timestamp after the first report. 2 failures total, 13 active minutes, $0. Corrected a prior-plan threshold copied after scope approval. All 123 Python tests and npm audit passed.
5. Corrected the forecast boundary assertion. All 29 Node tests in both profiles and both browser profiles passed. Inspected desktop, phone and paper history. Two failed cycles total, 16 active minutes, $0.
6. Adversarial review, response cap, receipt limits and final UI checks. Both browser suites, both terminal test profiles, lint, build and loopback smoke passed. Total 6 iterations, 2 failed checks, 19 active minutes, estimated incremental cost $0.
