"""Phase F2: per-run login credential resolution in the calibrator.

The login flow uses whichever account the uploaded file declared
(app.test_credentials), falling back to the deployment env/default when the run
has none — so existing (Shunya) behaviour is preserved.
"""

from __future__ import annotations

import pytest

from worker_dynamic import calibrator


@pytest.fixture(autouse=True)
def _reset_creds():
    """Isolate the module-level per-run credential holder between tests."""
    saved = calibrator._run_credentials
    calibrator._run_credentials = {}
    yield
    calibrator._run_credentials = saved


def test_defaults_when_no_run_credentials():
    assert calibrator._login_phone() == calibrator._TEST_PHONE
    assert calibrator._login_otp() == calibrator._TEST_OTP


def test_per_run_credentials_override_defaults():
    calibrator._run_credentials = {"mobile": "9998887777", "otp": "4321"}
    assert calibrator._login_phone() == "9998887777"
    assert calibrator._login_otp() == "4321"


def test_credential_key_aliases():
    calibrator._run_credentials = {"phone": "8001234567", "code": "0000"}
    assert calibrator._login_phone() == "8001234567"
    assert calibrator._login_otp() == "0000"


def test_unrelated_keys_fall_back_to_default():
    calibrator._run_credentials = {"email": "a@b.com"}
    assert calibrator._login_phone() == calibrator._TEST_PHONE
    assert calibrator._login_otp() == calibrator._TEST_OTP


def test_blank_value_falls_back_to_default():
    calibrator._run_credentials = {"mobile": "", "otp": None}  # type: ignore[dict-item]
    assert calibrator._login_phone() == calibrator._TEST_PHONE
    assert calibrator._login_otp() == calibrator._TEST_OTP


def test_non_string_value_is_coerced():
    calibrator._run_credentials = {"mobile": 9998887777, "otp": 4321}  # type: ignore[dict-item]
    assert calibrator._login_phone() == "9998887777"
    assert calibrator._login_otp() == "4321"
