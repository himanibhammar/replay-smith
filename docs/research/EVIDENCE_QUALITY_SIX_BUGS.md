# Evidence quality for the six known bugs (Prompt 32, Task E)

2026-12-19. Computed by `scripts/evidence_quality_report.py` from stored records (`storage/research/evidence_quality_six_bugs.{json,md}`). **No flag was retuned**; the control-dependence localization flag is the Prompt 31 one, used as it was. Development data only (TaskBoard: the first 3 workloads per bug).

| bug | flag set | C0 tokens | C1 tokens | C1 contains defect | visible test discriminates | defect rank interval (tie) | leaks |
|---|---|---|---|---|---|---|---|
| BUG-001 | off (27D, frozen) | 319 | 861 | yes | yes | [1, 15] (15) | 0 |
| BUG-001 | control-dep. only | n/r | n/r | n/r | n/r | [1, 17] (17) regression | n/r |
| BUG-002 | off | 239 | 515 | yes | no (asserts nothing about the step; 27D) | [5, 17] (13) | 0 |
| BUG-002 | control-dep. only | n/r | n/r | n/r | n/r | [1, 5] (5) | n/r |
| BUG-003 | off | 258 | 637 | **no** | no | defect not ranked | 0 |
| BUG-003 | control-dep. only | n/r | n/r | n/r | n/r | [6, 79] (74) | n/r |
| TB-001 | off | 356-402 | 774-855 | **0/3** | 0/3 | [4, 11] (8) | 0 |
| TB-001 | null-safe + control-dep | same | 774-855 | **0/3** | **3/3** | [5, 12] (8) | 0 |
| TB-002 | off | 351-367 | 818-893 | **0/3** | 0/3 | [13, 24] (12) | 0 |
| TB-002 | null-safe + control-dep | same | 818-893 | **0/3** | **3/3** | [14, 24] (11) | 0 |
| TB-003 | off | 320-362 | 718-775 | **0/3** | 3/3 | [3, 16] (14) | 0 |
| TB-003 | null-safe + control-dep | same | 718-775 | **0/3** | 3/3 | [1, 3] (3) | 0 |

"n/r" = not rebuilt: the DemoShop C1 specs with the new flags were not regenerated (they are sealed by the v4 ablation freeze; a rebuilt spec would need a v5 freeze). The row only reports the Prompt 31 localization result.

## Findings
* **The null-safe synthesis fix works end to end on TaskBoard:** the visible test now discriminates in 3/3 workloads for TB-001/TB-002 (was 0/3). Before this, the C1 "failing test" section was present but circular for those bugs.
* **It does not change `evidence_contains_defect`: C1 names the defect's function in 0/3 workloads for every TaskBoard bug**, with or without the flags (the control-dependence flag only moves TB-003's tie group from 14 to 3 and does not make the named location correct). C1 contains the defect for BUG-001 and BUG-002 only.
* **Value-flow v2 must not be combined with synthesis as it stands.** With the v2 graph, the generated tests contain unresolved `{{value...}}` placeholders in request URLs and every synthesis is FALSE_FAILURE (`run_v3_flags`: 0/3 for TB-001/TB-002 despite null-safe). Evidence is built from the v1 ingest. The fix would be in the synthesizer's request builder (not a sealed file, but a pipeline change) and was not attempted.
* **Leak scan:** 0 findings in every spec built.
* **Token sizes:** C1 is about 2.2-2.6 times C0 (515-933 vs 239-402 estimated tokens), well inside the 2500-token budget.

## What this implies for the real ablation (expectation, not a result)
C1 helps only if the agent can use evidence that points at the right place or gives a discriminating visible test. On the DemoShop bugs that carry the sealed v4 specs, C1 contains the defect for 2 of 3 bugs (BUG-003 does not); on any TaskBoard-like application the present pipeline's C1 would not contain the defect in the cases measured here. So the expected C0 vs C1 difference is **small to moderate on BUG-001/BUG-002, likely none on BUG-003**, and the C2 arm (oracle location) is what will show how much of any gap is localization. The stratification by `evidence_contains_defect` pre-registered in the protocol is therefore essential: the pooled C1 effect will mostly measure localization quality, not evidence quality. Nothing here is evidence about agent success; no model has been run.
