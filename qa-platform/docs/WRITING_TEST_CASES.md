# Writing test cases that just run (no calibration)

The engine finds buttons and judges pass/fail **entirely from your test file** — as long
as the test cases are written against what's **actually on the screen**. There is no
per-test calibration and no hardcoding. The only one-time setup per app is a **login
recipe** (a test account + how to sign in).

This guide works for two kinds of authors:

- **QA engineers** — write the file directly using the format below.
- **Anyone with the app** — take screenshots and paste the [AI prompt](#ai-prompt) into a
  vision-capable AI (Claude, ChatGPT, Gemini). It writes the file for you, grounded in your
  screenshots.

---

## The one rule that matters

> **Every `target` and every Expected must be REAL text that appears on the screen** — a
> button label, a tab name, a heading — **not a description of the action or outcome.**

That single rule is the difference between 0% and 100% pass rate. The engine matches your
text against the on-screen labels; QA prose never appears on screen, so it can never match.

| ✅ Do this (real on-screen text) | ❌ Not this (prose) |
|---|---|
| `tap: "Dukaan"` | "navigate to the shop tab" |
| `tap: "Order Now"` | "select a product to buy" |
| `assert_visible: "Welcome to Shunya Vet Service"` | "the vet screen is displayed" |
| `assert_visible: "Invalid OTP"` | "an error should appear" |

**The Expected result is the pass/fail check.** Make it an on-screen phrase that appears
**only when the test passes** (e.g. after tapping "Send OTP" with a bad number, the app
stays on `"Welcome to Shunya"` → assert that).

---

## The format

Any of these upload formats work: **yaml, json, xlsx, csv, gherkin (.feature)**. YAML is the
clearest; here is a complete example.

```yaml
# ── One-time per-app setup: the login recipe (the ONLY setup you need) ──
app:
  test_credentials: { mobile: "9555608522", otp: "1234" }   # your app's test account
  login:
    success_markers: ["Dukaan", "Chikitsalaya"]   # on-screen text that means "logged in"
    steps:                                          # how to sign in, using real labels
      - { action: tap,   target: "English", optional: true }   # optional = skip if absent
      - { action: tap,   target: "Save",    optional: true }
      - { action: input, target: "mobile" }         # value auto-filled from test_credentials
      - { action: tap,   target: "Send OTP" }
      - { action: input, target: "otp" }

test_cases:
  # A normal test — runs already logged in, then does its steps.
  - title: "Open the Dukaan product catalogue"
    module: "Dukaan & Product Catalogue"
    steps:
      - { action: tap,            target: "Dukaan" }
      - { action: assert_visible, target: "Order Now" }   # real on-screen text = the oracle

  # A test that must start LOGGED OUT (e.g. a login-screen check): mode: fresh.
  - title: "Incorrect OTP is rejected"
    module: "Login & OTP"
    login_state: { mode: fresh }        # pm-clear + drive the login screen ourselves
    steps:
      - { action: tap,            target: "English", optional: true }
      - { action: tap,            target: "Save",    optional: true }
      - { action: input,          target: "mobile", value: "9555608522" }
      - { action: tap,            target: "Send OTP" }
      - { action: input,          target: "otp", value: "0000" }   # wrong OTP
      - { action: assert_visible, target: "Invalid OTP" }

  # Content that loads a beat after navigation? Wait for it, then assert.
  - title: "Home shows my subscription"
    module: "Home & Navigation"
    steps:
      - { action: wait,           value: "3000" }     # ms
      - { action: assert_visible, target: "My Subscription" }
```

### The login recipe (once per app)
- `steps` — how to sign in, written with real on-screen labels (same rule as tests).
- `success_markers` — on-screen text that is present **only when logged in** (pick something
  the login screen doesn't have — e.g. a home tab or a signed-in-only heading).
- `test_credentials` — a test account. `input` steps that target `mobile`/`otp` auto-fill from it.

### `login_state` (per test)
- **(omit)** / `auto` — default. The test runs already logged in.
- `fresh` — start logged out (the app is wiped). Use for login/signup-screen tests; the test
  writes its own steps to reach the screen it checks.
- `current` — run as-is, no restart (e.g. a "log out" feature test that must start signed in).

### Step actions
| action | meaning |
|---|---|
| `tap` | tap the element whose label matches `target` |
| `input` | type `value` into the field for `target` (omit `value` to auto-fill from credentials) |
| `assert_visible` | the pass/fail check — `target` text must be on screen |
| `wait` | pause `value` milliseconds (for content that loads after navigation) |
| `back` / `scroll` / `swipe` | device back / scroll / swipe |

---

## Common mistakes (why tests fail)

1. **Prose instead of real text** — the #1 cause. "The cart page opens" never appears on
   screen. Use the actual heading/button (e.g. `"Your Cart"`, `"Proceed to Checkout"`).
2. **Guessing labels** — if you didn't see it on the screen, don't write it. Open the app (or a
   screenshot) and copy the exact text.
3. **No wait for slow content** — a tab bar appears instantly but a content card loads a moment
   later. Add a `wait` before asserting on it.
4. **Login-screen test without `login_state: fresh`** — it would run logged in and never see the
   login screen.

---

## <a name="ai-prompt"></a>AI prompt — generate test cases from screenshots

Take screenshots of the app screens you want to test, then paste the prompt below into a
**vision-capable AI** (Claude, ChatGPT, or Gemini), attach the screenshots, and fill in the two
blanks. Because the AI can only use text it can see in your screenshots, the output stays
grounded — real labels, real Expected — which is exactly what makes tests run without calibration.

````text
You are a QA test-case author for a mobile-app test-automation platform. I will give you
screenshots of an app and describe what I want to test. Produce test cases in the EXACT YAML
format shown below.

NON-NEGOTIABLE RULES:
1. Every `target` (for tap/input) and every `assert_visible` MUST be text that is ACTUALLY
   VISIBLE in the screenshots I attach — a button label, tab name, or heading. Copy it exactly.
   NEVER invent a label and NEVER use a description like "the cart screen" or "shop page".
2. Each test's Expected result = an `assert_visible` step whose target is on-screen text that
   appears ONLY when the test passes.
3. Use only these actions: tap, input, assert_visible, wait (value in ms), back, scroll, swipe.
4. If content loads a moment after a tap, add a `wait` step (e.g. value: "3000") before asserting.
5. If a test must run on the login/signup screen, add `login_state: { mode: fresh }` and write
   the steps to reach that screen from a fresh start.
6. Group each test under a short `module:` name.
7. Output ONLY valid YAML, nothing else.

FORMAT (copy this structure exactly):

app:
  test_credentials: { mobile: "<MY_TEST_PHONE>", otp: "<MY_TEST_OTP>" }
  login:
    success_markers: ["<on-screen text that means logged in>"]
    steps:
      - { action: tap,   target: "<label>", optional: true }
      - { action: input, target: "mobile" }
      - { action: tap,   target: "<Send OTP-style button>" }
      - { action: input, target: "otp" }
test_cases:
  - title: "<what the test checks>"
    module: "<feature group>"
    steps:
      - { action: tap,            target: "<real button label>" }
      - { action: assert_visible, target: "<real on-screen text that proves it worked>" }

MY TEST ACCOUNT: phone = ____________ , otp = ____________
WHAT I WANT TO TEST: ______________________________________________
(screenshots attached)
````

Paste the AI's YAML into a `.yaml` file, upload it with your APK, and run. If a test fails,
check that its `target`/Expected text really is on that screen — that's almost always the fix.
