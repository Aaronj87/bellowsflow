"""Template references: {{node_id.output}} and {{node_id.output.field.sub}}.

Templates appear inside node config strings. Resolution rules:

- A string that is exactly one reference returns the referenced value with
  its original type preserved (dict, list, number, bool).
- References embedded in a longer string are stringified (dicts and lists
  become compact JSON).
- ``{{input.field}}`` reads the run's input values.
- A reference to a node that has not produced output, or to a missing
  field, raises TemplateError. The engine turns that into a node error;
  references are never silently replaced with blank strings.
"""
import json
import re

REF_RE = re.compile(r"\{\{\s*([A-Za-z0-9_-]+)\.output((?:\.[A-Za-z0-9_-]+)*)\s*\}\}")
INPUT_RE = re.compile(r"\{\{\s*input((?:\.[A-Za-z0-9_-]+)+)\s*\}\}")
ANY_REF_RE = re.compile(r"\{\{([^{}]+)\}\}")


class TemplateError(Exception):
    pass


def find_references(value):
    """Return the set of node ids referenced anywhere inside a config value."""
    found = set()
    if isinstance(value, str):
        for m in REF_RE.finditer(value):
            found.add(m.group(1))
    elif isinstance(value, dict):
        for v in value.values():
            found |= find_references(v)
    elif isinstance(value, list):
        for v in value:
            found |= find_references(v)
    return found


def _lookup(node_id, path, outputs, inputs):
    if node_id == "input":
        value = inputs
    elif node_id in outputs:
        value = outputs[node_id]
    else:
        raise TemplateError(
            f"Reference to '{node_id}.output' but node '{node_id}' has not "
            "produced output (missing, skipped, or not yet executed)."
        )
    if path:
        for part in path.strip(".").split("."):
            if isinstance(value, dict) and part in value:
                value = value[part]
            elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
                value = value[int(part)]
            else:
                raise TemplateError(
                    f"Reference '{node_id}.output{path}' cannot be resolved: "
                    f"field '{part}' does not exist."
                )
    return value


def _stringify(value):
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str)
    return str(value)


def resolve_string(text, outputs, inputs):
    if not isinstance(text, str):
        return text
    whole_in = INPUT_RE.fullmatch(text.strip())
    if whole_in:
        return _lookup("input", whole_in.group(1), outputs, inputs)
    whole = REF_RE.fullmatch(text.strip())
    if whole:
        return _lookup(whole.group(1), whole.group(2), outputs, inputs)

    def repl_in(m):
        return _stringify(_lookup("input", m.group(1), outputs, inputs))

    text = INPUT_RE.sub(repl_in, text)

    def repl(m):
        return _stringify(_lookup(m.group(1), m.group(2), outputs, inputs))

    return REF_RE.sub(repl, text)


def resolve(value, outputs, inputs):
    """Recursively resolve templates in strings, dicts, and lists."""
    if isinstance(value, str):
        return resolve_string(value, outputs, inputs)
    if isinstance(value, dict):
        return {k: resolve(v, outputs, inputs) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, outputs, inputs) for v in value]
    return value
