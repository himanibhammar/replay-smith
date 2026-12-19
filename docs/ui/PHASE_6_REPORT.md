# Phase 6 report: regression-test workspace and fault localization

## What was built
- `GET /api/ui/analyses/{id}/tests` and `/localization`.
- **Regression Tests** screen: verification status, discriminating (buggy fails, fixed passes) result, run counts, flakiness, quality, source with line numbers, download. "Validated" is shown only when verification is SUCCESS and the test discriminates; generation alone is never shown as validation. For BUG-001 the canonical test is shown (sha256 begins f0a0cd6c, unchanged). For BUG-002 and BUG-003 the generated file was a temporary file that was not kept, so the screen says the source is not kept. Test execution from the UI is deliberately not offered (it would start the reference app); the reason is stated.
- The synthesis caveat is shown: v2 graph leaves unresolved `{{value...}}` placeholders; synthesis is evaluated with the v1 ingest.
- **Fault Localization** screen (BUG-001): file list, source viewer with ranked statements shaded by Ochiai score, ranking list, evidence panel (ef, ep, nf, np, the formula worked out, failing and passing executions), previous/next navigation, evidence base, and an explicit "Ties are not answers" warning (15 statements share the top score). BUG-002/003: only the summary was stored, so only the summary is shown, with no source view.

## Safety
- Ground truth is never read: `known_defect_evaluation`, `tie_aware_evaluation` and `is_defect_distinguishable` are not returned (tests assert this).
- The seeded-bug annotation comments in the reference source are replaced with a placeholder, including every continuation line of a multi-line comment, and the context windows are taken from the whole-file result. A screenshot review found continuation lines leaking in the first version; fixed and covered by a test.
- The source reader is confined to `demo-shop/src/**/services/` with path-traversal protection.

## Gaps
- The localized source files still contain the (buggy) code under test, as a localization view must; only the annotations are hidden.
- Localization exists only for BUG-001 in full.
