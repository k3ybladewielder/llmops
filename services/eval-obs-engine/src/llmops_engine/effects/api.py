"""Hardened FastAPI local worker exposing ONNX Guardrails and DOD SoA Semantic Cache."""

from __future__ import annotations

import hmac
import os
import time
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from llmops_engine.domain.types import DomainId
from llmops_engine.engine.guardrails_onnx import GuardrailsOnnxEngine, GuardrailVerdictDict
from llmops_engine.engine.semantic_cache_soa import SemanticCacheSoA


class GuardrailCheckRequest(BaseModel):
    """Pydantic request mirroring untrusted guardrail input boundary."""

    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1, max_length=128)
    domain_id: DomainId
    stage: Literal["input", "output"]
    text: str = Field(max_length=16_384)


class CacheLookupRequest(BaseModel):
    """Request for isolated SoA semantic cache lookup (server-side TTL clock)."""

    model_config = ConfigDict(extra="forbid")

    domain_id: DomainId
    prompt_version: str = Field(min_length=1, max_length=128)
    scope_key: str = Field(min_length=1, max_length=128)
    query_text: str = Field(min_length=1, max_length=16_384)


class CacheInsertRequest(BaseModel):
    """Request to insert a guardrail-checked response into the SoA semantic cache."""

    model_config = ConfigDict(extra="forbid")

    domain_id: DomainId
    prompt_version: str = Field(min_length=1, max_length=128)
    scope_key: str = Field(min_length=1, max_length=128)
    query_text: str = Field(min_length=1, max_length=16_384)
    response_text: str = Field(min_length=1, max_length=16_384)


def _require_internal_auth(x_internal_token: str | None) -> None:
    expected = os.environ.get("LLMOPS_INTERNAL_API_TOKEN")
    if not expected:
        if os.environ.get("LLMOPS_ALLOW_UNAUTHENTICATED_LOCAL") == "1":
            return
        raise HTTPException(
            status_code=503,
            detail="Internal service authentication is not configured",
        )
    if x_internal_token is None or not hmac.compare_digest(x_internal_token, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing internal service token")


def _resolve_onnx_path(onnx_path: Path | None) -> Path | None:
    resolved_onnx = onnx_path
    if resolved_onnx is None:
        env_onnx = os.environ.get("LLMOPS_ONNX_PATH")
        if env_onnx:
            resolved_onnx = Path(env_onnx)
    if os.environ.get("LLMOPS_REQUIRE_ONNX") == "1" and (
        resolved_onnx is None or not resolved_onnx.exists()
    ):
        raise RuntimeError("LLMOPS_REQUIRE_ONNX=1 but ONNX model path is missing")
    return resolved_onnx


def create_app(onnx_path: Path | None = None) -> FastAPI:
    """Create FastAPI app with pre-initialized ONNX Guardrails and SoA Cache."""
    resolved_onnx = _resolve_onnx_path(onnx_path)

    app = FastAPI(title="XYZ LLMOps Guardrails & Cache Worker", version="0.1.0")
    guardrails = GuardrailsOnnxEngine(onnx_path=resolved_onnx)
    cache = SemanticCacheSoA()

    @app.get("/health")
    def health() -> dict[str, object]:
        return {"status": "ok", "cache_hot_bytes": cache.hot_bytes}

    @app.post("/guardrails/check")
    def guardrails_check(
        req: GuardrailCheckRequest,
        x_internal_token: str | None = Header(default=None),
    ) -> GuardrailVerdictDict:
        _require_internal_auth(x_internal_token)
        return guardrails.check(
            request_id=req.request_id,
            domain_id=req.domain_id,
            stage=req.stage,
            text=req.text,
            has_verified_tool_approval=False,
        )

    @app.post("/cache/lookup")
    def cache_lookup(
        req: CacheLookupRequest,
        x_internal_token: str | None = Header(default=None),
    ) -> dict[str, object]:
        _require_internal_auth(x_internal_token)
        server_now_ms = int(time.time() * 1000)
        res = cache.lookup(
            domain_id=req.domain_id,
            prompt_version=req.prompt_version,
            query_text=req.query_text,
            now_ms=server_now_ms,
            scope_key=req.scope_key,
        )
        return {
            "hit": res.hit,
            "similarity": res.similarity,
            "response_text": res.response_text,
            "slot_idx": res.slot_idx,
        }

    @app.post("/cache/insert")
    def cache_insert(
        req: CacheInsertRequest,
        x_internal_token: str | None = Header(default=None),
    ) -> dict[str, int]:
        _require_internal_auth(x_internal_token)
        in_verdict = guardrails.check(
            request_id="cache-in",
            domain_id=req.domain_id,
            stage="input",
            text=req.query_text,
            has_verified_tool_approval=False,
        )
        if not in_verdict["allowed"]:
            raise HTTPException(status_code=400, detail="Query rejected by guardrails")

        out_verdict = guardrails.check(
            request_id="cache-out",
            domain_id=req.domain_id,
            stage="output",
            text=req.response_text,
            has_verified_tool_approval=False,
        )
        if not out_verdict["allowed"]:
            raise HTTPException(status_code=400, detail="Response rejected by guardrails")

        server_now_ms = int(time.time() * 1000)
        try:
            slot = cache.insert(
                domain_id=req.domain_id,
                prompt_version=req.prompt_version,
                query_text=in_verdict["redacted_text"],
                response_text=out_verdict["redacted_text"],
                now_ms=server_now_ms,
                scope_key=req.scope_key,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"slot_idx": slot}

    return app
