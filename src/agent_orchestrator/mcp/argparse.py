from __future__ import annotations

from typing import Any

from ..errors import ValidationError


def require_str(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"'{key}' must be a non-empty string")
    return value.strip()


def optional_str(args: dict[str, Any], key: str) -> str | None:
    value = args.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError(f"'{key}' must be a string")
    trimmed = value.strip()
    return trimmed or None


def optional_str_list(args: dict[str, Any], key: str) -> list[str] | None:
    value = args.get(key)
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValidationError(f"'{key}' must be a list of strings")
    return [item.strip() for item in value if item.strip()]


def optional_object(args: dict[str, Any], key: str) -> dict[str, Any] | None:
    value = args.get(key)
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValidationError(f"'{key}' must be an object")
    return value


def optional_int(args: dict[str, Any], key: str, default: int) -> int:
    value = args.get(key, default)
    if not isinstance(value, int):
        raise ValidationError(f"'{key}' must be an integer")
    return value


def optional_float(args: dict[str, Any], key: str, default: float) -> float:
    value = args.get(key, default)
    if not isinstance(value, (int, float)):
        raise ValidationError(f"'{key}' must be a number")
    return float(value)


def optional_bool(args: dict[str, Any], key: str, default: bool) -> bool:
    value = args.get(key, default)
    if not isinstance(value, bool):
        raise ValidationError(f"'{key}' must be a boolean")
    return value
