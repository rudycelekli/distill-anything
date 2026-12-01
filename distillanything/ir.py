"""Version 1 typed IR. Workflows operate on input values and grant zero I/O."""
import re
from dataclasses import dataclass

from .codec import Invalid, decode, encode, fields

VERSION = 1
MAX_NODES = 64
MAX_STEPS = 16
MAX_ARGUMENT_LENGTH = 128
MAX_POINTERS = 16
POINTER_TYPES = {"json_text_at": str, "json_integer_at": int, "json_boolean_at": bool}
ALIAS_BASE_OPS = {f"{op}_first": op for op in POINTER_TYPES}
OPS = {
    "json_object": ("text", "record"),
    "text_field": ("record", "text"),
    "json_text_at": ("record", "text"),
    "json_integer_at": ("record", "integer"),
    "json_boolean_at": ("record", "boolean"),
    "string_steps": ("text", "text"),
    "bundle": ("scalar", "record"),
}
OPS.update({op: OPS[base] for op, base in ALIAS_BASE_OPS.items()})
SCALAR_TYPES = frozenset({"text", "integer", "boolean"})
STEPS = frozenset({"strip", "lower", "line_endings", "nfc"})
ID = re.compile(r"[a-z][a-z0-9_]{0,47}\Z")
_BAD_POINTER_ESCAPE = re.compile(r"~(?![01])")


class WorkflowValidationError(Invalid):
    """A workflow error with a JSON Pointer into the supplied document."""

    def __init__(self, message, pointer):
        super().__init__(message)
        self.pointer = pointer


def pointer_tokens(pointer):
    """Split a non-root JSON Pointer using RFC 6901 escape order."""
    if not pointer.startswith("/") or _BAD_POINTER_ESCAPE.search(pointer):
        raise Invalid("expected a non-root JSON Pointer with valid ~0 and ~1 escapes")
    return tuple(token.replace("~1", "/").replace("~0", "~") for token in pointer[1:].split("/"))


def pointer_default(op, config):
    """Read the optional scalar default from the string-based IR configuration."""
    if len(config) == 1:
        return None
    literal = config[1]
    if op == "json_text_at":
        return literal
    value = decode(literal)
    if type(value) is not POINTER_TYPES[op] or encode(value).decode("ascii") != literal:
        raise Invalid("expected a canonical JSON scalar of the selector type")
    return value


def _fields_at(value, names, pointer):
    try:
        fields(value, names)
    except Invalid as exc:
        raise WorkflowValidationError(str(exc), pointer) from exc


@dataclass(frozen=True)
class Node:
    id: str
    op: str
    args: tuple[str, ...]
    config: tuple[str, ...]
    observed: bool = False

    def document(self):
        return {"id": self.id, "op": self.op, "args": list(self.args),
                "config": list(self.config), "observed": self.observed}


@dataclass(frozen=True)
class Workflow:
    name: str
    nodes: tuple[Node, ...]
    output: str
    fallback: str

    def document(self):
        return {"version": VERSION, "name": self.name, "nodes": [n.document() for n in self.nodes],
                "output": self.output, "fallback": self.fallback, "permissions": []}


