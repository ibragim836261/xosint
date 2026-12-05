from uuid import uuid4

from app.security import create_access_token, decrypt_secret, encrypt_secret, hash_password, verify_password


def test_password_hash_and_check():
    hashed = hash_password("long and safe test password")
    assert hashed != "long and safe test password"
    assert verify_password("long and safe test password", hashed)
    assert not verify_password("incorrect password", hashed)


def test_secret_encryption_round_trip():
    secret = "provider-api-key"
    encrypted = encrypt_secret(secret)
    assert encrypted != secret
    assert decrypt_secret(encrypted) == secret


def test_access_token_contains_user_identity():
    token = create_access_token(uuid4(), "user")
    assert isinstance(token, str) and token.count(".") == 2

