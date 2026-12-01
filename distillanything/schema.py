"""The portable editor schema for the version 1 workflow format."""
from .ir import MAX_ARGUMENT_LENGTH, MAX_NODES, MAX_STEPS, OPS, STEPS, VERSION


def workflow_schema():
    """Return an independent draft 2020-12 schema for workflow document shape."""
    identifier = r"^[a-z][a-z0-9_]{0,47}(?![\s\S])"
    pointer = {"pattern": r"^/(?:[^~]|~[01])*(?![\s\S])"}
    configs = {
        "json_object": {"maxItems": 0},
        "text_field": {"minItems": 1, "maxItems": 1, "items": {"minLength": 1}},
        "json_text_at": {"minItems": 1, "maxItems": 2, "prefixItems": [pointer]},
        "json_integer_at": {"minItems": 1, "maxItems": 1, "items": pointer},
        "json_boolean_at": {"minItems": 1, "maxItems": 1, "items": pointer},
        "string_steps": {"minItems": 1, "maxItems": MAX_STEPS, "items": {"enum": sorted(STEPS)}},
        "bundle": {"minItems": 1, "uniqueItems": True, "items": {"minLength": 1}},
    }
    rules = [
        {"if": {"properties": {"op": {"const": name}}, "required": ["op"]},
         "then": {"properties": {"config": config, **({"args": {"maxItems": 1}} if name != "bundle" else {})}}}
        for name, config in configs.items()
    ]
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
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
