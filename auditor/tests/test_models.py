import pytest
from pydantic import ValidationError

from app.models import UnlockRequest


@pytest.mark.parametrize("raw", ["9876543210", "+91 98765 43210", "098765-43210", "91-9876543210"])
def test_whatsapp_numbers_normalise(raw):
    assert UnlockRequest(name="Ravi", whatsapp=raw).whatsapp == "919876543210"


@pytest.mark.parametrize("raw", ["1234567890", "98765", "+1 415 555 0100 12"])
def test_bad_whatsapp_numbers_rejected(raw):
    with pytest.raises(ValidationError):
        UnlockRequest(name="Ravi", whatsapp=raw)


def test_blank_name_rejected_and_blank_business_is_none():
    with pytest.raises(ValidationError):
        UnlockRequest(name="   ", whatsapp="9876543210")
    assert UnlockRequest(name=" Ravi ", whatsapp="9876543210", business_name="  ").business_name is None
