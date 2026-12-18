# This directory is a superseded run (kept for the record)

Its synthesis stage is invalid: the harness glue (`scripts/taskboard_pipeline.py`) did not set `DEMOSHOP_PASSWORD`, which the generated tests read for login; the synthesis test runner then defaulted it
to DemoShop's password (`test_runner.py:64-65`), so the tests could not log in to TaskBoard on either variant. All 30 workloads therefore report `FALSE_FAILURE` for a harness reason.
The other stages (replay, ReplayDD, Necessity Map) do not use that variable and are unaffected. The corrected full re-run is in `../run_v2/`. Fixed in the glue only (no pipeline code changed).
