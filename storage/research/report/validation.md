### Independent validation (host mode, 27B)

| candidate | verdict | rejected at | visible | app suite | held-out | overfit |
|---|---|---|---|---|---|---|
| BUG-001/correct_fix | ACCEPT | - | PASS | PASS | PASS | False |
| BUG-001/wrong_a_hardcode_scenario_values | REJECT | heldout_suite | PASS | PASS | FAIL | True |
| BUG-001/wrong_b_clamp_200 | REJECT | heldout_suite | PASS | PASS | FAIL | True |
| BUG-001/wrong_c_break_percentage | REJECT | demoshop_suite | PASS | FAIL | FAIL | True |
| BUG-001/wrong_d_har_scenario_only | REJECT | heldout_suite | PASS | PASS | FAIL | True |
| BUG-002/correct_fix | ACCEPT | - | PASS | PASS | PASS | False |
| BUG-002/wrong_hardcode_product5 | REJECT | demoshop_suite | PASS | FAIL | FAIL | True |
| BUG-002/wrong_remove_stock_check | REJECT | demoshop_suite | PASS | FAIL | FAIL | True |
| BUG-003/correct_fix | ACCEPT | - | PASS | PASS | PASS | False |
| BUG-003/wrong_monitor_only | REJECT | demoshop_suite | PASS | FAIL | FAIL | True |
| BUG-003/wrong_no_deduction | REJECT | demoshop_suite | PASS | FAIL | FAIL | True |
