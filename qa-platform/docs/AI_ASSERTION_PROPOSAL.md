# AI-Inferred Test Assertions — Technical Proposal

**Project:** QA Automation Engine  
**Author:** Engineering  
**Status:** Proposal — Awaiting Approval

---

## 1. Problem Statement

The QA engine currently runs test cases defined in a user-uploaded YAML file. Each test case contains a sequence of **actions** (tap, input, scroll) but no **verifications** — there is nothing that checks whether the action actually worked.

**Example — "Login with valid mobile number and OTP":**

```
Step 1: Input mobile number → 9555608522
Step 2: Tap "Send OTP"
Step 3: Input OTP → 1234
Step 4: Tap "Verify"
← NO CHECK that login actually succeeded
```

Because there is no verification step, the test passes even if:
- The OTP field was never found
- The login screen never changed
- The app crashed silently

In our current test run, **100% of test cases showed PASS** despite the emulator still showing the login screen after all tests completed. This means every result is a false positive and the report is meaningless.

**Root cause:** Test YAML files describe what to do but not what to expect. Without assertions, a test can never fail.

---

## 2. Proposed Solution — AI-Inferred Assertions

We propose a **one-time calibration run** that uses an AI vision model (Claude) to automatically generate the missing verification steps for each test case. After calibration, all subsequent runs use these assertions and produce accurate pass/fail results — no further AI calls needed.

---

## 3. How It Works

### Step 1 — Calibration Run (one-time, ~10–15 minutes)

The system runs every test case on the emulator exactly as it does today, but after each test's final action, it:

1. Takes a **screenshot** of the emulator
2. Sends the screenshot + test case title + test steps to **Claude Vision**
3. Asks: *"Given this test was trying to [title], and this is the screen after the test ran, what UI element would confirm the test succeeded?"*
4. Claude responds with a specific text string visible on screen (e.g. `"Home"`, `"Invalid OTP"`, `"Please enter a valid number"`)
5. That string is saved as an `assertVisible` step for this test case

### Step 2 — All Future Runs (zero AI cost)

Every subsequent run uses the saved assertion. Before the test is marked PASS, Maestro checks that the expected element is actually visible on screen. If it is not, the test is marked FAIL.

```
Before calibration:   tap → tap → input → tap → PASS (always)
After calibration:    tap → tap → input → tap → assertVisible "Home" → PASS or FAIL
```

---

## 4. What Claude Vision Sees

| Test Case | Screenshot After Run | Claude Infers Assertion |
|---|---|---|
| Login with valid mobile number and OTP | Home screen visible | `assertVisible: "Home"` |
| Submit blank mobile number | Error toast visible | `assertVisible: "Please enter"` |
| Incorrect OTP | Error text visible | `assertVisible: "Invalid OTP"` |
| Bottom navigation between tabs | Dukaan tab content | `assertVisible: "Dukaan"` |
| Language persists after app restart | Hindi UI visible | `assertVisible: "होम"` |

Claude does not guess — it reads the actual screenshot and picks something that is literally visible on screen and relevant to the test goal.

---

## 5. Cost Estimate

### One-Time Calibration Cost

| Item | Detail | Cost |
|---|---|---|
| Model | Claude Haiku (fastest, cheapest vision model) | — |
| Per test case | ~1 screenshot (~1,800 tokens) + prompt (~200 tokens) + response (~30 tokens) | ~$0.0005 |
| 100 test cases | 100 × $0.0005 | **~$0.05** |
| 200 test cases | 200 × $0.0005 | **~$0.10** |

**Total one-time cost for calibration: under $0.10 for any realistic test suite.**

### Ongoing Cost After Calibration

**Zero.** Assertions are stored in the database and executed by Maestro locally. No AI calls are made on any subsequent run.

---

## 6. Accuracy and Confidence

**What Claude gets right reliably:**
- Success screens (home screen, dashboard, confirmation pages)
- Error messages (validation errors, toast messages)
- Navigation results (did the right tab/page open)

**Where it may need human review:**
- Tests that intentionally end on the same screen they started (e.g. "App launch after force stop" — success is just the app being open, not a specific element)
- Tests involving network responses (OTP delivery) — calibration must be done with a live test account

**Review mechanism:**
After calibration, the system outputs a table of every inferred assertion for a human to review and edit before saving. Nothing is written permanently without a review step.

---

## 7. Technical Integration

The calibration run fits into the existing pipeline as an optional mode:

```
Normal run:       Upload APK → Parse → Static Analysis → Maestro Batch → Report
Calibration run:  Upload APK → Parse → Static Analysis → Maestro Batch
                                                            ↓
                                              Screenshot after each test
                                                            ↓
                                              Claude Vision → infer assertion
                                                            ↓
                                              Human review table
                                                            ↓
                                              Save assertions to DB
                                              
Future runs:      Upload APK → Parse → Static Analysis → Maestro Batch (with assertions) → Report
```

**Storage:** Assertions are stored per test case in the existing `test_cases` table. No new infrastructure required.

**Trigger:** Calibration is a separate button in the UI ("Calibrate Assertions") that appears when a test case has no assertion. It does not run automatically.

---

## 8. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| Claude infers wrong assertion text (app uses different wording) | Medium | Human review step before saving; easy to edit |
| Test case ends on the same screen regardless of pass/fail | Low | Claude will flag ambiguous cases; human marks them as "no assertion needed" |
| App updates change UI text, breaking saved assertions | Low | Re-calibration button available; runs that fail all assertions alert the user |
| API rate limits during large calibration | Very low | Calibration runs sequentially with 1s delay between calls |

---

## 9. Alternatives Considered

| Option | Accuracy | Cost | Effort |
|---|---|---|---|
| **AI Vision Calibration (proposed)** | High (reads actual screen) | $0.05 one-time | Medium |
| Title-inferred assertions (guess from test name) | Medium (guesses, may be wrong) | $0.00 | Low |
| Manual assertion writing | Highest (human knowledge) | $0.00 (dev time) | High |
| No assertions (current state) | None | $0.00 | None |

---

## 10. Decision Required

**Approve to proceed with:**
1. Building the calibration run mode in the pipeline
2. Building the human review UI (assertion table before save)
3. Running first calibration on Shunya Customer app (~$0.05 API cost)

**Estimated engineering effort:** 2–3 days  
**Estimated AI cost:** < $1 for initial calibration and any re-runs during development

---

*Questions? Contact the engineering team.*
