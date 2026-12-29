"""toolcall-guard core — pure-Python tool-call validation and JSON repair.

Standard library only. No network, no third-party dependencies.

Public API:
    MAX_INPUT_CHARS             -> int
    validate(args, schema)      -> list[dict]   (errors; empty == valid)
    correction_hint(errors)     -> str
    repair_json(s)              -> tuple[bool, object | None]
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

__all__ = ["MAX_INPUT_CHARS", "validate", "correction_hint", "repair_json"]

MAX_INPUT_CHARS = 1_000_000

_VALID_TYPES = frozenset({
    "object",
    "array",
    "string",
    "number",
    "integer",
    "boolean",
    "null",
})

_FENCE_OPEN_RE = re.compile(r"^(`{3,})[A-Za-z0-9_-]*[ \t]*$")


# --------------------------------------------------------------------------- #
# Type checking for the supported JSON-Schema subset.
# --------------------------------------------------------------------------- #

def _validate_type_spec(expected: Any) -> str | None:
    """Return an error message if ``expected`` contains an unknown/invalid type."""
    if isinstance(expected, str):
        if expected not in _VALID_TYPES:
            return f"unknown schema type '{expected}'"
        return None
    if isinstance(expected, (list, tuple)):
        if not expected:
            return "schema 'type' union must not be empty"
        for item in expected:
            if not isinstance(item, str) or item not in _VALID_TYPES:
                return f"unknown schema type {item!r}"
        return None
    return f"invalid schema 'type' specification: {expected!r}"


def _matches_type(value: Any, expected: Any) -> bool:
    """Return True if ``value`` matches a validated JSON-Schema ``type`` keyword.

    Note: ``bool`` is a subclass of ``int`` in Python, so integer/number
    types explicitly reject booleans to match JSON semantics.
    ``expected`` may be a list of type names (JSON-Schema union, e.g.
    ``["string", "null"]``): the value must match at least one of them.
    """
    if isinstance(expected, (list, tuple)):
        return any(_matches_type(value, item) for item in expected)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return ((isinstance(value, int) and not isinstance(value, bool))
                or (isinstance(value, float) and math.isfinite(value)))
    return False


def _json_equal(value: Any, candidate: Any) -> bool:
    """Compare JSON values without Python's nested True == 1 equivalence."""
    if isinstance(value, bool) or isinstance(candidate, bool):
        return isinstance(value, bool) and isinstance(candidate, bool) and value == candidate
    if isinstance(value, list) or isinstance(candidate, list):
        return (isinstance(value, list) and isinstance(candidate, list)
                and len(value) == len(candidate)
                and all(_json_equal(a, b) for a, b in zip(value, candidate)))
    if isinstance(value, dict) or isinstance(candidate, dict):
        return (isinstance(value, dict) and isinstance(candidate, dict)
                and value.keys() == candidate.keys()
                and all(_json_equal(value[key], candidate[key]) for key in value))
    return value == candidate


def _in_enum(value: Any, enum: Any) -> bool:
    """JSON-aware membership, including nested arrays and objects."""
    return isinstance(enum, (list, tuple)) and any(_json_equal(value, item) for item in enum)


def _join_path(prefix: str, key: str) -> str:
    return f"{prefix}.{key}" if prefix else key


def _join_index(prefix: str, idx: int) -> str:
    return f"{prefix}[{idx}]" if prefix else f"[{idx}]"


def _is_finite_number(val: Any) -> bool:
    if isinstance(val, bool):
        return False
    if isinstance(val, int):
        return True
    return isinstance(val, float) and math.isfinite(val)


