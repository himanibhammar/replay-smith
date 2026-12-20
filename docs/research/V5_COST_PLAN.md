# v5 cost plan and the E8 policy proposal (estimates; nothing frozen, nothing run)

All costs below are **locally computed, not Google-verified**. They are produced by `scripts/v5_cost_table.py` from the append-only ledger, the frozen price entry (`gemini-3.8-flash`, USD 0.75 input / 3.75 output per 1M tokens until 2026-12-31; Google lists 1.50 / 7.50 from 2027-01-01) and FX 93.0431, and are **not** a measurement of v5 attempts: no v5 model request has been made.

## Inputs

- Ledger spend so far: INR 37.43668 (46 reconciled requests + 1 usage-logging probe). Usable budget = 250 x 0.9 - spent = **INR 187.56**.
- v4 measured per request (45 ablation requests): 9,336 input / 514 output tokens, mean INR 0.8307 per attempt.
- v5 input per attempt = tokens of the files given to Aider (estimator, bytes/3: HB-001 9,794; HB-002 6,147; HB-003 7,017; HB-004 9,162) + the task package (measured sizes below) + **2,000 tokens Aider overhead (an assumption, not measured)**.
- v5 output = v4 mean (514), with a 2x sensitivity because the v5 fixes span two files. Thinking tokens: the one probe returned none, but whether they are billed and hidden is **unresolved**; the 1.5 multiplier is the owner's conservative cover.
- Measured package sizes (estimated tokens): C0 224-283, C0R 465-611, C1 819-1,071 (HB-001 1071, HB-002 885, HB-003 873, HB-004 819). All inside the budgets C0 <= 900, C0R <= 2200, C1 <= 3800.
- Main-study mean uses HB-001..003 (the actual selection is made by the pilot), pilot = 4 bugs x 4 C0 attempts = 16.

## Plan cost table (plan cost = mean attempt cost x 1.5 x attempts; main shown after reserving the pilot cost)

| price | output | K | pilot (n, INR) | main (n, INR) | total INR | usable | fits |
|---|---|---|---|---|---|---|---|
| intro price (to 2026-12-31) | output = v4 mean | 4 | 16, 21.5037 | 36, 48.2072 | 69.71 | 187.5633 | yes |
| intro price (to 2026-12-31) | output = v4 mean | 5 | 16, 21.5037 | 45, 60.259 | 81.76 | 187.5633 | yes |
| intro price (to 2026-12-31) | output = v4 mean | 6 | 16, 21.5037 | 54, 72.3107 | 93.81 | 187.5633 | yes |
| intro price (to 2026-12-31) | output = v4 mean | 7 | 16, 21.5037 | 63, 84.3625 | 105.87 | 187.5633 | yes |
| intro price (to 2026-12-31) | output = 2x v4 mean | 4 | 16, 25.8042 | 36, 57.8832 | 83.69 | 187.5633 | yes |
| intro price (to 2026-12-31) | output = 2x v4 mean | 5 | 16, 25.8042 | 45, 72.354 | 98.16 | 187.5633 | yes |
| intro price (to 2026-12-31) | output = 2x v4 mean | 6 | 16, 25.8042 | 54, 86.8248 | 112.63 | 187.5633 | yes |
| intro price (to 2026-12-31) | output = 2x v4 mean | 7 | 16, 25.8042 | 63, 101.2956 | 127.1 | 187.5633 | yes |
| 2027 price (2x) | output = v4 mean | 4 | 16, 43.0075 | 36, 96.4143 | 139.42 | 187.5633 | yes |
| 2027 price (2x) | output = v4 mean | 5 | 16, 43.0075 | 45, 120.5179 | 163.53 | 187.5633 | yes |
| 2027 price (2x) | output = v4 mean | 6 | 16, 43.0075 | 54, 144.6215 | 187.63 | 187.5633 | NO |
| 2027 price (2x) | output = v4 mean | 7 | 16, 43.0075 | 63, 168.7251 | 211.73 | 187.5633 | NO |
| 2027 price (2x) | output = 2x v4 mean | 4 | 16, 51.6084 | 36, 115.7664 | 167.37 | 187.5633 | yes |
| 2027 price (2x) | output = 2x v4 mean | 5 | 16, 51.6084 | 45, 144.708 | 196.32 | 187.5633 | NO |
| 2027 price (2x) | output = 2x v4 mean | 6 | 16, 51.6084 | 54, 173.6495 | 225.26 | 187.5633 | NO |
| 2027 price (2x) | output = 2x v4 mean | 7 | 16, 51.6084 | 63, 202.5911 | 254.2 | 187.5633 | NO |

Reading the table: at the intro price every K from 4 to 7 fits with room to spare (INR 70-127 total against 187.56). **From 2027-01-01 the price doubles:** K=4 fits in both output cases, K=5 fits only with the v4-mean output, K>=6 does not fit. So the study should run **before 2027-01-01**, or be sized to K=4, or be re-priced after Google's new price is re-verified (the price entry expires on 2026-12-31 by design and the proxy refuses to run after that).

## E8 policy proposal (needs owner approval before any freeze)

The v4 plan-level rule ("worst-case reservation per request x attempts <= allocation") was written for a 45-attempt plan: at INR 2.90 reserved per attempt and an INR 140 allocation it refuses any plan above 48 attempts, although the measured cost per attempt (INR 0.83 mean, 1.06 max) is a fraction of the reservation. The v5 pilot alone is 16 attempts and the main study 36-63, and larger files only raise the reservation. Proposal (`engine/experiment/policy_v5.py`, new module; v4 policy untouched, its hash is unchanged):

1. **Plan level (new):** pilot-measured mean cost per attempt x 1.5 x planned attempts must not exceed the usable budget (250 x 0.9 - ledger spend), after the pilot cost is reserved. The pilot supplies the measured mean (and the thinking-token answer, if the usage log shows it).
2. **Request level (unchanged):** the budget manager still reserves the worst case of every call against the remaining budget and the proxy refuses before the upstream, never retries, and trips the circuit breaker after two upstream failures. The worst-case rule still protects the money; only the plan-size gate changes.
3. Why: the v4 rule conflates "one request could cost this much" with "the plan will cost this much". Measured v4 costs were 2.7-3.5x below the reservation (max 1.06 and mean 0.83 against 2.90). Using measured cost x 1.5 keeps a conservative margin that is anchored in data instead of in the reservation.
4. Risk: the pilot mean could understate main-study cost (different bugs, different arms; C1 packages are larger). The 1.5 factor and the request-level reservation are the guards; the runner also keeps its stop conditions (budget below the next attempt's worst case plus margin, two consecutive infra failures, STOP file, expired price, hash mismatch).
5. Not decided here: K, the freeze, price/FX re-verification, and whether the thinking-token question must be settled first.
