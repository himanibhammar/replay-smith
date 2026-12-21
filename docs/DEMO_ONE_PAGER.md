# ReplaySmith: one page

**What it is.** A pipeline that turns a recorded failing HTTP session into a validated, reviewable patch proposal, under a hard money budget and with a human approval gate. It is a research prototype.

**How it works, in words.** (1) A recorded session (HAR) of a failure is replayed deterministically against the application; the failure is fingerprinted and confirmed absent on a clean copy. (2) ReplayDD shrinks the session to the steps that matter; the Necessity Map labels steps Essential, Noise or Unclear. (3) A regression test is synthesized from the shrunk session, and a spectrum-style localization ranks code (with ties shown as ranges). (4) These become the "ReplaySmith evidence package", leak-scanned so it holds no fix and no held-out test. (5) A repair agent (Aider with `gemini-3.8-flash`) sees the evidence and the visible test through a local budget proxy that reserves the worst-case cost before each call, makes no retries and holds the only copy of the key. (6) An independent validation engine checks the patch in Docker: patch policy, static checks, the visible test, the existing suite, failure reproduction, a secret scan and a suite the agent never saw. (7) A pull-request package is prepared as a dry run (test commit first, patch commit second). (8) The run ends at **awaiting human approval**; ReplaySmith never merges.

**Claims we can make.**
- Autonomous end-to-end pipeline, from a failing recording to a validated patch proposal, with independent validation and a human approval gate.
- Two real model repairs (hb002, hb004) were accepted by independent validation in Docker; one is shown live up to the replay and stored after it, the other is stored.
- Every step on screen carries a badge: LIVE RUN, STORED RESULT, FIXTURE, MOCK or DEFERRED.

**Claims we cannot make.**
- That ReplaySmith evidence improves repair success: the study is in progress and paused. The first benchmark (v4) was invalid (too easy, partly leaked); the v5 pilot found an output-cap defect in the harness.
- That it works on arbitrary repositories. Supported targets: DemoShop, TaskBoard and demo-shop-l, all synthetic.
- That CI on GitHub is green: the workflow has not run there; the same steps were run locally.
- That the cost is exact Google billing.

**Limitations.** Three synthetic applications; two repairs, one model, one agent. The repair agent runs on the host with its network limited to the budget proxy, weaker isolation than Docker (validation does run in Docker). Localization often returns ties. The usage log shows tokens not counted as input or output (probably hidden thinking), so costs are lower bounds. ReplayDD v2 failed its pre-registered rule and is not adopted. Regression-test synthesis did not discriminate on two TaskBoard bugs.

**Cost per repair** (locally computed, not Google-verified; `gemini-3.8-flash`, USD 0.75 in / 3.75 out per 1M tokens to 2026-12-31, INR 93.0431 per USD):

| Scenario | Tokens in / out | Cost |
|---|---|---|
| hb002 | 7,933 / 778 | INR 0.83 |
| hb004 | 10,291 / 6,175 | INR 2.87 |

Worst case reserved per request at the 8,192 output ceiling: INR 4.33. Total project spend so far INR 63.90 of an INR 250 cap; demo spend INR 3.70 of INR 40. From 2027-01-01 the price changes; recheck before any new run.
