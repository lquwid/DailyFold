"""Turn a Pydantic model into a JSON schema that structured outputs accepts.

Structured outputs needs `additionalProperties: false` on every object and doesn't support
numeric or length constraints. Every property is also marked required (nullable fields stay
nullable through `anyOf`), which keeps the model from silently skipping a field.
"""
from __future__ import annotations

import copy

from pydantic import BaseModel

_UNSUPPORTED = {
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
    "minLength", "maxLength", "minItems", "maxItems", "uniqueItems", "pattern",
    "default", "title", "examples",
}
_FORMATS = {"date-time", "time", "date", "duration", "email", "hostname", "uri", "ipv4", "ipv6", "uuid"}


def strict_schema(model: type[BaseModel]) -> dict:
    schema = copy.deepcopy(model.model_json_schema())
    _walk(schema)
    return schema


def _walk(node) -> None:
    if isinstance(node, list):
        for item in node:
            _walk(item)
        return
    if not isinstance(node, dict):
        return
    for key in list(node):
        if key in _UNSUPPORTED:
            node.pop(key)
    if "format" in node and node["format"] not in _FORMATS:
        node.pop("format")
    if node.get("type") == "object" or "properties" in node:
        node["additionalProperties"] = False
        node["required"] = list(node.get("properties", {}))
    for key, value in node.items():
        if key == "properties":
            for prop in value.values():
                _walk(prop)
        elif isinstance(value, (dict, list)):
            _walk(value)
