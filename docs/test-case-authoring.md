# Writing Test Cases for the QA Execution Platform

This guide is for the person who authors and uploads test cases. Follow these rules and your tests will execute reliably on the Android emulator.

---

## What APK to Upload

The engine runs tests on an Android emulator. Use a **debug build** — not the production app.

| Build type | Works? | How to generate |
|---|---|---|
| **Debug APK** | ✅ Best | `./gradlew assembleDebug` |
| **Flutter debug** | ✅ Best | `flutter build apk --debug` |
| **React Native debug** | ✅ Best | `cd android && ./gradlew assembleDebug` |
| **Staging / internal release** | ✅ Usually | Use a variant with `minifyEnabled false` |
| **Production release** | ⚠️ Risky | May fail if app has emulator/root detection |

### Hard requirements

- APK must be **debuggable** (`android:debuggable="true"` — debug builds set this automatically)
- APK must match the emulator architecture:
  - **Local / Mac dev:** `arm64-v8a`
  - **GCP production:** `x86_64`
  - **Best option:** build a **universal APK** that includes both ABI slices
- APK must **not** use Play Integrity API, SafetyNet, or aggressive root detection — these block emulator execution and there is no workaround
- Cert pinning is fine — it only disables the optional API interception scan, not test execution

---

## Supported Test Case Formats

Upload any one of these file types:

| Format | Extension | Best for |
|---|---|---|
| Gherkin | `.feature` | BDD teams, Cucumber/Behave users |
| YAML | `.yaml` or `.yml` | Developers, CI pipelines |
| JSON | `.json` | API-driven workflows, generated suites |
| CSV | `.csv` | QA teams maintaining tests in spreadsheets |
| Excel | `.xlsx` or `.xls` | Non-technical teams, large suites |
| Plain English | `.txt` or `.md` | Exploratory / ad-hoc test cases |

One file per upload. Max file size: **10 MB**. Max test cases per run: **100**.

---

## The Golden Rules

These apply to every format. Follow them or your tests will produce unreliable results.

### 1. Reference UI elements by their visible text

The engine matches elements by what appears on screen — not by internal resource IDs.

```
✅  Tap "Sign In"
✅  Enter text in "Email address"
✅  Verify "Welcome" is visible

❌  Tap com.example.app:id/login_button     ← internal ID, engine cannot use this
❌  Tap the blue button at the top right    ← visual description, will not work
❌  Click button[2]                         ← positional reference, will not work
```

Use the **exact text** that appears on screen. If a button says "Log In" not "Login", write "Log In".

### 2. One action per step

```
✅  Tap "Login"
✅  Enter "user@example.com" in "Email"

❌  Tap Login and enter my email            ← two actions, parser may misread this
❌  Fill in the form and submit             ← vague compound action
```

### 3. Always end a test case with an assertion

Without an assertion, the engine can only detect crashes. It cannot determine pass or fail.

```
✅  Verify "Welcome, John" is visible
✅  Verify "Dashboard" is visible
✅  Verify "Invalid password" is visible    ← error messages count as assertions

❌  (test case with no verify/assert step)  ← will always pass as long as no crash occurs
```

### 4. Each test case must be fully independent

The engine relaunches the app before every test case. Never assume state carried over from a previous test.

```
✅  Test: View Profile
    1. Launch app
    2. Tap "Sign In"
    3. Enter "user@example.com" in email field
    4. Enter "Password123!" in password field
    5. Tap "Login"
    6. Tap "Profile"
    7. Verify "John Smith" is visible

❌  Test: View Profile
    1. Tap "Profile"                        ← assumes login happened in a prior test case
    2. Verify "John Smith" is visible
```

### 5. Write waits with targets, not durations

```
✅  Wait for "Dashboard" to appear
✅  Wait for "Loading" to disappear

❌  Wait 5 seconds                          ← will work but is fragile; avoid where possible
```

---

## Supported Actions

The engine understands these action keywords in any format:

| Action | Synonyms | What happens |
|---|---|---|
| `tap "X"` | `click`, `press` | Taps the element with text X |
| `input "value" in "field"` | `enter`, `type` | Types value into the named input field |
| `scroll down` | `swipe up` | Scrolls the screen downward |
| `scroll up` | `swipe down` | Scrolls the screen upward |
| `swipe left` | — | Swipe gesture left |
| `swipe right` | — | Swipe gesture right |
| `press back` | `go back`, `back` | Android back button |
| `press home` | `go home` | Android home button |
| `launch app` | `open app`, `start app` | Launches the app (auto-added at start) |
| `wait for "X"` | `wait until "X"` | Waits up to 10s for element to appear |
| `verify "X" is visible` | `assert`, `check`, `should see` | Asserts element/text is on screen |
| `verify "X" is not visible` | `should not see` | Asserts element is absent |

