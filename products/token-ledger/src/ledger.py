"""token-ledger core: re-derive per-event LLM cost, attribute it, detect spikes.

Pure stdlib. No network, no third-party deps. All prices are USD per 1,000
tokens. See SPEC.md for the full data and interface contracts.
"""
from __future__ import annotations

import json
import math
import os
from typing import Dict, List, Mapping, Optional, Sequence

# Dated public reference pricing table (USD per 1,000 tokens).
# Provider rates change frequently and enterprise/BYOK contracts vary: override
# via the `pricing` argument or TOKEN_LEDGER_PRICING_JSON for authoritative
# billing attribution. Fixture aliases (model-small/medium/large, embed-small)
# are retained for backward-compatible tests and examples.
PRICING_AS_OF = "2026-12"
PRICING_ENV_VAR = "TOKEN_LEDGER_PRICING_JSON"

PRICING: Dict[str, Dict[str, float]] = {
    # Public reference rates (USD per 1,000 tokens, as of PRICING_AS_OF)
    "gpt-4o": {"input": 0.0025, "output": 0.0100},
    "gpt-4o-mini": {"input": 0.00015, "output": 0.0006},
    "gpt-4.1": {"input": 0.0020, "output": 0.0080},
    "gpt-4.1-mini": {"input": 0.0004, "output": 0.0016},
    "o3-mini": {"input": 0.0011, "output": 0.0044},
    "claude-sonnet-4": {"input": 0.0030, "output": 0.0150},
    "claude-opus-4": {"input": 0.0150, "output": 0.0750},
    "claude-haiku-3.5": {"input": 0.0008, "output": 0.0040},
    "gemini-2.5-pro": {"input": 0.00125, "output": 0.0100},
    "gemini-2.5-flash": {"input": 0.00015, "output": 0.0006},
    "text-embedding-3-small": {"input": 0.00002, "output": 0.0},
    # Illustrative fixture aliases (preserved for backward compatibility)
    "model-small": {"input": 0.0005, "output": 0.0015},
    "model-medium": {"input": 0.003, "output": 0.015},
    "model-large": {"input": 0.015, "output": 0.075},
    "embed-small": {"input": 0.0001, "output": 0.0000},
}

_UNKNOWN = "unknown"
_ROUND = 10


