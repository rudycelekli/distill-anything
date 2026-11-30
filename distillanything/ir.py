"""Version 1 typed IR. Workflows operate on input values and grant zero I/O."""
import re
from dataclasses import dataclass

from .codec import Invalid, fields

VERSION = 1
MAX_NODES = 64
OPS = {
    "json_object": ("text", "record"),
    "text_field": ("record", "text"),
    "string_steps": ("text", "text"),
    "bundle": ("text", "record"),
}
STEPS = frozenset({"strip", "lower", "line_endings", "nfc"})
ID = re.compile(r"[a-z][a-z0-9_]{0,47}\Z")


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
    fields(value, "version name nodes output fallback permissions")
    if (type(value["version"]) is not int or value["version"] != VERSION
            or not isinstance(value["name"], str) or ID.fullmatch(value["name"]) is None
            or value["permissions"] != [] or value["fallback"] not in ("none", "baseline_once")):
        raise Invalid("unsupported workflow contract")
    raw_nodes = value["nodes"]
    if type(raw_nodes) is not list or not 1 <= len(raw_nodes) <= MAX_NODES:
        raise Invalid("invalid operation count")
    known = {"input": "text"}
    nodes = []
    for raw in raw_nodes:
        fields(raw, "id op args config observed")
        ident, op, args, config, observed = (raw[k] for k in ("id", "op", "args", "config", "observed"))
        if (not isinstance(ident, str) or ID.fullmatch(ident) is None or ident in known
                or not isinstance(op, str) or op not in OPS or type(observed) is not bool):
            raise Invalid("unknown or invalid operation")
        if not all(type(seq) is list and all(type(s) is str and len(s) <= 128 for s in seq)
                   for seq in (args, config)):
            raise Invalid("invalid operation arguments")
        input_type, output_type = OPS[op]
        if not args or any(known.get(arg) != input_type for arg in args):
            raise Invalid("operation has unresolved or incompatible inputs")
        if op == "bundle":
            if len(args) != len(config) or not all(config) or len(set(config)) != len(config):
                raise Invalid("bundle requires distinct keys for all inputs")
        elif len(args) != 1:
            raise Invalid("operation requires exactly one input")
        if op == "json_object" and config:
            raise Invalid("invalid JSON parser configuration")
        if op == "text_field" and (len(config) != 1 or not config[0]):
            raise Invalid("text field requires one key")
        if op == "string_steps" and (not 1 <= len(config) <= 16 or not set(config) <= STEPS):
            raise Invalid("unsupported string step")
        nodes.append(Node(ident, op, tuple(args), tuple(config), observed))
        known[ident] = output_type
    output = value["output"]
    if not isinstance(output, str) or output == "input" or output not in known:
        raise Invalid("invalid output reference")
    return Workflow(value["name"], tuple(nodes), output, value["fallback"])
