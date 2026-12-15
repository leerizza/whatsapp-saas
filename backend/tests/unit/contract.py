"""Validates real responses against docs/API_CONTRACT.yaml."""

from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx
import yaml
from jsonschema import Draft202012Validator, FormatChecker

CONTRACT = Path(__file__).parents[3] / "docs" / "API_CONTRACT.yaml"
METHODS = {"get", "post", "put", "patch", "delete"}


@lru_cache
def contract() -> dict[str, Any]:
    document: dict[str, Any] = yaml.safe_load(CONTRACT.read_text())
    return document


def operations() -> dict[str, tuple[str, str, dict[str, Any]]]:
    return {
        operation["operationId"]: (method, path, operation)
        for path, item in contract()["paths"].items()
        for method, operation in item.items()
        if method in METHODS and "operationId" in operation
    }


def assert_matches(operation_id: str, response: httpx.Response) -> None:
    responses = operations()[operation_id][2]["responses"]
    status = str(response.status_code)
    assert status in responses, f"{operation_id} returned undocumented status {status}"
    schema = responses[status]["content"]["application/json"]["schema"]
    document = {**schema, "components": contract()["components"]}
    errors = [
        f"{error.json_path}: {error.message}"
        for error in Draft202012Validator(document, format_checker=FormatChecker()).iter_errors(
            response.json()
        )
    ]
    assert not errors, errors