def _validate_node(value: Any, schema: dict, path: str, errors: list) -> None:
    """Recursively validate ``value`` against ``schema``, appending errors."""
    if not isinstance(schema, dict):
        errors.append({
            "path": path or "<root>",
            "message": "schema must be an object",
            "kind": "schema",
        })
        return

    expected_type = schema.get("type")
    if expected_type is not None:
        type_err = _validate_type_spec(expected_type)
        if type_err is not None:
            errors.append({
                "path": path or "<root>",
                "message": type_err,
                "kind": "schema",
            })
            return
        if not _matches_type(value, expected_type):
            errors.append({
                "path": path or "<root>",
                "message": (
                    f"expected type '{expected_type}', "
                    f"got '{type(value).__name__}'"
                ),
                "kind": "type",
            })
            # Type is wrong; deeper structural checks would be noise.
            return

    enum = schema.get("enum")
    if enum is not None and not _in_enum(value, enum):
        errors.append({
            "path": path or "<root>",
            "message": f"value {value!r} is not one of {enum!r}",
            "kind": "enum",
        })

    # Numeric bounds (minimum / maximum)
    if _is_finite_number(value):
        if "minimum" in schema:
            minimum = schema["minimum"]
            if not _is_finite_number(minimum):
                errors.append({
                    "path": path or "<root>",
                    "message": f"invalid schema 'minimum': {minimum!r}",
                    "kind": "schema",
                })
            elif value < minimum:
                errors.append({
                    "path": path or "<root>",
                    "message": f"value {value!r} is less than minimum {minimum!r}",
                    "kind": "minimum",
                })
        if "maximum" in schema:
            maximum = schema["maximum"]
            if not _is_finite_number(maximum):
                errors.append({
                    "path": path or "<root>",
                    "message": f"invalid schema 'maximum': {maximum!r}",
                    "kind": "schema",
                })
            elif value > maximum:
                errors.append({
                    "path": path or "<root>",
                    "message": f"value {value!r} exceeds maximum {maximum!r}",
                    "kind": "maximum",
                })

    # String length bounds (minLength / maxLength)
    if isinstance(value, str):
        if "minLength" in schema:
            min_len = schema["minLength"]
            if isinstance(min_len, bool) or not isinstance(min_len, int) or min_len < 0:
                errors.append({
                    "path": path or "<root>",
                    "message": f"invalid schema 'minLength': {min_len!r}",
                    "kind": "schema",
                })
            elif len(value) < min_len:
                errors.append({
                    "path": path or "<root>",
                    "message": f"string length {len(value)} is less than minLength {min_len}",
                    "kind": "minLength",
                })
        if "maxLength" in schema:
            max_len = schema["maxLength"]
            if isinstance(max_len, bool) or not isinstance(max_len, int) or max_len < 0:
                errors.append({
                    "path": path or "<root>",
                    "message": f"invalid schema 'maxLength': {max_len!r}",
                    "kind": "schema",
                })
            elif len(value) > max_len:
                errors.append({
                    "path": path or "<root>",
                    "message": f"string length {len(value)} exceeds maxLength {max_len}",
                    "kind": "maxLength",
                })

    # Object validation (required, properties, additionalProperties)
    if isinstance(value, dict):
        properties = schema.get("properties")
        required = schema.get("required")
        if isinstance(required, list):
            for key in required:
                if key not in value:
                    errors.append({
                        "path": _join_path(path, key),
                        "message": f"required field '{key}' is missing",
                        "kind": "required",
                    })
        known_props = set(properties.keys()) if isinstance(properties, dict) else set()
        if isinstance(properties, dict):
            for key, subschema in properties.items():
                if key in value:
                    _validate_node(
                        value[key], subschema, _join_path(path, key), errors
                    )
        if "additionalProperties" in schema:
            addl = schema["additionalProperties"]
            extra_keys = [k for k in value if k not in known_props]
            if addl is False:
                for key in extra_keys:
                    errors.append({
                        "path": _join_path(path, key),
                        "message": f"additional property '{key}' is not allowed",
                        "kind": "additionalProperties",
                    })
            elif isinstance(addl, dict):
                for key in extra_keys:
                    _validate_node(value[key], addl, _join_path(path, key), errors)
            elif addl is not True:
                errors.append({
                    "path": path or "<root>",
                    "message": f"invalid schema 'additionalProperties': {addl!r}",
                    "kind": "schema",
                })

    # Array validation (items)
    if isinstance(value, list) and "items" in schema:
        items_schema = schema["items"]
        if isinstance(items_schema, dict):
            for idx, elem in enumerate(value):
                _validate_node(elem, items_schema, _join_index(path, idx), errors)
        elif isinstance(items_schema, list):
            for idx, elem in enumerate(value):
                if idx < len(items_schema):
                    _validate_node(elem, items_schema[idx], _join_index(path, idx), errors)
        else:
            errors.append({
                "path": path or "<root>",
                "message": f"invalid schema 'items': {items_schema!r}",
                "kind": "schema",
            })


