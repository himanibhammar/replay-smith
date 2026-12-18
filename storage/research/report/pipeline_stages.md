### Pipeline stages: DemoShop vs TaskBoard (counts are workflows ok/total for TaskBoard; single recorded workflow for DemoShop)

| app | bug | replay | ReplayDD | steps | triggers found | visible test discriminates buggy/fixed | defect rank interval |
|---|---|---|---|---|---|---|---|
| DemoShop | BUG-002 | REPRODUCED | OK | 5->2 | 0 | SUCCESS | [5, 17] |
| DemoShop | BUG-003 | REPRODUCED | OK | 7->4 | 0 | SUCCESS | not ranked |
| TaskBoard | TB-001 | 10/10 | 10/10 | 15.3->7.0 | 0 | 0/10 | [4, 11] |
| TaskBoard | TB-002 | 10/10 | 10/10 | 16.4->8.3 | 0 | 0/10 | [13, 24] |
| TaskBoard | TB-003 | 10/10 | 10/10 | 15.0->6.0 | 0 | 10/10 | [3, 16] |
