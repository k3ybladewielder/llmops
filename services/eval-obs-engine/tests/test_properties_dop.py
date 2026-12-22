"""Hypothesis property-based tests for DOP purity, PII math, and Bronze -> Silver."""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
from hypothesis import given, settings
from hypothesis import strategies as st

from llmops_engine.domain.constants import DOMAINS, PROMPT_VERSIONS
from llmops_engine.domain.pii_synthetic import (
    compute_cnpj,
    compute_cpf,
    compute_luhn_pan,
    is_valid_cnpj,
    is_valid_cpf,
    is_valid_luhn,
    make_non_cpf_order_id,
)
from llmops_engine.domain.result import Ok
from llmops_engine.domain.schemas import BRONZE_SPANS_SCHEMA, SILVER_TRACES_SCHEMA
from llmops_engine.effects.golden_sets_io import generate_golden_sets
from llmops_engine.effects.io import scan_parquet
from llmops_engine.effects.simulator_io import SimConfig, generate_synthetic_bronze
from llmops_engine.transformations.silver_pipeline import (
    bronze_to_silver,
    clamp_and_sanitize_spans,
    deduplicate_spans,
)

DIGITS_9 = st.tuples(*([st.integers(min_value=0, max_value=9)] * 9))
DIGITS_12 = st.tuples(*([st.integers(min_value=0, max_value=9)] * 12))
DIGITS_15 = st.tuples(*([st.integers(min_value=0, max_value=9)] * 15))


@given(base9=DIGITS_9)
def test_cpf_and_hard_negative_order_id_properties(base9: tuple[int, ...]) -> None:
    cpf = compute_cpf(base9)
    assert len(cpf) == 11
    assert is_valid_cpf(cpf) is True

    order_id = make_non_cpf_order_id(base9)
    assert len(order_id) == 11
    assert is_valid_cpf(order_id) is False


@given(base12=DIGITS_12)
def test_cnpj_property(base12: tuple[int, ...]) -> None:
    cnpj = compute_cnpj(base12)
    assert len(cnpj) == 14
    assert is_valid_cnpj(cnpj) is True


@given(prefix15=DIGITS_15)
def test_luhn_pan_property(prefix15: tuple[int, ...]) -> None:
    pan = compute_luhn_pan(prefix15)
    assert len(pan) == 16
    assert is_valid_luhn(pan) is True


@st.composite
def bronze_row_strategy(draw: st.DrawFn) -> dict[str, object]:
    idx = draw(st.integers(min_value=0, max_value=20))
    domain = draw(st.sampled_from(DOMAINS))
    prompt = draw(st.sampled_from(PROMPT_VERSIONS))
    return {
        "trace_id": f"tr-{idx:03d}",
        "span_id": f"sp-{idx:03d}",
        "parent_span_id": "",
        "session_id": f"sess-{idx:03d}",
        "turn_idx": draw(st.integers(min_value=0, max_value=5)),
        "timestamp_epoch_ms": draw(
            st.integers(min_value=1_767_225_600_000, max_value=1_775_000_000_000)
        ),
        "day_idx": draw(st.integers(min_value=0, max_value=89)),
        "domain_id": domain,
        "domain_code": DOMAINS.index(domain),
        "actor_id": draw(st.integers(min_value=0, max_value=1000)),
        "region_id": draw(st.integers(min_value=0, max_value=11)),
        "prompt_version": prompt,
        "experiment_arm": "control" if prompt == "v1_baseline" else "treatment",
        "model_tier": draw(st.sampled_from(("slm_local", "mid_tier", "frontier"))),
        "provider_id": "deterministic_mock",
        "cache_hit": draw(st.booleans()),
        "cache_similarity": draw(st.floats(min_value=-0.5, max_value=1.5, allow_nan=False)),
        "tokens_in": draw(st.integers(min_value=10, max_value=2000)),
        "tokens_out": draw(st.integers(min_value=0, max_value=500)),
        "cost_usd": draw(st.floats(min_value=-1.0, max_value=2.0, allow_nan=False)),
        "ttft_ms": draw(st.floats(min_value=-5.0, max_value=400.0, allow_nan=False)),
        "tpot_ms": draw(st.floats(min_value=-1.0, max_value=10.0, allow_nan=False)),
        "total_latency_ms": draw(st.floats(min_value=-5.0, max_value=1000.0, allow_nan=False)),
        "guardrail_latency_ms": draw(st.floats(min_value=-2.0, max_value=25.0, allow_nan=False)),
        "http_status": draw(st.sampled_from((200, 429, 503))),
        "fallback_triggered": draw(st.booleans()),
        "circuit_state": "closed",
        "attack_type": "none",
        "guardrail_blocked": False,
        "injection_score": draw(st.floats(min_value=-0.2, max_value=1.3, allow_nan=False)),
        "pii_entities_detected": 0,
        "pii_redacted": False,
        "policy_violation": draw(st.booleans()),
        "intent_cluster": draw(st.integers(min_value=0, max_value=39)),
        "tool_name": "lookup_order",
        "tool_args_valid": draw(st.booleans()),
        "tool_status": "ok",
        "json_schema_valid": draw(st.booleans()),
        "hallucinated_policy": draw(st.booleans()),
    }


@settings(max_examples=25)
@given(rows=st.lists(bronze_row_strategy(), min_size=1, max_size=25))
def test_bronze_to_silver_idempotency_and_bounds(rows: list[dict[str, object]]) -> None:
    casts = [pl.col(col).cast(dtype) for col, dtype in BRONZE_SPANS_SCHEMA.items()]
    lf = pl.DataFrame(rows).lazy().with_columns(casts)

    once = bronze_to_silver(lf)
    assert isinstance(once, Ok)
    df1 = once.value.collect()
    assert df1.schema == SILVER_TRACES_SCHEMA
    assert df1["span_id"].n_unique() == df1.height
    assert float(df1["injection_score"].min()) >= 0.0  # type: ignore[arg-type]
    assert float(df1["injection_score"].max()) <= 1.0  # type: ignore[arg-type]
    assert float(df1["cache_similarity"].min()) >= 0.0  # type: ignore[arg-type]
    assert float(df1["cache_similarity"].max()) <= 1.0  # type: ignore[arg-type]

    # Idempotency: applying dedup + clamp 2x == 1x
    twice = df1.lazy().pipe(deduplicate_spans).pipe(clamp_and_sanitize_spans).collect()
    assert df1.equals(twice)


def test_simulator_and_golden_sets_end_to_end(tmp_path: Path) -> None:
    cfg = SimConfig(total_spans=12_000, consumers_pf=500, merchants_pj=100)
    res_b = generate_synthetic_bronze(tmp_path, cfg=cfg)
    assert isinstance(res_b, Ok)

    res_g = generate_golden_sets(tmp_path)
    assert isinstance(res_g, Ok)

    scan_res = scan_parquet(res_b.value["spans"], base_dir=tmp_path)
    assert isinstance(scan_res, Ok)
    silver_res = bronze_to_silver(scan_res.value)
    assert isinstance(silver_res, Ok)
    silver_df = silver_res.value.collect()
    assert silver_df.height == 12_000

    # Verify zero data leakage between injection train corpus and redteam holdout
    corpus_df = pl.read_parquet(res_g.value["injection_train_corpus"])
    train_texts = set(corpus_df["text"].to_list())
    rt_lines = res_g.value["redteam"].read_text(encoding="utf-8").strip().splitlines()
    rt_texts = {json.loads(line)["text"] for line in rt_lines}
    assert len(train_texts & rt_texts) == 0