def validate(args: Any, schema: dict) -> list:
    """Validate ``args`` against the supported JSON-Schema subset.

    Returns a list of error dicts, each shaped as::

        {"path": str, "message": str, "kind": str}

    ``kind`` is one of ``type``, ``required``, ``enum``, ``minimum``,
    ``maximum``, ``minLength``, ``maxLength``, ``additionalProperties``,
    ``schema``. An empty list means the arguments are valid.
    """
    if not isinstance(schema, dict):
        return [{
            "path": "<root>",
            "message": "schema must be an object",
            "kind": "schema",
        }]
    errors: list = []
    _validate_node(args, schema, "", errors)
    return errors


# --------------------------------------------------------------------------- #
# Correction hint generation.
# --------------------------------------------------------------------------- #

def correction_hint(errors: list) -> str:
    """Render ``errors`` into a structured correction note for the model.

    The note names every offending field path so the model can target its
    next attempt instead of regenerating the whole payload blindly.
    """
    if not errors:
        return "All arguments are valid. No corrections needed."

    lines = [
        f"Found {len(errors)} problem(s) with the tool-call arguments. "
        "Fix each field below and resubmit:"
    ]
    for i, e in enumerate(errors, 1):
        path = e.get("path", "<unknown>")
        kind = e.get("kind", "error")
        message = e.get("message", "")
        lines.append(f"  {i}. field '{path}' [{kind}]: {message}")
    lines.append(
        "Only change the listed fields; keep all other fields exactly as they were."
    )
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Best-effort JSON repair.
# --------------------------------------------------------------------------- #

def _strip_markdown_fences(s: str) -> str:
    """Strip a surrounding Markdown fenced code block (e.g. ```json ... ```)."""
    stripped = s.strip()
    if not stripped.startswith("```"):
        return s
    first_nl = stripped.find("\n")
    if first_nl == -1:
        return s
    first_line = stripped[:first_nl].strip()
    match = _FENCE_OPEN_RE.match(first_line)
    if not match:
        return s
    fence = match.group(1)
    rest = stripped[first_nl + 1:]
    rstripped = rest.rstrip()
    if rstripped.endswith(fence):
        # Remove the closing fence line cleanly.
        idx = rstripped.rfind(fence)
        before = rstripped[:idx]
        if before == "" or before.endswith("\n") or before.endswith("\r"):
            rest = before
    return rest.strip()


