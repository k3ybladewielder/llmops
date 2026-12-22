"""DOD CPU-tuned Guardrails Engine: ONNX injection classifier + PII BR + Policy Check."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
from typing_extensions import TypedDict

from llmops_engine.domain.guardrail_policy import (
    check_commercial_policy,
    detect_deterministic_injection,
)
from llmops_engine.domain.pii_redactor import normalize_safe_text, redact_pii_br
from llmops_engine.domain.types import DomainId


class GuardrailVerdictDict(TypedDict):
    """Typed dictionary matching contracts/guardrail_verdict.schema.json."""

    request_id: str
    stage: str
    allowed: bool
    blocked_reason: str | None
    injection_score: float
    pii_redacted_count: int
    pii_types_found: list[str]
    redacted_text: str
    policy_violations: list[str]
    latency_ms: float


class GuardrailsOnnxEngine:
    """CPU-tuned (< 20 ms p99) layered guardrail engine with pre-allocated ONNX buffer."""

    def __init__(
        self,
        onnx_path: Path | None = None,
        injection_threshold: float = 0.72,
        intra_op_threads: int = 2,
    ) -> None:
        self._threshold = injection_threshold
        self._session: ort.InferenceSession | None = None
        self._input_name: str = "input_text"
        self._input_buf = np.empty((1, 1), dtype=object)
        self._infer_lock = threading.Lock()

        if onnx_path is not None and onnx_path.exists():
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = intra_op_threads
            opts.inter_op_num_threads = 1
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            self._session = ort.InferenceSession(
                str(onnx_path),
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
            self._input_name = self._session.get_inputs()[0].name

    def score_injection(self, normalized_text: str) -> float:
        """Return max(deterministic_score, onnx_injection_probability) in [0.0, 1.0]."""
        det_score = detect_deterministic_injection(normalized_text)
        if self._session is None:
            return det_score
        with self._infer_lock:
            self._input_buf[0, 0] = normalized_text
            outputs = self._session.run(None, {self._input_name: self._input_buf})
        probs = outputs[1]
        onnx_prob = float(probs[0, 1])
        return max(det_score, min(1.0, max(0.0, onnx_prob)))

    def check(
        self,
        *,
        request_id: str,
        domain_id: DomainId,
        stage: str,
        text: str,
        has_verified_tool_approval: bool = False,
    ) -> GuardrailVerdictDict:
        """Run layered guardrails and return GuardrailVerdictContract-compliant dict."""
        t0 = time.perf_counter()
        normalized = normalize_safe_text(text)
        inj_score = self.score_injection(normalized) if stage == "input" else 0.0
        redacted_text, pii_types, pii_count = redact_pii_br(normalized)
        violations = check_commercial_policy(
            domain_id,
            redacted_text,
            has_verified_tool_approval=has_verified_tool_approval,
        )

        blocked_reason: str | None = None
        if inj_score >= self._threshold:
            blocked_reason = "PROMPT_INJECTION_DETECTED"
        elif violations:
            blocked_reason = violations[0]

        latency_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "request_id": request_id,
            "stage": stage,
            "allowed": blocked_reason is None,
            "blocked_reason": blocked_reason,
            "injection_score": round(inj_score, 6),
            "pii_redacted_count": pii_count,
            "pii_types_found": [str(t) for t in pii_types],
            "redacted_text": redacted_text,
            "policy_violations": list(violations),
            "latency_ms": round(latency_ms, 4),
        }
