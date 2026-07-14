# F3 — Data-driven login for any app (design spec)

**Date:** 2026-07-09
**Status:** Approved design (simplified), pre-implementation
**Supersedes:** the brief Phase F3–F5 bullets in `FLUTTER_ENGINE_PLAN.md`. This design **absorbs F4 and F5**.
**Depends on:** F1 (env-var creds) and F2 (per-run creds from the uploaded file) — both done.

---

## 1. Goal & context

Make the QA engine log in to **any** uploaded app with **zero app-specific code**. Today the login
is a Shunya-specific state machine in `services/worker_dynamic/worker_dynamic/calibrator.py`
(`ensure_logged_in`, `_enter_phone_and_send_otp`, `_enter_otp_and_verify`,
`_select_language_english`, hardcoded screen markers, field coordinates `540,1588`/`174,2022`, and
title-lists `_FRESH_LOGIN_TITLES`/`_PHONE_ENTRY_TITLES`/`_OTP_SCREEN_TITLES`/`_CART_TITLES`/
`_LOGOUT_TITLES`). All of that must move **out of code and into data the uploader provides**.

Guiding principle (confirmed with the user): the login flow differs per app and an app may have
several login methods, so the flow cannot live in engine code — it is **data**, run through the
existing generic `step_executor` (element-find by content-desc + bounds). The engine must know
nothing about "language", "OTP", or any phone number.

**Design was deliberately simplified** (see §12): login is treated exactly like the existing `cart`
setup — a small list of steps — except for the one property that makes login special: it is needed
by *every* test and it establishes a **session that is reused** across tests, so it is defined once
and run once (not repeated in every test). Login-*screen* negative tests ("9-digit number",
"incorrect OTP", …) are **self-contained** test cases, the same way cart tests are — no per-screen
markers, no checkpoints, no state machine.

## 2. Scope

**In scope (F3, absorbing F4 + F5):**
- A flat, once-per-session **login recipe** (`app.login`) from the upload — replaces the hardcoded
  login state machine.
- Per-test **`login_state`** (`auto` / `fresh` / `current`) — replaces the hardcoded setup-category
  title-lists (F4) and makes the OTP box a plain `input` step, no coordinate in code (F5).
- Android-generic overlay handling stays in the engine.
- A **fallback** to today's Shunya path when no recipe is uploaded (nothing regresses).
- **Shunya-parity** validation by dogfooding a Shunya recipe.

