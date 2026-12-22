"""FastAPI local worker exposing ONNX Guardrails and DOD SoA Semantic Cache."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field

from llmops_engine.domain.types import DomainId
from llmops_engine.engine.guardrails_onnx import GuardrailsOnnxEngine, GuardrailVerdictDict
from llmops_engine.engine.semantic_cache_soa import SemanticCacheSoA


class GuardrailCheckRequest(BaseModel):
    """Pydantic request mirroring guardrail input boundary."""

    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=1)
    domain_id: DomainId
    stage: Literal["input", "output"]
    text: str = Field(max_length=16_384)
    has_verified_tool_approval: bool = False


class CacheLookupRequest(BaseModel):
    """Request for isolated SoA semantic cache lookup."""

    model_config = ConfigDict(extra="forbid")

    domain_id: DomainId
    prompt_version: str = Field(min_length=1)
    query_text: str = Field(min_length=1, max_length=16_384)
    now_ms: int = Field(ge=0)


class CacheInsertRequest(BaseModel):
    """Request to insert a verified response into the SoA semantic cache."""

    model_config = ConfigDict(extra="forbid")

    domain_id: DomainId
    prompt_version: str = Field(min_length=1)
    query_text: str = Field(min_length=1, max_length=16_384)
    response_text: str = Field(min_length=1)
    now_ms: int = Field(ge=0)


def create_app(onnx_path: Path | None = None) -> FastAPI:
    """Create FastAPI app with pre-initialized ONNX Guardrails and SoA Cache."""
    app = FastAPI(title="XYZ LLMOps Guardrails & Cache Worker", version="0.1.0")
    guardrails = GuardrailsOnnxEngine(onnx_path=onnx_path)
    cache = SemanticCacheSoA()

    @app.get("/health")
    def health() -> dict[str, object]:
        return {"status": "ok", "cache_hot_bytes": cache.hot_bytes}

    @app.post("/guardrails/check")
    def guardrails_check(req: GuardrailCheckRequest) -> GuardrailVerdictDict:
        return guardrails.check(
            request_id=req.request_id,
            domain_id=req.domain_id,
            stage=req.stage,
            text=req.text,
            has_verified_tool_approval=req.has_verified_tool_approval,
        )

    @app.post("/cache/lookup")
    def cache_lookup(req: CacheLookupRequest) -> dict[str, object]:
        res = cache.lookup(
            domain_id=req.domain_id,
            prompt_version=req.prompt_version,
            query_text=req.query_text,
            now_ms=req.now_ms,
        )
        return {
            "hit": res.hit,
            "similarity": res.similarity,
            "response_text": res.response_text,
            "slot_idx": res.slot_idx,
        }

    @app.post("/cache/insert")
    def cache_insert(req: CacheInsertRequest) -> dict[str, int]:
        slot = cache.insert(
            domain_id=req.domain_id,
            prompt_version=req.prompt_version,
            query_text=req.query_text,
            response_text=req.response_text,
            now_ms=req.now_ms,
        )
        return {"slot_idx": slot}

    return app
