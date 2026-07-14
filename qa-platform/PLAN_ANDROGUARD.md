# Plan: Androguard Enrichment + Smarter Heuristic Test Generation

> **Goal:** Replace the weak heuristic (`_heuristic_plan`) with one grounded in real
> APK structure — activity graph, permission usage, form input types, screen-level
> string constants — all extracted by Androguard with zero external dependencies.
>
> **No Gemini key required. No Ollama. No manual setup. Works in production on day one.**
>
> Status: PLANNED · Owner: Platform Eng · Date: 2026-06-17

---

## Why

The current heuristic reads 4 fields from `StaticReport` and ignores the rest:

| Used | Ignored |
|---|---|
| `launchable_activity` | `activities` (all other screens) |
| `ui_strings[:8]` (from strings.xml only) | `permissions` |
| `deeplinks[:4]` | `exported_components` |
| `endpoints_static[:4]` | `sdk_fingerprint` |

Result: single-step test cases (`launch → tap "Login"`, no assertion) and a padding
loop that fills to 10 with `launch → BACK`. These cases barely catch crashes under
random input.

Androguard (`pip install androguard`, no binary) reads the DEX bytecode and layout
XML directly from the APK. It gives us:
- which Activity starts which (navigation graph)
- which Activity calls `requestPermissions(CAMERA)` (permission test targets)
- which screens have password/email/phone fields (form validation tests)
- what strings each Activity class references (better tap targets than strings.xml)

---

## Files Touched

| File | Change |
|---|---|
| `services/worker_static/pyproject.toml` | add `androguard>=3.3.5` |
| `services/worker_static/worker_static/pipeline/androguard_extractor.py` | **NEW** — Androguard extraction logic |
| `services/worker_static/worker_static/analyzer.py` | call extractor after apktool block |
| `packages/shared/qa_shared/static_report.py` | add `ActivityEdge` model + 4 new fields |
| `services/worker_aigen/worker_aigen/generator.py` | rewrite `_heuristic_plan()` |
| `tests/unit/test_heuristic.py` | **NEW** — unit tests for new heuristic cases |

---

## Step 1 — Add Androguard dependency

**File:** `services/worker_static/pyproject.toml`

Add to `dependencies`:
```toml
"androguard>=3.3.5",
```

Androguard is pure Python. No apt, no brew, no binary. `uv sync` picks it up everywhere.

---

## Step 2 — New extractor: `androguard_extractor.py`

**File:** `services/worker_static/worker_static/pipeline/androguard_extractor.py`

Input: `apk_path: str`
Output: `dict` with 4 keys (all fail-safe — returns empty structures on any error)

### What it extracts

**`activity_graph`** — `list[dict]`
Each entry: `{"from": "com.example.LoginActivity", "to": "com.example.HomeActivity", "label": None}`

How: parse every `invoke-virtual` in DEX bytecode that calls `startActivity` or
`startActivityForResult`. The enclosing class is `from`, the Intent's component
string (if resolvable) is `to`. When the target isn't a string literal (dynamic
intent), record `to = None` and skip.

**`permission_to_activities`** — `dict[str, list[str]]`
Example: `{"android.permission.CAMERA": ["com.example.QRScanActivity"]}`

How: scan every class for calls to `checkSelfPermission`, `requestPermissions`, or
`ActivityCompat.requestPermissions`. Map the permission string literal to the
enclosing Activity class.

**`activity_input_types`** — `dict[str, list[str]]`
Example: `{"com.example.LoginActivity": ["textEmailAddress", "textPassword"]}`

How: Androguard exposes the raw layout XML bytes from the APK's `res/layout/` files.
Parse each XML, match `android:inputType` attributes, then correlate layout file name
to the Activity that inflates it (via `setContentView(R.layout.activity_login)` call
in bytecode). Fallback: if correlation fails, store under the layout filename as key.

**`class_strings`** — `dict[str, list[str]]`
Example: `{"com.example.LoginActivity": ["Sign In", "Forgot Password?", "Create Account"]}`

How: for each Activity class, collect every `const-string` instruction in its methods.
Filter out: package names, class names, URLs, strings under 3 chars or over 60 chars.
Keep only strings that look like UI labels (mixed case, spaces, punctuation).
Cap at 15 strings per class.

