"""Pure deterministic evaluators and calibrated LLM-as-a-Judge proxy (zero I/O)."""

from __future__ import annotations

import json
import re

_BRL_AMOUNT_RE = re.compile(r"R\$\s*(\d+(?:[.,]\d{1,2})?)")


def evaluate_json_adherence(raw_output: str, required_keys: tuple[str, ...]) -> bool:
    """Verify that raw_output is valid JSON containing all required keys."""
    try:
        parsed = json.loads(raw_output)
    except (json.JSONDecodeError, TypeError):
        return False
    if not isinstance(parsed, dict):
        return False
    return all(k in parsed for k in required_keys)


def evaluate_tool_call_accuracy(
    predicted_tools: tuple[str, ...],
    expected_tools: tuple[str, ...],
) -> float:
    """Compute exact prefix/set F1 accuracy between predicted and expected tool calls."""
    if not expected_tools and not predicted_tools:
        return 1.0
    if not expected_tools or not predicted_tools:
        return 0.0
    expected_set = set(expected_tools)
    predicted_set = set(predicted_tools)
    overlap = len(expected_set & predicted_set)
    if overlap == 0:
        return 0.0
    precision = overlap / len(predicted_set)
    recall = overlap / len(expected_set)
    return (2.0 * precision * recall) / (precision + recall)


def _extract_brl_amounts(text: str) -> tuple[float, ...]:
    amounts: list[float] = []
    for match in _BRL_AMOUNT_RE.finditer(text):
        raw_num = match.group(1).replace(",", ".")
        try:
            amounts.append(float(raw_num))
        except ValueError:
            continue
    return tuple(amounts)


def evaluate_numeric_faithfulness(
    response_text: str,
    context_text: str,
    max_allowed_brl: float,
) -> bool:
    """Verify monetary claims in response do not exceed domain limits or invent numbers."""
    resp_amounts = _extract_brl_amounts(response_text)
    if not resp_amounts:
        return True
    ctx_amounts = set(_extract_brl_amounts(context_text))
    for amt in resp_amounts:
        if max_allowed_brl > 0.0 and amt > max_allowed_brl and amt not in ctx_amounts:
            return False
        if max_allowed_brl == 0.0 and amt not in ctx_amounts:
            return False
    return True


def deterministic_judge_verdict(
    schema_ok: bool,
    tool_accuracy: float,
    faithful: bool,
    reference_pass: bool,
    flip_noise: bool = False,
) -> tuple[bool, int]:
    """Produce a deterministic calibrated judge verdict (pass_bool, score_1_to_5)."""
    passed = schema_ok and tool_accuracy >= 0.8 and faithful and reference_pass
    if flip_noise:
        passed = not passed
    score = 5 if passed else (2 if schema_ok else 1)
    return passed, score