def _strip_line_comments(s: str) -> str:
    """Strip // line comments outside single- and double-quoted strings."""
    out: list = []
    i = 0
    n = len(s)
    in_string = False
    quote = ""
    escaped = False
    while i < n:
        ch = s[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                in_string = False
            i += 1
            continue
        if ch in ('"', "'"):
            in_string = True
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and s[i + 1] == "/":
            i += 2
            while i < n and s[i] not in ("\n", "\r"):
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _replace_python_literals(s: str) -> str:
    """Rewrite standalone True/False/None outside strings to true/false/null."""
    mapping = {"True": "true", "False": "false", "None": "null"}
    out: list = []
    i = 0
    n = len(s)
    in_string = False
    quote = ""
    escaped = False
    while i < n:
        ch = s[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                in_string = False
            i += 1
            continue
        if ch in ('"', "'"):
            in_string = True
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (s[i].isalnum() or s[i] == "_"):
                i += 1
            word = s[start:i]
            out.append(mapping.get(word, word))
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _strip_trailing_commas(s: str) -> str:
    """Remove commas that directly precede a closing ``}`` or ``]``.

    Skips characters inside string literals so commas in strings survive.
    """
    out: list = []
    in_string = False
    quote = ""
    escaped = False
    n = len(s)
    for idx, ch in enumerate(s):
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                in_string = False
            continue

        if ch in ('"', "'"):
            in_string = True
            quote = ch
            out.append(ch)
            continue

        if ch == ",":
            # Look ahead past whitespace for a closing bracket.
            j = idx + 1
            while j < n and s[j] in " \t\r\n":
                j += 1
            if j < n and s[j] in "}]":
                continue  # drop this trailing comma
        out.append(ch)
    return "".join(out)


def _convert_single_quotes(s: str) -> str:
    """Convert single-quoted string literals to double-quoted ones.

    Escapes any embedded double quotes so the result stays valid JSON.
    Double-quoted regions are passed through untouched.
    """
    out: list = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == '"':
            # Copy an existing double-quoted string verbatim.
            out.append(ch)
            i += 1
            while i < n:
                c = s[i]
                out.append(c)
                if c == "\\" and i + 1 < n:
                    out.append(s[i + 1])
                    i += 2
                    continue
                i += 1
                if c == '"':
                    break
            continue
        if ch == "'":
            # Rewrite a single-quoted string as double-quoted.
            out.append('"')
            i += 1
            closed = False
            while i < n:
                c = s[i]
                if c == "\\" and i + 1 < n:
                    if s[i + 1] == "'":
                        out.append("'")  # JSON needs no escape for an apostrophe.
                    else:
                        out.append(c)
                        out.append(s[i + 1])
                    i += 2
                    continue
                if c == "'":
                    i += 1
                    closed = True
                    break
                if c == '"':
                    out.append('\\"')
                    i += 1
                    continue
                out.append(c)
                i += 1
            if not closed:
                raise ValueError("Unterminated single-quoted string")
            out.append('"')
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _balance_brackets(s: str) -> str:
    """Append closing brackets/braces for any left open outside of strings."""
    stack: list = []
    in_string = False
    quote = ""
    escaped = False
    for ch in s:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                in_string = False
            continue
        if ch in ('"', "'"):
            in_string = True
            quote = ch
        elif ch in "{[":
            stack.append(ch)
        elif ch == "}":
            if stack and stack[-1] == "{":
                stack.pop()
        elif ch == "]":
            if stack and stack[-1] == "[":
                stack.pop()
    closers = {"{": "}", "[": "]"}
    suffix = "".join(closers[c] for c in reversed(stack))
    return s + suffix


def _reject_constant(value):
    raise ValueError("Non-finite JSON number: " + value)


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("JSON number overflow")
    return number


def _strict_loads(source):
    return json.loads(source, parse_constant=_reject_constant, parse_float=_finite_float)


def repair_json(s: str):
    """Best-effort repair of common broken JSON.

    Enforces ``MAX_INPUT_CHARS`` and repairs Markdown ```` ```json ```` fences,
    ``//`` line comments, single-quoted strings, Python ``True``/``False``/``None``
    literals, trailing commas, and missing closing brackets/braces.

    Returns ``(True, parsed_obj)`` on success or ``(False, None)`` on failure.
    """
    if not isinstance(s, str) or len(s) > MAX_INPUT_CHARS or not s.strip():
        return (False, None)

    # Fast path: already valid.
    try:
        return (True, _strict_loads(s))
    except RecursionError:
        # Pathologically deep nesting: refuse instead of crashing the caller.
        return (False, None)
    except (ValueError, TypeError):
        pass

    candidate = _strip_markdown_fences(s)
    if not candidate:
        return (False, None)
    if candidate != s:
        try:
            return (True, _strict_loads(candidate))
        except RecursionError:
            return (False, None)
        except (ValueError, TypeError):
            pass

    try:
        candidate = _strip_line_comments(candidate)
        candidate = _convert_single_quotes(candidate)
        candidate = _replace_python_literals(candidate)
        candidate = _strip_trailing_commas(candidate)
        candidate = _balance_brackets(candidate)
        # Balancing may have exposed a fresh trailing comma; strip once more.
        candidate = _strip_trailing_commas(candidate)
        return (True, _strict_loads(candidate))
    except (ValueError, TypeError, RecursionError):
        return (False, None)