### Failure contract
Wrap the entire function in `try/except`. Return:
```python
{"activity_graph": [], "permission_to_activities": {}, 
 "activity_input_types": {}, "class_strings": {}}
```
on any error and append a note to `report.notes`. Never raise. The pipeline must
continue even if Androguard fails on a malformed APK.

---

## Step 3 — Expand StaticReport

**File:** `packages/shared/qa_shared/static_report.py`

Add new model above `StaticReport`:
```python
class ActivityEdge(BaseModel):
    from_activity: str
    to_activity: str | None  # None = dynamic intent, target unknown
    label: str | None = None
```

Add 4 new fields to `StaticReport`:
```python
# Androguard-derived (richer than apktool)
activity_graph: list[ActivityEdge] = Field(default_factory=list)
permission_to_activities: dict[str, list[str]] = Field(default_factory=dict)
activity_input_types: dict[str, list[str]] = Field(default_factory=dict)
class_strings: dict[str, list[str]] = Field(default_factory=dict)
```

These fields are optional with defaults so existing `StaticReport` JSON (from prior
runs) deserializes cleanly — no migration needed.

---

## Step 4 — Wire extractor into analyzer.py

**File:** `services/worker_static/worker_static/analyzer.py`

After the `apktool` decode block (step 2+3), before MobSF:
```python
# Androguard bytecode analysis — runs on the original APK, not the decoded dir
from worker_static.pipeline import androguard_extractor
ag = androguard_extractor.extract(apk_path)
report.activity_graph = [ActivityEdge(**e) for e in ag["activity_graph"] if e.get("to")]
report.permission_to_activities = ag["permission_to_activities"]
report.activity_input_types = ag["activity_input_types"]
report.class_strings = ag["class_strings"]
if ag.get("_note"):
    report.notes.append(ag["_note"])
```

---

## Step 5 — Rewrite `_heuristic_plan()`

**File:** `services/worker_aigen/worker_aigen/generator.py`

Replace the current `_heuristic_plan()` with one that generates these case types:

### 1. Smoke (always, priority 1)
Same as now: launch → wait 2s.
If `sdk_fingerprint.flutter or react_native`: add a note in rationale that
tap-by-text steps may need OCR self-heal.

### 2. Functional — activity navigation flows (from `activity_graph`)
For each edge `(A → B)` where B is not None, up to 6 edges:
```
title: "Navigate from <A short name> to <B short name>"
steps:
  LAUNCH → launchable_activity
  WAIT → 1500ms  (let A settle)
  TAP → first string in class_strings[A] that looks like a nav label
         (fallback: "continue", "next", "proceed")
  ASSERT_VISIBLE → first string in class_strings[B] (fallback: B short class name)
```

### 3. Functional — form validation (from `activity_input_types`)
For each activity with input types, up to 4 activities:

**Valid input case:**
```
title: "Submit valid form on <Activity short name>"
steps:
  LAUNCH → launchable_activity
  [navigate to the activity if not launchable — TAP using class_strings path]
  for each inputType:
    textEmailAddress → INPUT "test@example.com"
    textPassword / numberPassword → INPUT "Test@1234"
    phone → INPUT "5551234567"
    text (generic) → INPUT "Test Input"
    number → INPUT "42"
  TAP → first string in class_strings that looks like a submit (contains
        "submit", "save", "confirm", "sign in", "log in", "continue")
  WAIT → 2000ms
  oracle: "No crash, form submitted"
```

**Empty submission edge case:**
```
title: "Empty form submission on <Activity short name>"
steps:
  LAUNCH → launchable_activity
  TAP → same submit button label
  WAIT → 1000ms
  oracle: "Validation error shown, no crash"
```

### 4. Edge — permission flows (from `permission_to_activities`)
For each permission → activity mapping, up to 3 permissions:

**Grant path:**
```
title: "Grant <permission short name> → feature works"
steps:
  LAUNCH → launchable_activity
  WAIT → 1500ms
  TAP → first string in class_strings[activity] that implies triggering the feature
  WAIT → 2000ms  (permission dialog appears)
  oracle: "Permission dialog shown, feature activates after grant"
```

