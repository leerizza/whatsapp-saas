"""Template models. The contract is docs/API_CONTRACT.yaml (TemplateInput, Template).

The name and language rules are the provider's own, which the contract types as plain
strings and migration 0003 enforces again in the database (D19).
"""

from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import Field

from app.schemas.workspaces import Model

type TemplateCategory = Literal["UTILITY", "MARKETING", "AUTHENTICATION"]
type TemplateState = Literal[
    "DRAFT", "PENDING", "APPROVED", "REJECTED", "PAUSED", "DISABLED", "ARCHIVED"
]

# Lower case, digits and underscore, as the provider requires.
TEMPLATE_NAME = r"^[a-z0-9_]+$"
# Two or three letters, optionally with a region, e.g. id, en_US.
TEMPLATE_LANGUAGE = r"^[a-z]{2,3}(_[A-Z]{2})?$"

type Name = Annotated[str, Field(min_length=1, max_length=512, pattern=TEMPLATE_NAME)]
type Language = Annotated[str, Field(pattern=TEMPLATE_LANGUAGE)]
type Components = Annotated[list[dict[str, Any]], Field(max_length=32)]


class TemplateInput(Model):
    """A draft, or a change to one. The account, name and language identify the template
    at the provider, so an edit must repeat them unchanged."""

    account_id: UUID
    name: Name
    language: Language
    category: TemplateCategory
    components: Components


class Template(Model):
    """A template together with the version a caller acts on, which is its newest one."""

    id: UUID
    account_id: UUID
    name: str
    language: str
    category: TemplateCategory
    components: list[dict[str, Any]]
    version_id: UUID
    version: int
    status: TemplateState


class SyncInput(Model):
    account_id: UUID
