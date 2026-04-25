import pytest

from services.credentials_service import _mask_key


def test_mask_key_long_value():
    raw = "abcdefghijklmnopqrstuvwxyz"
    masked = _mask_key(raw)
    assert masked.startswith("abcd")
    assert masked.endswith("wxyz")
    assert len(masked) == len(raw)


def test_mask_key_short_value():
    raw = "1234567"
    masked = _mask_key(raw)
    assert masked == "*******"

