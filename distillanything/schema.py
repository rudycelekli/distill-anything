"""Portable editor schemas for workflows and webhook scaffolds."""
from .ir import ALIAS_BASE_OPS, MAX_ARGUMENT_LENGTH, MAX_NODES, MAX_POINTERS, MAX_STEPS, OPS, STEPS, VERSION


_IDENTIFIER = r"^[a-z][a-z0-9_]{0,47}(?![\s\S])"
_POINTER = r"^/(?:[^~]|~[01])*(?![\s\S])"
_DRAFT = "https://json-schema.org/draft/2020-12/schema"


def workflow_schema():
    """Return an independent draft 2020-12 schema for workflow document shape."""
    identifier = _IDENTIFIER
    pointer = {"pattern": _POINTER}
    configs = {
        "json_object": {"maxItems": 0},
        "text_field": {"minItems": 1, "maxItems": 1, "items": {"minLength": 1}},
        "json_text_at": {"minItems": 1, "maxItems": 2, "prefixItems": [pointer]},
        "json_integer_at": {"minItems": 1, "maxItems": 2,
                            "prefixItems": [pointer, {"pattern": r"^(?:0|-?[1-9][0-9]*)(?![\s\S])"}]},
        "json_boolean_at": {"minItems": 1, "maxItems": 2,
                            "prefixItems": [pointer, {"enum": ["false", "true"]}]},
        "string_steps": {"minItems": 1, "maxItems": MAX_STEPS, "items": {"enum": sorted(STEPS)}},
        "bundle": {"minItems": 1, "uniqueItems": True, "items": {"minLength": 1}},
    }
    for op, base in ALIAS_BASE_OPS.items():
        default = configs[base]["prefixItems"][1:] or [{}]
        configs[op] = {
            "minItems": 4, "maxItems": MAX_POINTERS + 2, "items": pointer,
            "oneOf": [
                {"prefixItems": [{"const": "required"}, {"const": ""}]},
                {"prefixItems": [{"const": "default"}, *default]},
            ],
            "prefixItems": [{}, {}],
        }
    rules = [
        {"if": {"properties": {"op": {"const": name}}, "required": ["op"]},
         "then": {"properties": {"config": config, **({"args": {"maxItems": 1}} if name != "bundle" else {})}}}
        for name, config in configs.items()
    ]
    return {
        "$schema": _DRAFT,
        "title": "Distill Anything Workflows v1",
        "description": "Document shape. Distill inspect also checks graph dependencies and matching bundle arity.",
        "type": "object",
        "required": ["version", "name", "nodes", "output", "fallback", "permissions"],
        "additionalProperties": False,
        "properties": {
            "version": {"type": "integer", "const": VERSION},
            "name": {"type": "string", "pattern": identifier},
            "fallback": {"enum": ["none", "baseline_once"]},
            "permissions": {"const": []},
            "output": {"type": "string", "pattern": identifier, "not": {"const": "input"}},
            "nodes": {"type": "array", "minItems": 1, "maxItems": MAX_NODES, "items": {"$ref": "#/$defs/node"}},
        },
        "$defs": {"node": {
            "type": "object",
            "required": ["id", "op", "args", "config", "observed"],
            "additionalProperties": False,
            "properties": {
                "id": {"type": "string", "pattern": identifier, "not": {"const": "input"}},
                "op": {"enum": list(OPS)},
                "args": {"type": "array", "minItems": 1, "items": {"type": "string", "pattern": identifier}},
                "config": {"type": "array", "items": {"type": "string", "maxLength": MAX_ARGUMENT_LENGTH}},
                "observed": {"type": "boolean"},
            },
            "allOf": rules,
        }},
    }


def webhook_schema():
    """Describe a webhook scaffold spec for editors without extra dependencies."""
    from .webhook import MAX_WEBHOOK_EXAMPLES, _FIELD_TYPES

    return {
        "$schema": _DRAFT,
        "title": "Distill Anything Webhook Scaffold v1",
        "description": "Shape checks for scaffold-webhook. The CLI also checks labels and the compiled workflow.",
        "type": "object",
        "additionalProperties": False,
        "required": ["version", "name", "fields", "examples"],
        "properties": {
            "version": {"const": 1},
            "name": {"type": "string", "pattern": _IDENTIFIER},
            "fields": {
                "type": "object", "minProperties": 1, "maxProperties": MAX_NODES - 2,
                "propertyNames": {"minLength": 1, "maxLength": MAX_ARGUMENT_LENGTH},
                "additionalProperties": {"$ref": "#/$defs/selector"},
            },
            "examples": {
                "type": "array", "minItems": 1, "maxItems": MAX_WEBHOOK_EXAMPLES,
                "items": {"$ref": "#/$defs/example"},
                "contains": {"required": ["expected"], "properties": {"expected": {"type": "object"}}},
            },
        },
        "$defs": {
            "selector": {
                "type": "object", "additionalProperties": False, "required": ["pointer", "steps"],
                "properties": {
                    "pointer": {"type": "string", "pattern": _POINTER, "maxLength": MAX_ARGUMENT_LENGTH},
                    "aliases": {
                        "type": "array", "minItems": 1, "maxItems": MAX_POINTERS - 1, "uniqueItems": True,
                        "items": {"type": "string", "pattern": _POINTER, "maxLength": MAX_ARGUMENT_LENGTH},
                    },
                    "steps": {"type": "array", "maxItems": MAX_STEPS, "items": {"enum": sorted(STEPS)}},
                    "type": {"enum": list(_FIELD_TYPES), "default": "text"},
                    "default": {},
                },
                "allOf": [
                    {
                        "if": {"properties": {"type": {"const": "text"}}},
                        "then": {"properties": {"default": {"type": "string", "maxLength": MAX_ARGUMENT_LENGTH}}},
                    },
                    *[
                        {"if": {"required": ["type"], "properties": {"type": {"const": kind}}},
                         "then": {"properties": {"default": {"type": kind}, "steps": {"maxItems": 0}}}}
                        for kind in _FIELD_TYPES if kind != "text"
                    ],
                ],
            },
            "example": {
                "type": "object", "additionalProperties": False, "required": ["id", "input", "expected"],
                "properties": {
                    "id": {"type": "string", "minLength": 1, "maxLength": 96},
                    "input": {"type": ["object", "string"]},
                    "expected": {"type": ["object", "null"], "minProperties": 1,
                                 "additionalProperties": {"type": ["string", "integer", "boolean"]}},
                },
            },
        },
    }
