"""Campaign rules that need no database: rendering, eligibility order, hashing and money.

The renderer here is the one renderer (D30): the preview endpoint, the validation sample
and, from slice 3.2, the send all call it, so what a person previews is what is sent.

Variables. A template body names its variables `{{1}}`, `{{2}}` (or `{{name}}`). A campaign
maps each to a source:
- `full_name`, `email`, `external_reference`: the contact's own field;
- `attr:<key>`: a custom attribute of the contact;
- `text:<words>`: the same words for every recipient.
An empty value is missing, never sent as an empty parameter.
"""

import hashlib
import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo

import phonenumbers

type Purpose = Literal["APPOINTMENT", "ORDER_UPDATE", "CUSTOMER_CARE", "CONSENTED_MARKETING"]
type Exclusion = Literal[
    "ARCHIVED",
    "INVALID_NUMBER",
    "OPTED_OUT",
    "NO_CONSENT_FOR_PURPOSE",
    "MISSING_VARIABLE",
    "FREQUENCY_CAP",
]

# The order reasons are checked in; a contact gets the first that applies.
EXCLUSIONS: tuple[Exclusion, ...] = (
    "ARCHIVED",
    "INVALID_NUMBER",
    "OPTED_OUT",
    "NO_CONSENT_FOR_PURPOSE",
    "MISSING_VARIABLE",
    "FREQUENCY_CAP",
)

MAX_AUDIENCE = 10_000
QUOTE_LIFETIME = timedelta(minutes=30)
DEFAULT_FREQUENCY_CAP = 1  # D27: campaign messages per contact per 24 hours
DEFAULT_QUIET_HOURS = {"start": "21:00", "end": "08:00"}  # D27, workspace local time
FREQUENCY_WINDOW = timedelta(hours=24)

# D29: which template category each purpose may use.
CATEGORY_FOR_PURPOSE: dict[str, str] = {
    "APPOINTMENT": "UTILITY",
    "ORDER_UPDATE": "UTILITY",
    "CUSTOMER_CARE": "UTILITY",
    "CONSENTED_MARKETING": "MARKETING",
}

_PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_]{1,64})\s*\}\}")
_FIELDS = frozenset({"full_name", "email", "external_reference"})
_ATTRIBUTE = re.compile(r"^attr:[A-Za-z0-9_.-]{1,64}$")
_TEXT_MAX = 1024


def body_text(components: Sequence[Mapping[str, Any]]) -> str:
    """The body of a template. Only a body is submitted today, so only a body is drawn."""
    for component in components:
        if str(component.get("type", "")).upper() == "BODY":
            return str(component.get("text", ""))
    return ""


def placeholders(components: Sequence[Mapping[str, Any]]) -> list[str]:
    """The variables of the body, each once, in provider order: numbers by value."""
    found = dict.fromkeys(_PLACEHOLDER.findall(body_text(components)))
    numbered = sorted((name for name in found if name.isdigit()), key=int)
    named = [name for name in found if not name.isdigit()]
    return numbered + named


def valid_source(source: str) -> bool:
    if source in _FIELDS or _ATTRIBUTE.match(source):
        return True
    return source.startswith("text:") and 0 < len(source) - 5 <= _TEXT_MAX


def mapping_problem(variables: Iterable[str], mapping: Mapping[str, str]) -> str | None:
    """The 422 code a mapping earns against the template's variables, or None."""
    wanted = set(variables)
    if any(not valid_source(source) for source in mapping.values()):
        return "VARIABLE_SOURCE_INVALID"
    if set(mapping) - wanted or wanted - set(mapping):
        return "VARIABLE_UNMAPPED"
    return None


def resolve(source: str, contact: Mapping[str, Any]) -> str:
    if source.startswith("text:"):
        value: Any = source[5:]
    elif source.startswith("attr:"):
        value = (contact.get("custom_attributes") or {}).get(source[5:])
    else:
        value = contact.get(source)
    return "" if value is None else str(value).strip()


def variables_for(mapping: Mapping[str, str], contact: Mapping[str, Any]) -> dict[str, str]:
    return {name: resolve(source, contact) for name, source in mapping.items()}


@dataclass(frozen=True)
class Rendered:
    body: str
    components: list[dict[str, Any]]
    missing: list[str]


def render(components: Sequence[Mapping[str, Any]], values: Mapping[str, str]) -> Rendered:
    """The body as read and the parameters as sent. A missing value stays visible as its
    placeholder in the body and is listed; it is never sent empty."""
    names = placeholders(components)
    missing = [name for name in names if not values.get(name)]

    def fill(match: re.Match[str]) -> str:
        name = match.group(1)
        return values.get(name) or match.group(0)

    body = _PLACEHOLDER.sub(fill, body_text(components))
    parameters: list[dict[str, Any]] = []
    for name in names:
        parameter: dict[str, Any] = {"type": "text", "text": values.get(name, "")}
        if not name.isdigit():
            parameter["parameter_name"] = name
        parameters.append(parameter)
    sent = [{"type": "body", "parameters": parameters}] if parameters else []
    return Rendered(body=body, components=sent, missing=missing)


def preview_hash(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def country_of(phone_e164: str | None) -> str | None:
    if not phone_e164:
        return None
    try:
        region = phonenumbers.region_code_for_number(phonenumbers.parse(phone_e164, None))
    except phonenumbers.NumberParseException:
        return None
    return region if region and region != "ZZ" else None


def estimate_minor(amounts: Iterable[Decimal | None]) -> int | None:
    """Sum of per-message rates in minor units, rounded up (D7). None if any is unknown:
    an estimate that leaves out a recipient is not an upper bound."""
    total = Decimal(0)
    for amount in amounts:
        if amount is None:
            return None
        total += amount
    return math.ceil(total)


def period_of(moment: datetime, timezone: str) -> tuple[datetime, datetime]:
    """The calendar month around a moment, in the workspace's timezone, as UTC instants."""
    zone = ZoneInfo(timezone)
    local = moment.astimezone(zone)
    start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    following = (start + timedelta(days=32)).replace(day=1)
    return start.astimezone(UTC), following.astimezone(UTC)


def _clock(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def in_quiet_hours(moment: datetime, timezone: str, quiet: Mapping[str, str]) -> bool:
    """Whether a moment falls in the quiet hours (D27). An end before the start crosses
    midnight; equal start and end means no quiet hours. Used by dispatch in slice 3.2."""
    start, end = _clock(quiet["start"]), _clock(quiet["end"])
    now = moment.astimezone(ZoneInfo(timezone)).time()
    if start == end:
        return False
    if start < end:
        return start <= now < end
    return now >= start or now < end


def quiet_until(moment: datetime, timezone: str, quiet: Mapping[str, str]) -> datetime | None:
    """When a send held by the quiet hours may go (D27): the next local end time, in UTC.
    None outside the quiet hours. A send is deferred to it, never skipped."""
    if not in_quiet_hours(moment, timezone, quiet):
        return None
    zone = ZoneInfo(timezone)
    local = moment.astimezone(zone)
    end = datetime.combine(local.date(), _clock(quiet["end"]), tzinfo=zone)
    if end <= local:
        end = datetime.combine(local.date() + timedelta(days=1), _clock(quiet["end"]), zone)
    return end.astimezone(UTC)


def is_due(schedule_at: datetime | None, moment: datetime) -> bool:
    return schedule_at is None or schedule_at <= moment
