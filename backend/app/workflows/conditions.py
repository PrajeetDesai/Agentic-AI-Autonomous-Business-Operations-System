"""Workflow condition evaluation and message templating."""
from __future__ import annotations

import re
from typing import Any

OPERATORS: dict[str, str] = {
    "eq": "equals",
    "ne": "does not equal",
    "gt": "greater than",
    "gte": "greater than or equal",
    "lt": "less than",
    "lte": "less than or equal",
    "contains": "contains",
    "not_contains": "does not contain",
    "in": "is one of (comma separated)",
    "not_in": "is not one of (comma separated)",
    "exists": "has a value",
    "not_exists": "is empty",
    "is_true": "is true",
    "is_false": "is false",
}

_MISSING = object()


def resolve(context: dict[str, Any], path: str) -> Any:
    current: Any = context
    for part in (path or "").split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return _MISSING
    return current


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_list(value: Any) -> list[str]:
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip().lower() for v in value]
    return [v.strip().lower() for v in str(value or "").split(",") if v.strip()]


def evaluate_condition(condition: dict[str, Any], context: dict[str, Any]) -> bool:
    op = condition.get("op", "eq")
    if op not in OPERATORS:
        raise ValueError(f"Unknown condition operator '{op}'")
    actual = resolve(context, condition.get("field", ""))
    expected = condition.get("value")
    if op == "exists":
        return actual is not _MISSING and actual not in (None, "", [], {})
    if op == "not_exists":
        return actual is _MISSING or actual in (None, "", [], {})
    if actual is _MISSING:
        return False
    if op == "is_true":
        return bool(actual) is True
    if op == "is_false":
        return not bool(actual)
    if op in ("gt", "gte", "lt", "lte"):
        a, b = _number(actual), _number(expected)
        if a is None or b is None:
            return False
        return {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]
    if op in ("contains", "not_contains"):
        haystack = [str(x).lower() for x in actual] if isinstance(actual, (list, tuple)) else str(actual).lower()
        found = str(expected).lower() in haystack
        return found if op == "contains" else not found
    if op in ("in", "not_in"):
        found = str(actual).strip().lower() in _as_list(expected)
        return found if op == "in" else not found
    a_num, b_num = _number(actual), _number(expected)
    if a_num is not None and b_num is not None and not isinstance(actual, bool):
        equal = a_num == b_num
    elif isinstance(actual, bool) or str(expected).lower() in ("true", "false"):
        equal = bool(actual) == (str(expected).lower() == "true" if isinstance(expected, str) else bool(expected))
    else:
        equal = str(actual).strip().lower() == str(expected).strip().lower()
    return equal if op == "eq" else not equal


def conditions_match(conditions: list[dict[str, Any]] | dict[str, Any] | None, context: dict[str, Any],
                     match: str = "all") -> bool:
    if not conditions:
        return True
    if isinstance(conditions, dict):
        conditions = [conditions]
    results = [evaluate_condition(c, context) for c in conditions]
    return any(results) if match == "any" else all(results)


def validate_conditions(conditions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned = []
    for c in conditions or []:
        field = str(c.get("field", "")).strip()
        op = c.get("op", "eq")
        if not field:
            raise ValueError("Every condition needs a field")
        if not re.fullmatch(r"[A-Za-z0-9_.]+", field):
            raise ValueError(f"Invalid condition field '{field}'")
        if op not in OPERATORS:
            raise ValueError(f"Unknown condition operator '{op}'")
        cleaned.append({"field": field, "op": op, "value": c.get("value")})
    return cleaned


_PLACEHOLDER = re.compile(r"\{([A-Za-z0-9_.]+)\}")


def render(template: str, context: dict[str, Any]) -> str:
    """Replace {placeholders} with context values; unknown placeholders are left untouched."""
    def replace(match: re.Match) -> str:
        value = resolve(context, match.group(1))
        if value is _MISSING or value is None:
            return match.group(0)
        if isinstance(value, list):
            return ", ".join(str(v) for v in value[:10])
        return str(value)

    return _PLACEHOLDER.sub(replace, template or "")
