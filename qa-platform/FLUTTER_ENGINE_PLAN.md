# Flutter VM-Service Engine — Plan & Progress Log

> **Purpose of this file:** durable plan + running log for making the QA engine
> able to read and drive Flutter apps via the Dart VM Service. This survives chat
> compaction / clears. **Always read this file first when resuming this work, and
> update the "Changelog" + task checkboxes every time something is done or changed.**
> Pointer lives in `~/.claude/.../memory/MEMORY.md`.

Last updated: 2026-07-09

---

## 1. Background / why this exists

- The QA platform tests uploaded APKs from the outside via `adb` + UIAutomator dumps
  (`services/worker_dynamic/`). Assertions use `step_executor.ui_has(text)` which reads
  the UIAutomator XML `text=` attributes.
- The **Shunya app (`com.shunya.shunya1`) is Flutter**. A release Flutter build renders
  to a canvas, so UIAutomator sees `text=""` on every node → the engine is blind → all
  text assertions fail and element targeting falls back to hardcoded coordinates.
- Root-caused with the team: the "dev" apk they kept sending was a **release** build
  (AOT `libapp.so`, no `kernel_blob.bin`, `debuggable=false`, no VM service).
- On **2026-07-09** they finally sent a real **debug** build: `kernel_blob.bin` present,
  no `libapp.so`, `debuggable=true`, ~181 MB, version 1.0.31. On launch it prints
  `The Dart VM service is listening on http://127.0.0.1:<port>/<token>/`.

## 2. Chosen approach — PIVOTED 2026-07-09 (much simpler than VM service)

**PRIMARY: UIAutomator + Flutter semantics (content-desc + bounds). Use the existing
adb/uiautomator engine. NO VM service, NO Appium needed for the common case.**

Why: on the **debug build**, a UIAutomator dump briefly enables accessibility, so Flutter
builds its **semantics tree** → every labelled widget appears with a `content-desc` label
AND a real `bounds="[l,t][r,b]"` rect (physical px). Verified 2026-07-09:
- Language screen: every option labelled ("English", "हिंदी", "Save", "Select Language")
  with bounds. **Tapping English by bounds center selected it + enabled Save.** ✅
- Phone screen: `content-desc` for "Welcome to Shunya", "Send OTP", "Skip", etc. The mobile
  field is an unlabelled `EditText` but has real bounds → tap it directly and type. ✅

So find/tap/assert all work through UIAutomator we already use:
- **assert**: search the dump (content-desc) for expected text (`ui_has` already reads the
  whole XML, so it can match content-desc).
- **tap**: find node whose content-desc contains target → tap its bounds center. For the
  mobile field, target the lone `EditText`.

**Why the original tests failed (now fully understood):** (1) tested a *release* build with
weaker/absent semantics; (2) assertions used the field HINT "Enter Mobile Number" (not a
semantic label; vanishes on typing) instead of a stable label like "Welcome to Shunya";
(3) targets were descriptive junk ("alphanumeric input", "11 digits") that matched nothing.

