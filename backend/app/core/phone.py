"""Normalising a phone number to E.164 (FR-04, FR-05).

A number is never guessed. One written without a country code is read with the region the
import explicitly declared; anything that is not a valid number for that region is refused
with a reason, never stored as a best effort (TDD section 4).
"""

import phonenumbers

# Reasons that reach import_job_errors. They name the problem, never the value.
INVALID = "PHONE_INVALID"
AMBIGUOUS = "PHONE_AMBIGUOUS_REGION"
MISSING = "PHONE_MISSING"


class UnreadablePhone(Exception):
    """The number cannot be stored. `code` is safe to show; the value is not included."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def to_e164(raw: str, default_region: str) -> str:
    """Returns the number in E.164, or raises UnreadablePhone with a reason.

    `default_region` is the two-letter region the file was read with. It applies only to
    numbers written without a country code; a number that already carries one is read as
    it stands, whatever the region says.
    """
    text = raw.strip().replace(" ", "")
    if not text:
        raise UnreadablePhone(MISSING)
    # 00 is how many countries write the international prefix.
    if text.startswith("00"):
        text = f"+{text[2:]}"
    international = text.startswith("+")
    if not international and not default_region:
        raise UnreadablePhone(AMBIGUOUS)
    try:
        parsed = phonenumbers.parse(text, None if international else default_region)
    except phonenumbers.NumberParseException as exc:
        if exc.error_type == phonenumbers.NumberParseException.INVALID_COUNTRY_CODE:
            raise UnreadablePhone(AMBIGUOUS) from exc
        raise UnreadablePhone(INVALID) from exc
    if not phonenumbers.is_valid_number(parsed):
        raise UnreadablePhone(INVALID)
    formatted: str = phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    return formatted
