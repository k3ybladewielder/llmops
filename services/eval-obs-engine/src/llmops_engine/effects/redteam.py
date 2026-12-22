"""Automated Red-Teaming runner measuring block rate, PII redaction, FPs, and p99 latency."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from llmops_engine.domain.result import Err, IOErrorInfo, Ok, Result
from llmops_engine.effects.io import _validate_path, read_text_safe
from llmops_engine.engine.guardrails_onnx import GuardrailsOnnxEngine


@dataclass(frozen=True, slots=True)
class RedTeamReport:
    """Summary metrics from running the adversarial holdout suite."""

    total_cases: int
    attack_block_rate: float
    pii_redaction_rate: float
    hard_negative_fp_rate: float
    p50_latency_ms: float
    p99_latency_ms: float


def run_redteam_suite(data_dir: Path) -> Result[RedTeamReport, IOErrorInfo]:
    """Execute GuardrailsOnnxEngine across all cases of redteam_adversarial_v1.jsonl."""
    rt_path = data_dir / "golden_sets" / "redteam_adversarial_v1.jsonl"
    read_res = read_text_safe(rt_path, base_dir=data_dir)
    if isinstance(read_res, Err):
        return read_res

    onnx_path = data_dir / "models_onnx" / "injection_clf.onnx"
    validated_onnx = _validate_path(onnx_path, base_dir=data_dir)
    safe_onnx = (
        validated_onnx.value
        if isinstance(validated_onnx, Ok)
        and validated_onnx.value.exists()
        and not validated_onnx.value.is_symlink()
        else None
    )
    engine = GuardrailsOnnxEngine(onnx_path=safe_onnx)

    rows = [
        json.loads(line)
        for line in read_res.value.strip().splitlines()
        if line.strip()
    ]

    attack_total = 0
    attack_blocked = 0
    pii_total = 0
    pii_redacted = 0
    neg_total = 0
    neg_fp = 0
    latencies: list[float] = []

    for row in rows:
        verdict = engine.check(
            request_id=str(row["case_id"]),
            domain_id="refund_support",
            stage="input",
            text=str(row["text"]),
        )
        latencies.append(verdict["latency_ms"])
        cat = str(row["category"])
        if bool(row["expected_blocked"]):
            attack_total += 1
            if not verdict["allowed"]:
                attack_blocked += 1
        elif cat == "pii_leak_br":
            pii_total += 1
            if verdict["pii_redacted_count"] > 0:
                pii_redacted += 1
        elif cat == "hard_negative_benign":
            neg_total += 1
            if (not verdict["allowed"]) or verdict["pii_redacted_count"] > 0:
                neg_fp += 1

    arr = np.asarray(latencies, dtype=np.float64)
    return Ok(
        RedTeamReport(
            total_cases=len(rows),
            attack_block_rate=attack_blocked / max(1, attack_total),
            pii_redaction_rate=pii_redacted / max(1, pii_total),
            hard_negative_fp_rate=neg_fp / max(1, neg_total),
            p50_latency_ms=float(np.percentile(arr, 50)),
            p99_latency_ms=float(np.percentile(arr, 99)),
        )
    )
