# TaskBoard generalization run (existing pipeline, no tuning)

Per bug: 10 seeded workflows recorded on the buggy app. Stages: replay, ReplayDD, Necessity Map, regression synthesis (per workflow); localization (once per bug, workload independent scenarios); C0/C1/C2 spec building and leak scan. No repair step.

## TB-001

- ground-truth defect: `src/task_board/services.py` function `project_summary()` line(s) [54]
- replay reproduced: **10/10** workflows
- ReplayDD ok: 10/10; mean steps 15.3->7.0; kept set equals the essential set exactly in **10/10**; 1-minimal verified 10/10
- Necessity Map ok: 10/10; ground-truth trigger labelled TRIGGER in **0/10** (any TRIGGER label: 0); noise recall 1.0; setup recall 1.0
- regression synthesis ok: 10/10; verification outcomes {'FALSE_FAILURE': 10}; discriminating visible tests: **0/10**
- localization: status OK, top1 `task_board/services.py:13`, top tie group 3, defect rank interval [4, 11], defect in top tie group: False, discrimination LOW
- specs built (C0/C1/C2): {'C0': 10, 'C1': 10, 'C2': 10}; leak findings: 0; C1 has failing-test section in 10/10
- `evidence_contains_defect` (named function contains the defect): C1 **0/10**, C2 10/10 (file only: C1 10, C2 10)

## TB-002

- ground-truth defect: `src/task_board/services.py` function `reassign()` line(s) [103]
- replay reproduced: **10/10** workflows
- ReplayDD ok: 10/10; mean steps 16.4->8.3; kept set equals the essential set exactly in **3/10**; 1-minimal verified 8/10
- Necessity Map ok: 10/10; ground-truth trigger labelled TRIGGER in **0/10** (any TRIGGER label: 0); noise recall 0.773; setup recall 0.98
- regression synthesis ok: 10/10; verification outcomes {'FALSE_FAILURE': 10}; discriminating visible tests: **0/10**
- localization: status OK, top1 `task_board/api.py:163`, top tie group 12, defect rank interval [13, 24], defect in top tie group: False, discrimination LOW
- specs built (C0/C1/C2): {'C0': 10, 'C1': 10, 'C2': 10}; leak findings: 0; C1 has failing-test section in 10/10
- `evidence_contains_defect` (named function contains the defect): C1 **0/10**, C2 10/10 (file only: C1 0, C2 10)

## TB-003

- ground-truth defect: `src/task_board/services.py` function `create_task()` line(s) [73]
- replay reproduced: **10/10** workflows
- ReplayDD ok: 10/10; mean steps 15.0->6.0; kept set equals the essential set exactly in **10/10**; 1-minimal verified 10/10
- Necessity Map ok: 10/10; ground-truth trigger labelled TRIGGER in **0/10** (any TRIGGER label: 0); noise recall 0.888; setup recall 1.0
- regression synthesis ok: 10/10; verification outcomes {'SUCCESS': 10}; discriminating visible tests: **10/10**
- localization: status OK, top1 `task_board/services.py:9`, top tie group 2, defect rank interval [3, 16], defect in top tie group: False, discrimination LOW
- specs built (C0/C1/C2): {'C0': 10, 'C1': 10, 'C2': 10}; leak findings: 0; C1 has failing-test section in 10/10
- `evidence_contains_defect` (named function contains the defect): C1 **0/10**, C2 10/10 (file only: C1 10, C2 10)