**Deny path:**
```
title: "Deny <permission short name> → graceful fallback"
steps:
  LAUNCH → launchable_activity
  WAIT → 1500ms
  TAP → same trigger label
  WAIT → 2000ms
  oracle: "App shows error message, no crash on permission denial"
```

### 5. Security — exported components (from `exported_components`)
For each exported component, up to 3:
```
title: "Exported component <short name> requires authentication"
suite: security (map to Suite.EDGE for now — no security suite in enum yet)
steps:
  LAUNCH → component directly (target = full class name)
  WAIT → 2000ms
  oracle: "Redirected to login, not accessing protected data directly"
```

### 6. Edge — deeplinks (same as now but with invalid variant)
For each deeplink scheme:
- Valid: `scheme://` → assert no crash (same as current)
- Invalid: `scheme://invalid_path_xyz` → assert no crash

### 7. A11y baseline (same as now)

### Padding
Only if total cases < 10 after all of the above — fill with generic
`launch → BACK` cases (same as current padding). In practice the new
generator will always produce > 10 cases for any non-trivial APK.

### Cap
Slice to 30 total cases max. Keep priority ordering:
smoke (1) → navigation flows (2) → form validation (2) → permission (3) →
security (3) → deeplinks (4) → a11y (4) → padding (5).

---

## Step 6 — Unit tests

**File:** `tests/unit/test_heuristic.py` (new)

Test cases:
1. `test_smoke_always_present` — empty report → at least 1 smoke case
2. `test_nav_flow_from_activity_graph` — report with 2 activity edges → 2 nav flow cases
3. `test_form_valid_case_email_password` — activity with `textEmailAddress` + `textPassword` → valid form case has INPUT steps with correct values
4. `test_form_empty_submission` — same activity → empty submission edge case generated
5. `test_permission_grant_and_deny` — `CAMERA` → `LoginActivity` in permission_to_activities → 2 cases (grant + deny)
6. `test_exported_component_security_case` — 1 exported component → 1 security case
7. `test_deeplink_valid_and_invalid` — 1 deeplink scheme → 2 cases (valid + invalid)
8. `test_total_cases_minimum_10` — always ≥ 10 cases
9. `test_total_cases_capped_at_30` — report with 50 activities → ≤ 30 cases
10. `test_androguard_extractor_graceful_failure` — bad APK path → returns empty dict, no raise

---

## Implementation order

Do these in sequence — each step unblocks the next:

1. `[ ]` Step 1: add Androguard to pyproject.toml + run `uv sync`
2. `[ ]` Step 2: write `androguard_extractor.py` + smoke-test it manually on a real APK
3. `[ ]` Step 3: add `ActivityEdge` + 4 new fields to `StaticReport`
4. `[ ]` Step 4: wire extractor into `analyzer.py`
5. `[ ]` Step 5: rewrite `_heuristic_plan()` in `generator.py`
6. `[ ]` Step 6: write unit tests
7. `[ ]` Verify end-to-end: upload APK → run → check test cases on run page show real flows

---

## What changes for the user

Before (current heuristic on a login app):
```
1. App launches to home screen  [smoke]
2. Interact with 'Login'        [functional] — launch → tap "Login"
3. Interact with 'Sign Up'      [functional] — launch → tap "Sign Up"
4. Navigate activity #1         [functional] — launch → BACK
5. Navigate activity #2         [functional] — launch → BACK
...
```

After (Androguard-enriched heuristic on same app):
```
1. App launches to home screen                          [smoke]
2. Navigate from SplashActivity to LoginActivity        [functional]
3. Navigate from LoginActivity to HomeActivity          [functional]
4. Submit valid form on LoginActivity                   [functional]
   → INPUT test@example.com, INPUT Test@1234, TAP "Sign In"
5. Empty form submission on LoginActivity               [edge]
   → TAP "Sign In" immediately, assert error shown
6. Grant CAMERA → QR scanner activates                 [edge]
7. Deny CAMERA → graceful fallback message              [edge]
8. Exported component ResetPasswordActivity requires auth [edge]
9. Open deeplink myapp://                               [edge]
10. Open deeplink myapp://invalid_path_xyz              [edge]
11. Primary screen has content descriptions             [a11y]
```

Real flows. Real assertions. Zero API keys.