def _validate_rate(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a finite non-negative number")
    rate = float(value)
    if not math.isfinite(rate) or rate < 0:
        raise ValueError(f"{label} must be a finite non-negative number")
    return rate


def _validate_pricing_mapping(mapping: Mapping) -> Dict[str, Dict[str, float]]:
    if not isinstance(mapping, Mapping):
        raise ValueError("pricing must be a mapping of model -> {input, output}")
    validated: Dict[str, Dict[str, float]] = {}
    for model, rates in mapping.items():
        if not isinstance(model, str) or not model.strip():
            raise ValueError("pricing model names must be non-empty strings")
        if not isinstance(rates, Mapping) or "input" not in rates or "output" not in rates:
            raise ValueError(f"Incomplete pricing for model: {model}")
        validated[model] = {
            "input": _validate_rate(rates["input"], f"pricing[{model!r}].input"),
            "output": _validate_rate(rates["output"], f"pricing[{model!r}].output"),
        }
    return validated


def load_pricing(
    override: Optional[Mapping] = None,
    env_var: str = PRICING_ENV_VAR,
) -> Dict[str, Dict[str, float]]:
    """Build an effective pricing table: reference PRICING <- env JSON <- override.

    Raises ValueError if the environment JSON or explicit override is malformed.
    """
    merged: Dict[str, Dict[str, float]] = {
        model: dict(rates) for model, rates in PRICING.items()
    }
    raw_env = os.environ.get(env_var)
    if raw_env is not None and raw_env.strip() != "":
        try:
            parsed = json.loads(raw_env)
        except ValueError as exc:
            raise ValueError(f"Invalid JSON in {env_var}: {exc}") from exc
        merged.update(_validate_pricing_mapping(parsed))

    if override is not None:
        merged.update(_validate_pricing_mapping(override))

    return merged


def _as_int(value) -> int:
    """Validate and convert a token count to a non-negative int.

    None/missing maps to 0. Rejects bools, negative numbers, non-finite floats
    (NaN/Inf), fractional floats, and non-numeric strings with ValueError.
    """
    if value is None:
        return 0
    if isinstance(value, bool):
        raise ValueError("token count must not be a boolean")
    if isinstance(value, int):
        if value < 0:
            raise ValueError(f"token count must be non-negative, got {value}")
        return value
    if isinstance(value, float):
        if not math.isfinite(value) or value < 0 or not value.is_integer():
            raise ValueError(
                f"token count must be a finite non-negative integer, got {value!r}"
            )
        return int(value)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise ValueError("token count must be a non-negative integer string")
        try:
            n = int(stripped)
        except ValueError as exc:
            raise ValueError(
                f"token count must be a non-negative integer, got {value!r}"
            ) from exc
        if n < 0:
            raise ValueError(f"token count must be non-negative, got {n}")
        return n
    raise ValueError(
        f"token count must be a non-negative integer, got {type(value).__name__}"
    )


def cost(event: Mapping, pricing: Mapping = PRICING) -> float:
    """USD cost of a single {model, input_tokens, output_tokens} event.

    Unknown model, invalid pricing, or invalid token fields raise ValueError;
    never report an unknown cost as zero. Missing/None token fields default to 0.
    """
    if not isinstance(event, Mapping):
        raise ValueError("event must be a mapping")
    model = event.get("model")
    if not isinstance(model, str) or model not in pricing:
        raise ValueError("Pricing unavailable for model: {}".format(model))
    rates = pricing[model]
    if not isinstance(rates, Mapping) or "input" not in rates or "output" not in rates:
        raise ValueError("Incomplete pricing for model: {}".format(model))
    in_rate = _validate_rate(rates["input"], f"pricing[{model!r}].input")
    out_rate = _validate_rate(rates["output"], f"pricing[{model!r}].output")

    in_tokens = _as_int(event.get("input_tokens"))
    out_tokens = _as_int(event.get("output_tokens"))

    total = (in_tokens / 1000.0) * in_rate + (out_tokens / 1000.0) * out_rate
    return round(total, _ROUND)


def attribute(
    events: Sequence[Mapping],
    by: str = "session",
    pricing: Mapping = PRICING,
) -> List[Dict]:
    """Group events by `by` ("session"|"model"|"tag") and sum cost + tokens.

    Returns a list of group dicts sorted by cost descending, ties broken by
    key ascending. Empty input -> []. Events missing the key -> "unknown".
    """
    if not events:
        return []

    buckets: Dict[str, Dict] = {}
    for event in events:
        if not isinstance(event, Mapping):
            raise ValueError("each event must be a mapping")
        event_cost = cost(event, pricing)
        in_tokens = _as_int(event.get("input_tokens"))
        out_tokens = _as_int(event.get("output_tokens"))

        key = event.get(by)
        key = str(key) if key not in (None, "") else _UNKNOWN
        bucket = buckets.get(key)
        if bucket is None:
            bucket = {
                "key": key,
                "cost": 0.0,
                "input_tokens": 0,
                "output_tokens": 0,
                "events": 0,
            }
            buckets[key] = bucket
        bucket["cost"] = round(bucket["cost"] + event_cost, _ROUND)
        bucket["input_tokens"] += in_tokens
        bucket["output_tokens"] += out_tokens
        bucket["events"] += 1

    return sorted(buckets.values(), key=lambda b: (-b["cost"], b["key"]))


def _as_finite_cost(value) -> float:
    if value is None:
        return 0.0
    if isinstance(value, bool):
        raise ValueError("series cost must not be a boolean")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"series cost must be a finite number, got {value!r}") from exc
    if not math.isfinite(num):
        raise ValueError(f"series cost must be finite, got {value!r}")
    return num


def detect_spikes(series: Sequence[Mapping], z: float = 2.0) -> List[Dict]:
    """Flag points whose cost exceeds mean + z*stddev (population stddev).

    `series`: list of {"key", "cost"}. Fewer than 2 points, or stddev == 0,
    yields no spikes. Empty input -> []. Returns only flagged points as
    {"key", "cost", "z_score", "spike": True}.

    Validates that `z` is a finite non-negative non-bool number and every
    point's `cost` is a finite non-bool number.
    """
    if isinstance(z, bool) or not isinstance(z, (int, float)):
        raise ValueError("z must be a finite non-negative number")
    z_val = float(z)
    if not math.isfinite(z_val) or z_val < 0:
        raise ValueError("z must be a finite non-negative number")

    if not series:
        return []

    costs: List[float] = []
    for point in series:
        if not isinstance(point, Mapping):
            raise ValueError("each series point must be a mapping")
        costs.append(_as_finite_cost(point.get("cost", 0.0)))

    if len(costs) < 2:
        return []

    mean = sum(costs) / len(costs)
    variance = sum((c - mean) ** 2 for c in costs) / len(costs)
    stddev = math.sqrt(variance)
    if stddev == 0:
        return []

    threshold = mean + z_val * stddev
    spikes: List[Dict] = []
    for point, c in zip(series, costs):
        if c > threshold:
            spikes.append(
                {
                    "key": point.get("key"),
                    "cost": c,
                    "z_score": round((c - mean) / stddev, _ROUND),
                    "spike": True,
                }
            )
    return spikes
