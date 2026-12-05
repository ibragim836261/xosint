from types import SimpleNamespace
from uuid import uuid4

from app.modules.privacy import contains_personal_identifier, safe_target_label, url_contains_identifier
from app.notifications import completion_message


def test_sensitive_targets_are_masked_in_history_labels():
    assert safe_target_label("alice@example.org", "email_exposure") == "a***@example.org"
    assert safe_target_label("+1 (202) 555-0179", "phone_directory") == "•••0179"
    assert safe_target_label("https://images.example/user?signature=secret", "image_reverse") == "[authorized image]"
    assert contains_personal_identifier("alice@example.org")
    assert contains_personal_identifier("+1 (202) 555-0179")
    assert not contains_personal_identifier("example.org")
    assert url_contains_identifier("alice@example.org", "https://example.org/alice%40example.org")
    assert url_contains_identifier("+1 (202) 555-0179", "https://example.org/contact/12025550179")


def test_telegram_completion_uses_masked_label_and_https_sources_only():
    record = SimpleNamespace(
        id=uuid4(),
        module="phone_directory",
        status="completed",
        target_label="•••0179",
        results=[
            {"title": "Public organization contact", "url": "https://example.org/contact", "confidence": 0.6},
            {"title": "Unsafe link", "url": "http://127.0.0.1/"},
        ],
    )
    message = completion_message(record)
    assert "•••0179" in message
    assert "https://example.org/contact" in message
    assert "http://127.0.0.1" not in message
    assert "202) 555-0179" not in message