def parse(value):
    _fields_at(value, "version name nodes output fallback permissions", "")
    if type(value["version"]) is not int or value["version"] != VERSION:
        raise WorkflowValidationError("unsupported workflow version", "/version")
    if not isinstance(value["name"], str) or ID.fullmatch(value["name"]) is None:
        raise WorkflowValidationError("invalid workflow name", "/name")
    if value["permissions"] != []:
        raise WorkflowValidationError("workflow permissions must be empty", "/permissions")
    if value["fallback"] not in ("none", "baseline_once"):
        raise WorkflowValidationError("unsupported fallback policy", "/fallback")
    raw_nodes = value["nodes"]
    if type(raw_nodes) is not list or not 1 <= len(raw_nodes) <= MAX_NODES:
        raise WorkflowValidationError("invalid operation count", "/nodes")
    known = {"input": "text"}
    nodes = []
    for index, raw in enumerate(raw_nodes):
        pointer = f"/nodes/{index}"
        _fields_at(raw, "id op args config observed", pointer)
        ident, op, args, config, observed = (raw[k] for k in ("id", "op", "args", "config", "observed"))
        if not isinstance(ident, str) or ID.fullmatch(ident) is None or ident in known:
            raise WorkflowValidationError("invalid or duplicate operation identifier", pointer + "/id")
        if not isinstance(op, str) or op not in OPS:
            raise WorkflowValidationError("unknown operation", pointer + "/op")
        if type(observed) is not bool:
            raise WorkflowValidationError("observed must be a boolean", pointer + "/observed")
        for name, seq in (("args", args), ("config", config)):
            if type(seq) is not list or any(type(s) is not str or len(s) > MAX_ARGUMENT_LENGTH for s in seq):
                raise WorkflowValidationError("invalid operation arguments", pointer + "/" + name)
        input_type, output_type = OPS[op]
        if not args:
            raise WorkflowValidationError("operation requires an input", pointer + "/args")
        allowed_inputs = SCALAR_TYPES if input_type == "scalar" else (input_type,)
        for i, arg in enumerate(args):
            if known.get(arg) not in allowed_inputs:
                raise WorkflowValidationError("operation has unresolved or incompatible input",
                                              f"{pointer}/args/{i}")
        if op == "bundle":
            if len(args) != len(config) or not all(config) or len(set(config)) != len(config):
                raise WorkflowValidationError("bundle requires distinct keys for all inputs", pointer + "/config")
        elif len(args) != 1:
            raise WorkflowValidationError("operation requires exactly one input", pointer + "/args")
        if op == "json_object" and config:
            raise WorkflowValidationError("invalid JSON parser configuration", pointer + "/config")
        if op == "text_field" and (len(config) != 1 or not config[0]):
            raise WorkflowValidationError("text field requires one key", pointer + "/config")
        if op in POINTER_TYPES:
            if len(config) not in (1, 2):
                raise WorkflowValidationError(f"{op} requires a JSON Pointer and accepts an optional default",
                                              pointer + "/config")
            try:
                pointer_tokens(config[0])
            except Invalid as exc:
                raise WorkflowValidationError(str(exc), pointer + "/config/0") from exc
            try:
                pointer_default(op, config)
            except Invalid as exc:
                raise WorkflowValidationError(f"invalid {output_type} default", pointer + "/config/1") from exc
        if op in ALIAS_BASE_OPS:
            if not 4 <= len(config) <= MAX_POINTERS + 2:
                raise WorkflowValidationError("expected a default policy and at least two JSON Pointers",
                                              pointer + "/config")
            mode, literal, *paths = config
            if mode not in ("required", "default"):
                raise WorkflowValidationError("invalid pointer default policy", pointer + "/config/0")
            try:
                if mode == "default":
                    pointer_default(ALIAS_BASE_OPS[op], ("", literal))
                elif literal:
                    raise Invalid("required selector has a default")
            except Invalid as exc:
                raise WorkflowValidationError(f"invalid {output_type} default", pointer + "/config/1") from exc
            seen = set()
            for path_index, path in enumerate(paths, 2):
                location = f"{pointer}/config/{path_index}"
                try:
                    pointer_tokens(path)
                except Invalid as exc:
                    raise WorkflowValidationError(str(exc), location) from exc
                if path in seen:
                    raise WorkflowValidationError("duplicate JSON Pointer", location)
                seen.add(path)
        if op == "string_steps" and (not 1 <= len(config) <= MAX_STEPS or not set(config) <= STEPS):
            raise WorkflowValidationError("unsupported string step", pointer + "/config")
        nodes.append(Node(ident, op, tuple(args), tuple(config), observed))
        known[ident] = output_type
    output = value["output"]
    if not isinstance(output, str) or output == "input" or output not in known:
        raise WorkflowValidationError("invalid output reference", "/output")
    return Workflow(value["name"], tuple(nodes), output, value["fallback"])
