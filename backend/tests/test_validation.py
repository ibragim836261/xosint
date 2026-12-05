import pytest

from app.modules.validation import normalize_domain, normalize_email, normalize_phone, normalize_username, safe_public_url


def test_normalize_username_strips_at_sign():
    assert normalize_username(" @alice_42 ") == "alice_42"


@pytest.mark.parametrize("value", ["", "a" * 31, "alice/../admin", "alice user"])
def test_rejects_invalid_username(value):
    with pytest.raises(ValueError):
        normalize_username(value)


def test_normalize_domain_accepts_idn_and_url():
    assert normalize_domain("https://Exämple.org/path") == "xn--exmple-cua.org"


@pytest.mark.parametrize("value", ["localhost", "10.0.0.1", "bad domain"])
def test_rejects_private_or_invalid_domain(value):
    with pytest.raises(ValueError):
        normalize_domain(value)


def test_email_normalization():
    assert normalize_email("Person@Example.com") == "Person@example.com"


def test_phone_requires_international_dialing_code():
    assert normalize_phone("+44 (20) 7183-8750") == "+442071838750"
    with pytest.raises(ValueError):
        normalize_phone("123")


def test_safe_url_rejects_http_and_local_host():
    with pytest.raises(ValueError):
        safe_public_url("http://example.com")
    with pytest.raises(ValueError):
        safe_public_url("https://127.0.0.1")