**FALLBACK (only if a screen has unlabelled widgets we must read): Dart VM Service.**
Spike proved we can connect + read the full widget tree (§3). Keep it in reserve; the
render-tree offset-summing for coordinates is UNRELIABLE for scrollable content (sliver
geometry isn't in `parentData: offset`), so prefer UIAutomator bounds. Requires a
**debug/profile** build (release has no VM service) — that app-team dependency is permanent
either way, because release builds also have weaker semantics.

## 3. Proven so far (spike, 2026-07-09) ✅

- Connected to the VM service WebSocket and spoke the Dart VM Service Protocol (JSON-RPC).
- `getVM` → isolates; the Flutter UI isolate has **62 `ext.flutter.*` extensions**.
- `ext.flutter.debugDumpApp` returns the **full widget tree with all text** — we can read
  "English", "Select Language", "Save", "हिंदी", `ListTile`, `Radio<String>`, etc.
  **→ Assertions are solvable (deterministic text search of the widget tree). This is the
  single biggest fix (replaces the broken `ui_has`).**
- Device: physical `1080x2400`, Flutter logical size `411.4 x 890.3`, `devicePixelRatio 2.6`.

**Open item from spike:** getting a widget's exact tap coordinates. `getRootWidgetSummaryTree`
throws "Null check operator used on a null value" on this build; the plain widget tree JSON
has no geometry fields. Candidate solutions: (a) parse `ext.flutter.debugDumpRenderTree`
offsets/sizes and sum along ancestry, (b) `getLayoutExplorerNode` via a valueId, (c) a small
Dart expression via `evaluate` returning `renderObject.localToGlobal(Offset.zero)` + size.

## 4. Key technical facts / recipe

- **Get VM service URL:** launch app, `adb logcat -d | grep "Dart VM service is listening"`
  → `http://127.0.0.1:<PORT>/<TOKEN>/`. The port + token **change every launch**.
- **Reach it from host:** `adb -s emulator-5554 forward tcp:<PORT> tcp:<PORT>`, then connect
  `ws://127.0.0.1:<PORT>/<TOKEN>/ws`. From inside the worker container use
  `host.docker.internal:<PORT>` (the tunnel/forward is on the Mac host).
- **Find Flutter isolate:** `getVM` → for each isolate `getIsolate`, pick the one whose
  `extensionRPCs` contains `ext.flutter.*`.
- **JSON-RPC helper:** send `{"jsonrpc":"2.0","id":N,"method":M,"params":{...}}`, all RPCs
  need `"isolateId"` in params for isolate-scoped extensions.
- **Tooling:** `websocket-client` (installed into repo `.venv` via `uv pip install`).
- **Emulator/app:** AVD `qa_avd`, `com.shunya.shunya1/com.shunya.shunya.MainActivity`.
- **Spike scripts (scratch, in /tmp):** `spike.py` (read tree), `spike3/4.py` (inspector probing).
  These are throwaway; production code goes in the worker.

## 5. Build plan (phased)

### Phase A — Prove find/tap/read on the debug build  ✅ DONE 2026-07-09
- [x] A1. Read labels: UIAutomator dump on debug build gives `content-desc` for all labelled
  widgets (proven on language + phone screens).
- [x] A2. Tap by bounds: tapped English at its bounds center → selected + Save enabled.
- [x] A3. Confirmed the stable phone-screen assertion is "Welcome to Shunya" (a `content-desc`),
  NOT "Enter Mobile Number" (a hint that disappears on typing).

### Phase B — Make the existing engine use content-desc + bounds  ← CURRENT
Files: `services/worker_dynamic/worker_dynamic/step_executor.py` (`_find_and_tap`, `_dump_nodes`,
`_first_editable`, `ui_has`).
- [ ] B1. Audit `_find_and_tap`/node matching: does it already match `content-desc` and tap the
  node's `bounds` center? (It parses UIAutomator XML already.) Fix if it only checks `text=`.
- [ ] B2. Input fields: target the lone `EditText` (mobile field has empty content-desc) and type.
- [ ] B3. `ui_has` already matches the whole XML (incl. content-desc) → assertions work once the
  assertion TEXT is a real label.

### Phase C — Fix the calibration assertions/steps for Shunya
- [ ] C1. Change the 6 mobile tests' assertion from "Enter Mobile Number" → "Welcome to Shunya".
- [ ] C2. Steps: tap the mobile EditText → input the invalid value → tap "Send OTP".
- [ ] C3. This gives the TRUE result: app disables Send OTP for invalid input → those tests PASS
  (app validates), or if it advances (OTP Verification screen) → FAIL (real bug).

### Phase D — Re-run + validate on the debug build (run 081716b1, PARSED)
- [ ] D1. Run must use the DEBUG apk (upload 4ba623ae... already uploaded). Confirm worker
  installs it (uninstall old release first — signatures differ).
- [ ] D2. Re-run the 6 mobile tests; confirm correct pass/fail with screenshots.
- [ ] D3. Broaden to the full suite; document results vs old runs.

---

## NORTH STAR — "upload any app, little/no calibration, it just works"

Goal: a new app is uploaded with its test cases and runs with **no per-test calibration**. The
only per-app setup is a one-time login recipe (a test account + how to sign in). Requires the app
to be *readable* (debug/profile build, or accessibility labels) — that app-team dependency is
permanent. Appium is NOT on this path (the current uiautomator engine already does element-based
automation); keep Appium only as a future option for iOS.

What "calibration" bundles today, and where each part goes:

| Piece | Today | Target |
|---|---|---|
| Element finding / coords | content-desc + bounds (works on readable builds) | already automatic |
| **Assertions (oracle)** | hand-authored `assertion_text` per test | **come from the uploaded test's own expected-result (Phase E)** |
| Login / auth | hardcoded Shunya code (`_TEST_PHONE`, OTP coords, title lists) | small per-app login recipe/config (Phase F) |
| App-specific constants | baked in `calibrator.py` | per-app config, not code (Phase G) |

### Phase E — Auto-assertions (NEXT, highest leverage)  ← write-up below
Make the run judge pass/fail from the uploaded test case's OWN expected-result, so a new app needs
**zero assertion calibration**.
- [ ] E1. Parser already extracts an "expected"/oracle (CSV/Excel `Expected` col → `assert_visible`
  step; YAML/Gherkin `oracle`/Then). Ensure every format lands the expected text on the test case
  (add an `expected`/`assertion` field carried through `worker_parser`).
- [ ] E2. Dynamic worker: if a test case has no calibrated `assertion_text`, fall back to its own
  expected text as the oracle. Change `tasks.py` (~L108/L464): `assertion = tc.assertion_text or
  tc.expected`. Then `passed = ui_has(assertion)` already works on readable screens.
- [ ] E3. Make `ui_has` fuzzy/robust: normalize + token-overlap match (not just substring), so
  "OTP screen appears" matches an on-screen "OTP Verification". Consider matching against
  content-desc labels specifically. Keep it deterministic (no LLM).
- [ ] E4. Optional: if `expected` is vague, offer an AI-suggested assertion at parse time (one cheap
  call), stored as editable text — still no per-run calibration.
- [ ] E5. Validate on Shunya: run the suite with assertions coming from the test file, compare to
  the hand-calibrated run. Target: match without touching `assertion_text`.
  Files: `services/worker_parser/worker_parser/parsers/*`, `.../tasks.py` (parser),
  `services/worker_dynamic/worker_dynamic/tasks.py`, `.../step_executor.py::ui_has`, `qa_db` models
  (add `test_cases.expected` if not present).

### Phase F — Generalize login into a per-app recipe
Target design: **login-as-a-test-case.** The uploaded file provides the login flow (explicit
steps + `test_credentials`); the engine runs it once to establish a session, then runs the other
tests. No hardcoded login routine, no Shunya title-lists. That removes ALL the login hardcoding.
- [x] F1. Credentials from config, not source: `_TEST_PHONE`/`_TEST_OTP` now read `QA_LOGIN_PHONE`/
  `QA_LOGIN_OTP` (defaults preserve Shunya). DONE 2026-07-09 (calibrator.py). *Safe first step;
  per-deployment. Next: per-run from the uploaded file.*
- [x] F2. Per-run credentials from the uploaded `app.test_credentials`. DONE 2026-07-09 (UNDEPLOYED).
  Parser stores them in Redis `run:{id}:credentials` at parse time (mirrors `only_test_ids`, 24h TTL);
  `calibrator.load_run_credentials(run_id)` loads them at the start of a run/calibration and the login
  flow resolves phone/OTP as **per-run creds → env (F1) → Shunya default**. YAML-only (the only format
  with an app-level creds block); other formats → no creds → unchanged behaviour. Tested (10 unit tests:
  parser extraction + calibrator resolver). Note: Redis TTL means a run triggered >24h after parse
  silently falls back to the default account — fine (graceful), revisit with a DB column if it bites.
- [x] F3/F4/F5 (unified). **DONE, MERGED to `main`, DEPLOYED (cloud + Mac worker durable rebuilds),
  VALIDATED on-device (2026-07-10).** Data-driven login: uploaded `app.login` recipe run once by a new
  app-agnostic `worker_dynamic/login.py` engine; per-test `login_state` (`auto`/`fresh`/`current`)
  replaces the Shunya title-lists (**F4**); OTP box is a plain `input` step (**F5**). Legacy Shunya path
  kept as fallback when no recipe uploaded. On-device: run_login_recipe logs into the real Shunya app
  end-to-end (3/3) — found+fixed 3 engine bugs (grant perms before launch, 3s step pacing, poll for
  terminal screen instead of a destructive retry). Full UI run: 2/3 (the 1 fail = a timer-gated marker
  in the sample, not the engine). **ALL FORMATS** (yaml/json/csv/xlsx/gherkin/nl) via native `app.login`
  blocks (yaml/json), xlsx `login` sheet, and the universal `login_state: recipe` / `login`-case
  (`split_login_case`). Templates in `~/Downloads/shunya_login_template.*`. Spec/plan in
  `docs/superpowers/`. **Remaining follow-ups (small):** (a) calibration recipe-wiring still DEFERRED
  (`run_calibration` uses the legacy per-category loop; opt-in path, legacy fallback = no regression);
  (b) delete the now-mostly-dead Shunya login hardcoding from `calibrator.py` (kept as the no-recipe
  fallback — decide whether to drop it); (c) review nits: warn on empty `success_markers` + on
  `login_state` set without a recipe.
- **RISK:** F3–F5 touch the login that EVERY test depends on (high blast radius). Do carefully with
  stable infra + ability to validate — a half-done version fails all tests.

### Phase G — Strip remaining hardcoding + guardrails
- [ ] G1. Move all Shunya constants out of code into the per-app config (Phase F table).
- [ ] G2. Enforce same-app on `apply-calibration` (currently title-matched, no package guard).
- [ ] G3. Ask app team to wire `flutter build apk --profile/--debug` into CI so every version is testable.

### Phase H — Grounded test-case generation (for non-technical users)
**DO NOT build a blind "text box → Gemini" generator.** With no app knowledge it produces generic /
prose test cases whose Expected doesn't match real screens = the 0/11 problem again. Gemini must
SEE the app first. **Prereq: Phase F** (the crawl can't get past auth without a working login).
- [ ] H1. Crawl the app on the emulator: launch → walk the reachable screens (needs login = Phase F)
  → at each screen capture the screenshot + the accessibility labels (content-desc — the SAME data
  the engine already reads to run). The labels are the cheap grounding; vision on the screenshots is
  the fallback for label-thin screens.
- [ ] H2. Generate: give Gemini (a) the user's intent ("test login, cart, wrong OTP") + (b) the
  observed screens + real labels. It writes steps with REAL buttons and Expected = REAL on-screen
  text, and can SUGGEST tests from what it sees (a "Send OTP" button → mobile-validation cases).
- [ ] H3. UI: user describes intent in plain English → reviews/edits the generated table →
  use / download. AI is for AUTHORING only (one-time); running stays deterministic, no AI.
- [ ] H4. Cheap independent slice (doable before a full crawl): capture the real labels we already
  observe during runs and reuse them to fill/repair Expected values.
- Why: the zero-cal experiment proved authoring is the #1 blocker (prose 0/11 → on-screen passes);
  this closes it for non-technical users, but only works grounded in the real app.

## 6. Risks / open questions

- Geometry extraction API varies by Flutter version; solver must be defensive.
- Debug builds are slower (JIT) and larger (181 MB) → slower installs/runs.
- We test the debug build, not the shipping release artifact (same logic; note it).
- App has a non-fatal plugin error on launch (`MainActivity cannot be cast to
  FlutterFragmentActivity`, Geolocator) — app-side, worth flagging to the team.
- VM service port/token churn per launch → discovery must be automatic and robust.

## 7. Effort estimate

~2–3 weeks for a solid version (Phases A–D). Rough end-to-end POC on the login flow ~1 week.

## 8. Changelog (append newest at top; date every entry)

- **2026-07-09 (later 12)** — **F3 (data-driven login) designed + implemented on branch
  `f3-data-driven-login`; UNDEPLOYED; on-device parity pending.** Brainstormed → spec → plan →
  subagent-driven execution. Design pivoted to the SIMPLE shape (a flat `app.login` recipe run once,
  not a screen state machine) after realising login-screen negative tests can be self-contained
  `mode: fresh` cases exactly like the existing `cart` setup — see spec §12. Landed Tasks 1–7 (each
  its own commit, unit-tested): parser `extract_login_recipe` + `optional` step flag + per-test
  `login_state`; `test_cases.setup` JSONB column + migration `0004` (and a catch-up commit for the
  previously-untracked `0003`/`0002` migrations so the chain is valid); `pubsub.set/get_run_login_recipe`;
  parser stores recipe in `run:{id}:login_recipe` + writes `setup`; new `worker_dynamic/login.py`
  (`run_login_recipe` idempotent + optional-skip, `ensure_logged_in` with legacy fallback,
  `prepare_fresh`); dynamic-worker wiring (recipe login + per-test `login_state`, legacy path
  byte-for-byte unchanged). Full unit suite green except the 3 known pre-existing fails. **NOT
  deployed; calibration wiring deferred; Task 9 on-device Shunya-parity run is the remaining gate.**

- **2026-07-09 (later 11)** — **F2 done (per-run login credentials), UNDEPLOYED.** The uploaded
  file's `app.test_credentials` now drives the login account for that run only, no worker rebuild.
  Flow: parser calls new `parsers.extract_credentials(filename, raw)` (YAML-only) → stores in Redis
  `run:{id}:credentials` (mirrors `only_test_ids`, 24h TTL) at parse time; `calibrator.load_run_credentials(run_id)`
  loads it at the start of the dynamic run AND calibration; the login helpers now resolve phone/OTP via
  `_login_phone()`/`_login_otp()` = **per-run creds → env (F1, `QA_LOGIN_PHONE`/`QA_LOGIN_OTP`) → Shunya
  default**, so every existing path is byte-for-byte unchanged when no creds are uploaded. Files:
  `worker_parser/parsers/{yaml_parser,__init__}.py` (+`_creds_from_obj` shared helper), `worker_parser/tasks.py`,
  `qa_core/pubsub.py` (`set/get_run_credentials`), `worker_dynamic/calibrator.py`, `worker_dynamic/tasks.py`.
  Tests: `tests/test_parsers.py` (+4) + new `tests/test_login_credentials.py` (6) — all green; full unit
  suite 111 pass / 3 pre-existing fails (maestro + heuristic-v2 rename, unrelated). **NOT deployed** (needs
  Mac worker rebuild, same as F1). **Next: F3–F5 (generalize the login FLOW) — HIGH RISK, needs on-device
  validation.** Also: F2 only helps YAML uploads; the Shunya xlsx test bed has no creds block, so it still
  uses the F1 env default (expected).

- **2026-07-09 (later 10)** — Started Phase F: credentials from config (`QA_LOGIN_PHONE`/
  `QA_LOGIN_OTP`, defaults preserved) — F1 done in calibrator.py, compiles, not yet deployed.
  Documented full Phase F design (login-as-a-test-case) with the high-risk flag on F3–F5. Added
  **Phase H — grounded test-case generation**: rejected the naive "text box → Gemini" idea (blind
  = generic/prose = the 0/11 problem); correct design is crawl the app for real screens+labels,
  then generate grounded in them. Phase H depends on Phase F (crawl needs a working login).
  Roadmap order now: finish Phase F → then Phase H generator. Answered the coordinate question:
  engine is element-found (content-desc + bounds); hardcoded coords are Shunya cruft (nav shortcut
  + invisible OTP box), not something a new app needs to "get".

- **2026-07-09 (later 9)** — **Zero-calibration experiment DONE (connection stable).** Test bed:
  run 081716b1 (debug build, 166 raw xlsx cases, 0 calibrated, all with their own Expected).
  (A) Ran 11 raw cases as-is → **0/11 PASS** — every Expected is QA prose ("App initializes
  normally…", "User is authenticated and taken to…") that never appears on screen, so `ui_has`
  can't match. Proof that the failure is TEST-AUTHORING, not the engine. (B) Rewrote 4 login/OTP/
  language tests with real on-screen labels ("Welcome to Shunya", "OTP Verification"), still no
  calibration → **2/4 PASS** (Select English, Blank OTP). The 2 fails (Incorrect OTP, Edit-from-OTP)
  = execution mechanics (OTP typed by fixed coordinate; "Change Phone Number" label/timing on slow
  debug build) or imperfect blind-written steps, NOT the wording. **Takeaway: Expected-as-on-screen-
  text is the single biggest lever (0 → passing); remaining gaps are per-app step refinement +
  reliability (autofill/OTP-coord) + Phase F login.** Reinforces the upload-page guidance + the AI
  test-case-generation prompt idea.

- **2026-07-09 (later 8)** — Updated upload-page instructions (deployed to web on EC2): "Expected
  result decides pass/fail — write on-screen text" + "Login: use a test account with a fixed OTP,
  put phone+OTP in the YAML `test_credentials` block". Aligns the format with Phase E (Expected =
  oracle) and previews Phase F (credentials-driven login). **Zero-calibration experiment BLOCKED
  today by flaky internet:** the flakiness-fix validation run FAILED at setup (3rd run today killed
  by redis "Connection closed by server" over the SSH tunnel — not the engine). When the connection
  is stable, run the real experiment: re-upload the Shunya xlsx (166 raw-parsed cases with their own
  Expected), apply NO calibration, run a representative cross-module sample, measure pass rate.
  Honest scope: login is still hardcoded until Phase F, so a truly "no-hardcode" run isn't
  meaningful yet (stripping it breaks auth → everything fails). Flakiness fix (dismiss phone hint
  before oracle) is deployed but UNCONFIRMED (run never completed).

- **2026-07-09 (later 7)** — **Phase E VALIDATED.** Ran the 6 mobile tests with `assertion_text=NULL`
  (no calibration) + an `assert_visible "Welcome to Shunya"` step each → engine produced 3 PASS /
  3 FAIL from the test's OWN expected (oracle mechanism works, no calibration). **New finding:
  results are FLAKY** — 2 tests (contains-alphabets, longer-than-10) flipped vs the calibrated
  run. Cause = Google autofill "Choose a phone number" sheet timing: if it covers the screen when
  the oracle runs, "Welcome to Shunya" isn't found → spurious FAIL. NOT a Phase E issue. Fix
  applied: dismiss the phone hint right before the oracle check in `tasks.py` (call
  `step_executor._dismiss_phone_hint()` in the pre-assertion cleanup). Needs a clean re-run to
  confirm determinism. (Note: negative mobile-entry tests are inherently the flakiest screen due
  to Android autofill; other screens were consistent.)

- **2026-07-09 (later 6)** — **Phase E built + deployed.** Code: `tasks.py` now derives each test's
  own expected outcome from its last `assert_visible` step (`_expected_from_steps`) and the oracle
  is `assertion_text OR expected OR steps_ok`; `step_executor.ui_has` upgraded to substring-OR-
  all-content-tokens match (so "OTP screen appears" matches "OTP Verification"), deterministic, no
  LLM. Unit-tested (both behaviours pass). Worker rebuilt/redeployed on Mac (hit the recurring
  full-disk again → cleared caches + `docker builder prune` to recover). Validating on Shunya:
  stripped `assertion_text` from the 6 mobile tests, gave them an `assert_visible "Welcome to
  Shunya"` step instead; re-running to confirm the oracle now comes from the test itself (expect
  same 3 PASS / 3 FAIL as the calibrated run). Files touched: worker_dynamic `tasks.py`,
  `step_executor.py`.

- **2026-07-09 (later 5)** — Added the NORTH STAR roadmap toward "upload any app, little/no
  calibration". Key decisions: **Appium is NOT the path** (current uiautomator engine already does
  element-based automation; keep Appium only for a future iOS need). Calibration gets dismantled in
  phases: **Phase E (auto-assertions)** = judge pass/fail from the uploaded test's own expected
  result (removes per-test assertion calibration; highest leverage, contained) → **Phase F**
  generalize login into a per-app recipe → **Phase G** strip Shunya hardcoding + guardrails.
  "Any app" = any *readable* app (debug/profile build or a11y labels); that app-team dependency is
  permanent. Phase E written up with concrete files/tasks. Next: start Phase E.

- **2026-07-09 (later 4)** — Verification of the 3 fails: manual adb repro is unreliable (`monkey`
  launch doesn't foreground the app; use `am start`; Google autofill sheet covers the field).
  Reasoning that stands without it: the 3 PASSES used the identical worker flow and correctly
  matched "Welcome to Shunya", so the autofill sheet is NOT breaking assertions uniformly →
  the 3 fails reflect real app-response differences, likely: (a) longer-than-10 → app accepts/
  truncates 11 digits and advances (weak validation, real finding); (b) spaces/special-chars →
  field sanitizes "95556 08522 / +91" to a valid number and advances (arguable); (c) edit-from-OTP
  → different flow, possibly a "Change Phone Number" tap/label mechanics issue. DEFINITIVE
  per-test confirmation = re-run each single test via the worker and watch the live frame (worker
  navigation is robust, unlike manual adb). Left as focused follow-up.

- **2026-07-09 (later 3)** — **Phase D result: engine WORKS on Flutter debug build.** Ran the 6
  mobile tests on the debug build (run 80fa5e92, repointed to debug upload 4ba623ae) with the
  corrected assertion. Result: **3 PASS, 3 FAIL, 0 crash findings** (was 0 pass / all fail before).
  PASS: contains-alphabets, shorter-than-10, submit-blank (app correctly rejects → stays on
  "Welcome to Shunya"). FAIL: longer-than-10, spaces/special-chars, edit-from-OTP-screen — now
  MEANINGFUL, likely real findings (app may accept 11-digit / +91-formatted numbers and advance)
  or an "Edit from OTP" mechanics issue. Needs one verification pass (screenshot/manual repro) to
  confirm real-vs-mechanics. NOTE: cloud SSH tunnel was flaky (internet outage) — first 3 attempts
  failed on redis/broker drops + a stale `emulator:lock`; fixed by clearing the lock + restarting
  the worker for a clean broker consumer. Engine code unchanged (Phase B: already supported it).

- **2026-07-09 (later 2)** — **Phase B confirmed: the engine ALREADY supports this — no code
  change needed.** `step_executor._parse_nodes` extracts content-desc + bounds; `_label` uses
  content-desc when text is empty; `_find_match` matches it; `_find_and_tap` taps bounds center;
  `ui_has` reads whole XML. Manually validated the corrected flow on the debug build: entered
  "955560852" in the mobile field (dismissing Google's autofill hint via KEYCODE_BACK, which the
  engine's `_dismiss_phone_hint()` does), tapped Send OTP → stayed on "Welcome to Shunya"
  (app rejected the short number). So the original 6 failures were FALSE — app validates fine;
  fix = right assertion ("Welcome to Shunya") + right steps. Send OTP is enabled at 9 digits
  (only disabled when empty) — worth noting to the app team. Next: Phase C (patch the 6 tests)
  + Phase D (worker re-run on debug build).

- **2026-07-09 (later)** — **MAJOR PIVOT.** VM-service render-tree coordinate math is unreliable
  for scrollable content. But discovered the debug build exposes Flutter **semantics to
  UIAutomator** (content-desc labels + real bounds). Proved find/tap the simple way: tapped
  "English" by bounds → selected + Save enabled; navigated to phone screen; confirmed
  "Welcome to Shunya" is the stable assertion. New plan: use the EXISTING uiautomator engine
  (content-desc match + bounds tap), fix calibration assertions, re-run on debug build. VM
  service kept only as a fallback. Effort drops from ~weeks to ~days. Next: Phase B (audit
  `step_executor._find_and_tap`).
- **2026-07-09** — Created this plan. Spike proven: VM service connect + full widget/text read
  (assertions solvable). Confirmed debug build (kernel_blob.bin, debuggable, VM service on launch).
  Decided on direct-VM-service approach over Appium.