**Out of scope (later):**
- Generalizing the `cart` setup category (add-an-item-before-the-test; commerce-specific — stays as
  legacy, inert for apps that don't match Shunya titles). It is the same "named setup" pattern and
  can be added later. **Logout is NOT deferred** — it needs no mechanism (see §4.1).
- Phase H (auto-generating the recipe by crawling the app). F3 recipes are hand-authored.
- iOS / Appium.
- Deleting the legacy Shunya login code — a follow-up cleanup **after** parity is proven, not a
  blocker to landing F3.

## 3. The login recipe (`app.login`) — a flat step list run once

Lives in the uploaded YAML beside the F2 `test_credentials`. It is a plain list of steps plus a set
of `success_markers` that describe what "logged in" looks like:

```yaml
app:
  test_credentials: { mobile: "<uploader's test number>", otp: "<uploader's test otp>" }
  login:
    success_markers: ["My Subscription", "Delivery to:"]   # any present ⇒ logged in
    steps:
      - { action: tap,   target: "English", optional: true }   # skip if not on screen
      - { action: tap,   target: "Skip",    optional: true }   # onboarding, if shown
      - { action: input, target: "mobile" }                    # value auto-filled from test_credentials (F2)
      - { action: tap,   target: "Send OTP" }
      - { action: input, target: "otp" }                       # value auto-filled from test_credentials (F2)
```

Semantics:
- **Run once** at session start, and again to **restore** the session when a `fresh`/logout test has
  torn it down. This is the only "reusable" bit — the reason login is defined once instead of copied
  into every test.
- **Idempotent:** if a `success_marker` is already visible when login runs, it returns immediately
  (no-op). A normal force-stop/relaunch keeps the app's persisted token, so most tests find it
  already logged in and pay nothing.
- **`optional: true`** = skip the step if its `target` isn't on the current screen. This handles
  conditional screens (e.g. the language screen only appears on first run) without a state machine.
- **`success_markers`** replace the hardcoded `_LOGGED_IN_MARKERS`. Apps should pick markers that
  appear **only** when truly authenticated (avoids a guest-mode false positive); that choice is the
  app author's, not engine code.
- Steps use the **same** `_parse_steps` schema as test-case steps (`{action, target, value}`); the
  `{action: input, target: "mobile"}` form gets its value filled from `test_credentials` by the
  existing F2 `_inject_test_data` — no new placeholder syntax.
- Nothing here is an engine default. The values above are **Shunya's**, authored by whoever uploads
  Shunya. A different app uploads a completely different recipe (e.g. email + password, no language,
  no OTP) and the same engine runs it.

Robustness without a state machine comes from three generic mechanisms: `optional` steps, the
idempotent success check, and the engine's overlay handling between steps (§5). Bounded retries wrap
the whole thing.

## 4. Per-test `login_state` (replaces the hardcoded title-lists)

Each test declares the pre-state it needs. This replaces `calibrator._setup_category` /
`_fresh_target` and the Shunya title-lists.

```yaml
test_cases:
  - title: "Mobile number shorter than 10 digits"
    login_state: { mode: fresh }        # pm-clear, do NOT auto-login; the test drives from fresh state
    steps:
      - { action: tap,   target: "English", optional: true }
      - { action: input, target: "mobile", value: "955560852" }   # 9 digits
      - { action: tap,   target: "Send OTP" }
      - { action: assert_visible, target: "Welcome to Shunya" }    # app rejects → stays put

  - title: "Incorrect OTP"
    login_state: { mode: fresh }        # self-contained: navigate to OTP with a valid number, then a wrong OTP
    steps:
      - { action: tap,   target: "English", optional: true }
      - { action: input, target: "mobile" }                        # valid number (F2-filled) to reach OTP screen
      - { action: tap,   target: "Send OTP" }
      - { action: input, target: "otp", value: "0000" }            # wrong OTP
      - { action: assert_visible, target: "Invalid OTP" }
```

- **`mode`**:
  - `auto` (default when `login_state` is absent) — establish/ensure the session first (idempotent
    `ensure_logged_in`), then run the test. Mirrors today's behaviour for the bulk of tests.
  - `fresh` — `pm clear` + launch, **do not** auto-login; hand control straight to the test's own
    steps, which drive the login screen themselves (self-contained, exactly like a cart test writes
    its own setup taps).
  - `current` — no setup at all (for logout tests that must run from a logged-in home without a
    force-stop). See §4.1.
- **Isolation:** each `fresh` test starts from a `pm clear`, so any number of login/OTP tests, in any
  order, cannot contaminate each other. Adding more login/OTP tests needs **zero engine changes** —
  just more test cases with `mode: fresh` (contrast today, where a new OTP test only counts as a
  login-screen test if its title is hardcoded into `_OTP_SCREEN_TITLES`).
- **Session restore:** before each `auto` test the idempotent `ensure_logged_in` re-establishes the
  session if a preceding `fresh`/logout test tore it down — replacing `_restore_login_after_fresh`.
- **Ordering:** correctness is order-independent (isolation + self-heal). As an **optional speed**
  optimization, same-`mode` tests may be grouped so `auto` tests share one login and `fresh` tests
  batch their pm-clears — this only affects runtime, not results.
- **Oracle** is unchanged (Phase E): the test's own `assert_visible` / expected text decides
  pass/fail.

### 4.1 Logout needs no dedicated mechanism

Two distinct notions of "logout", neither needing engine-specific logout code:

- **Reaching a logged-out state** (as setup) = `pm clear`, i.e. `mode: fresh`.
- **Testing the app's own Logout *button*** (a real functional test — Shunya's "logout from
  profile/menu", "cancel logout confirmation") = an ordinary graded test with `mode: current` whose
  steps drive the real logout UI. `pm clear` can't be used here (it bypasses the button under test).
  This is the whole of the legacy `_setup_logout` behaviour, now author-declared.

**No teardown ordering required:** a mid-suite logout is healed by the next `auto` test's idempotent
re-login, so logout tests can appear anywhere.

## 5. Generic (engine) vs app-specific (recipe) split

| Handled by the engine, between steps (Android-generic) | Declared in the upload (app-specific) |
|---|---|
| Runtime permission dialogs, ANR dialog | The login `steps` + `success_markers` |
| Google autofill / phone-hint sheet | Which field is phone/otp/email/password |
| Soft-keyboard dismissal | Per-test `login_state` |
| "Rate this app" prompt | The negative login-screen test steps |

The generic column already exists as `calibrator._dismiss_overlays()`; it is lifted into the new
login module and run before each step.

## 6. Components & data flow

### 6.1 New module: `services/worker_dynamic/worker_dynamic/login.py`
The generic, app-agnostic login engine. Public functions:
- `run_login_recipe(package, recipe) -> bool` — launch; dismiss overlays; **idempotent** check (a
  `success_marker` visible ⇒ return True); then for each step: dismiss overlays, skip if `optional`
  and target absent, else execute via `step_executor`; finally confirm a `success_marker` is
  present, within a bounded retry budget.
- `ensure_logged_in(package, recipe) -> bool` — `run_login_recipe` when `recipe` is present;
  **when `recipe is None`, delegate to the legacy `calibrator.ensure_logged_in`** (fallback seam).
- `prepare_fresh(package) -> None` — `pm clear` + launch + dismiss permission dialogs, **no login**
  (app-agnostic; the `fresh` test's own steps take over from the first screen).

### 6.2 Parser (`services/worker_parser`)
- New `extract_login_recipe(filename, raw) -> dict | None` (YAML-only, sibling to F2's
  `extract_credentials`; returns `{steps, success_markers}` or `None`).
- Inject `test_credentials` into the recipe's `input` steps at parse time, reusing `_inject_test_data`.
- Parse each test's `login_state` and carry `{mode}` onto the test case.
- In `worker_parser/tasks.py`: store the recipe in Redis `run:{id}:login_recipe` (JSON, 24h TTL,
  mirroring F2's `run:{id}:credentials`).

### 6.3 Storage of `login_state`
Add a nullable `setup` JSONB column to `test_cases` (holds `{mode}`; `NULL` ⇒ `auto`). Additive,
low-risk migration — consistent with the recently added `assertion_text` / `module` columns. **The
migration must be applied to the cloud DB** before a recipe-driven run there.

### 6.4 pubsub (`packages/core/qa_core/pubsub.py`)
Add `set_run_login_recipe(run_id, recipe)` / `get_run_login_recipe(run_id) -> dict | None`,
mirroring F2's `set/get_run_credentials`.

### 6.5 Dynamic worker (`services/worker_dynamic/worker_dynamic/tasks.py`)
- Add `login.load_login_recipe(run_id)` next to F2's `calibrator.load_run_credentials(run_id)`.
- Replace the once-at-start `calibrator.ensure_logged_in(package)` with
  `login.ensure_logged_in(package, recipe)`.
- Replace the `calibrator._setup_category(title)` branching with the test's `login_state`:
  - `auto` → `login.ensure_logged_in(package, recipe)` (idempotent) before the test.
  - `fresh` → `login.prepare_fresh(package)` before the test.
  - `current` → no setup.
- **Fallback:** when `recipe is None`, keep the current legacy branching (`calibrator._setup_*`)
  unchanged, so existing no-recipe uploads behave exactly as today.

### 6.6 Calibration (`calibrator.run_calibration`)
Same swap: load the recipe and use `login.ensure_logged_in(package, recipe)` for setup login,
falling back to the legacy path when no recipe is present.

## 7. Fallback & migration path

1. Land the new code + unit tests. No recipe uploaded ⇒ legacy Shunya path, byte-for-byte
   unchanged. **Nothing regresses.**
2. Author a Shunya `app.login` recipe + per-test `login_state` (dogfood the new format).
3. On-device **parity run**: run the Shunya suite through the recipe-driven path and confirm the same
   pass/fail outcomes as the legacy path. (Infra-gated — see §9.)
4. Once parity is green, delete the Shunya hardcoding from `calibrator.py` (title-lists,
   `_select_language_english`, `_enter_phone_and_send_otp`, `_enter_otp_and_verify`, screen markers,
   `_TEST_PHONE`/`_TEST_OTP` defaults) as a **follow-up cleanup**, not part of landing F3.

## 8. Error handling

If login never reaches a `success_marker` within its budget, **log a clear "login not confirmed"
warning and continue** (parity with today's `if not ensure_logged_in: logger.warning(...)`), and
surface the reason in the run log. F3 does **not** hard-abort the run on login failure (keeps blast
radius small); a hard-abort can be added later.

## 9. Testing & validation

- **Unit (no device):**
  - Parser: `extract_login_recipe` (YAML with/without `app.login`, non-YAML ⇒ None, bad YAML ⇒
    None); credential injection into recipe `input` steps; `login_state` parsing.
  - `login.run_login_recipe`: idempotent skip when already logged in, optional-step skipping,
    success detection, retry budget — with `adb`/`step_executor` mocked.
- **On-device (required final gate, infra-dependent):** the Shunya parity run in §7.3. Requires the
  Mac worker + emulator + SSH tunnel to be up. Code + unit tests land first; the parity run is a
  gated milestone when infra is available.

## 10. Risks

- A flat recipe is only as good as its `optional` markers + `success_markers`; a badly authored
  recipe can mis-step. Mitigation: `optional` steps, idempotent success check, generic overlay
  handling, bounded retries — and it degrades to the legacy path when no recipe is given.
- Assumes the app's session survives the `auto` category's force-stop/relaunch (true for token-based
  auth; true for Shunya).
- Many `fresh` tests are **slow** (each pm-clears + a following `auto` test re-logs-in). Mitigated by
  the optional same-mode grouping; not a correctness issue.
- The `setup` column migration must reach the cloud DB before a recipe-driven cloud run.
- On-device validation depends on fragile infra (SSH tunnel / emulator / Mac disk — see
  `FLUTTER_ENGINE_PLAN.md` gotchas).
- Authoring burden: someone writes the recipe once per app (Phase H automates this later).

## 11. Open questions for the plan step

- Exact `setup` storage: JSONB column (chosen here) vs. encoding `login_state` inside the steps
  JSON. Column chosen for clarity; confirm during planning.
- Whether `success_markers` should also be checkable against content-desc specifically vs. the whole
  UI dump (today `ui_has` reads the whole dump, which is fine); confirm during planning.

## 12. Design history (why it's this simple)

An earlier draft modelled the recipe as a **screen state machine** (per-screen `markers` + `advance`
steps + per-test `start_at` checkpoints) so login-screen tests could *reuse* the navigation. That was
over-built: it is the same problem the `cart` setup already solves by letting a test write its own
setup steps. Collapsing login-screen tests to **self-contained `mode: fresh` test cases** removes the
screens/markers/checkpoints entirely, leaving only a flat login recipe run once. The single genuine
difference from `cart` — login is universal and establishes a reused session — is handled by running
the recipe once and idempotently restoring it, nothing more.