**Unknown actions:** If a step cannot be mapped to the above, the engine attempts a best-effort `tap` on the named element and marks the step as a warning. The run continues.

---

## Format Examples

### Plain English (`.txt`)

Simplest format. Good for quick, ad-hoc tests.

```
Test: Successful login
1. Launch the app
2. Tap "Sign In"
3. Enter "user@example.com" in the email field
4. Enter "Password123!" in the password field
5. Tap "Login"
6. Verify "Welcome" is visible

Test: Login with wrong password
1. Launch the app
2. Tap "Sign In"
3. Enter "user@example.com" in the email field
4. Enter "wrongpassword" in the password field
5. Tap "Login"
6. Verify "Invalid password" is visible
```

---

### Gherkin (`.feature`)

Best for BDD teams. Uses standard Cucumber/Behave syntax.

```gherkin
Feature: Authentication

  Scenario: Successful login
    Given the app is launched
    When I tap "Sign In"
    And I enter "user@example.com" in the email field
    And I enter "Password123!" in the password field
    And I tap "Login"
    Then I should see "Welcome"

  Scenario: Login with invalid password
    Given the app is launched
    When I tap "Sign In"
    And I enter "user@example.com" in the email field
    And I enter "wrongpassword" in the password field
    And I tap "Login"
    Then I should see "Invalid password"
```

---

### YAML (`.yaml`)

Good for developers and CI pipelines. Structured and easy to generate programmatically.

```yaml
suite: authentication
cases:
  - title: Successful login
    steps:
      - action: tap
        target: "Sign In"
      - action: input
        target: "Email address"
        value: "user@example.com"
      - action: input
        target: "Password"
        value: "Password123!"
      - action: tap
        target: "Login"
      - action: assert_visible
        target: "Welcome"

  - title: Login with invalid password
    steps:
      - action: tap
        target: "Sign In"
      - action: input
        target: "Email address"
        value: "user@example.com"
      - action: input
        target: "Password"
        value: "wrongpassword"
      - action: tap
        target: "Login"
      - action: assert_visible
        target: "Invalid password"
```

---

### JSON (`.json`)

Same structure as YAML, useful for API-driven or generated test suites.

```json
{
  "suite": "authentication",
  "cases": [
    {
      "title": "Successful login",
      "steps": [
        { "action": "tap", "target": "Sign In" },
        { "action": "input", "target": "Email address", "value": "user@example.com" },
        { "action": "input", "target": "Password", "value": "Password123!" },
        { "action": "tap", "target": "Login" },
        { "action": "assert_visible", "target": "Welcome" }
      ]
    }
  ]
}
```

---

### CSV (`.csv`)

Good for large suites maintained in spreadsheets. Each row is one step.

```csv
suite,title,action,target,value
auth,Successful login,tap,Sign In,
auth,Successful login,input,Email address,user@example.com
auth,Successful login,input,Password,Password123!
auth,Successful login,tap,Login,
auth,Successful login,assert_visible,Welcome,
auth,Invalid password,tap,Sign In,
auth,Invalid password,input,Email address,user@example.com
auth,Invalid password,input,Password,wrongpassword
auth,Invalid password,tap,Login,
auth,Invalid password,assert_visible,Invalid password,
```

Required columns: `suite`, `title`, `action`, `target`. `value` is optional (used for `input` steps).

---

### Excel (`.xlsx`)

Same column structure as CSV. Use one sheet. First row must be the header row.

| suite | title | action | target | value |
|---|---|---|---|---|
| auth | Successful login | tap | Sign In | |
| auth | Successful login | input | Email address | user@example.com |
| auth | Successful login | assert_visible | Welcome | |

---

## Common Mistakes

| Mistake | Why it fails | Fix |
|---|---|---|
| Using resource IDs | Engine matches by screen text, not code | Use visible text from the UI |
| No assertion at end | Engine cannot determine pass/fail | Add a `verify` step |
| Test cases share state | Engine relaunches app before each test | Make every test self-contained |
| Referencing a string that's obfuscated in release APK | ProGuard/R8 mangles strings | Use debug build |
| Uploading production APK with emulator detection | App refuses to run | Use debug/staging build |
| Steps with ambiguous text (e.g., two buttons called "OK") | Engine taps the first match | Use more specific text or scroll to context first |

---

## Limits

| Limit | Value |
|---|---|
| File size | 10 MB max |
| Test cases per run | 100 max (excess cases are truncated with a warning) |
| Steps per test case | 30 max |
| Estimated runtime | Shown in UI after upload — plan accordingly |

---

## Need Help?

After uploading your file, the platform shows a **preview** of what was parsed before execution starts. If steps look wrong or warnings appear, adjust your file and re-upload — no run is started until you click **Start Execution**.
