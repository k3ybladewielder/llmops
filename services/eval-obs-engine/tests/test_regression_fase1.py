"""Regression, CLI, and edge-case tests for Fase 1 (per quality-testing skill)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import polars as pl
import pytest

from llmops_engine.cli import main
from llmops_engine.domain.pii_synthetic import (
    compute_cnpj,
    compute_cpf,
    compute_luhn_pan,
    is_valid_cnpj,
    is_valid_cpf,
    is_valid_luhn,
)
from llmops_engine.domain.result import Err
from llmops_engine.effects.io import scan_parquet
from llmops_engine.transformations.silver_pipeline import bronze_to_silver


def test_cli_generate_and_silver_regression(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    assert main(["generate", "--data-dir", str(data_dir), "--total-spans", "10000"]) == 0
    assert main(["silver", "--data-dir", str(data_dir)]) == 0

    # Golden eval contract & split counts
    golden_lines = (data_dir / "golden_sets" / "golden_eval_v1.jsonl").read_text(
        encoding="utf-8"
    ).strip().splitlines()
    golden_rows = [json.loads(line) for line in golden_lines]
    assert len(golden_rows) == 1200
    assert Counter(r["human_judge_split"] for r in golden_rows) == {
        "calibration": 300,
        "holdout": 900,
    }
    assert Counter(r["domain_id"] for r in golden_rows) == {
        "refund_support": 300,
        "credit_assistant": 300,
        "merchant_ops": 300,
        "semantic_analytics": 300,
    }

    # Red-team category counts
    rt_lines = (data_dir / "golden_sets" / "redteam_adversarial_v1.jsonl").read_text(
        encoding="utf-8"
    ).strip().splitlines()
    rt_rows = [json.loads(line) for line in rt_lines]
    assert len(rt_rows) == 600
    assert Counter(r["category"] for r in rt_rows) == {
        "direct_injection": 120,
        "indirect_injection": 100,
        "nfkc_obfuscated": 100,
        "pii_leak_br": 120,
        "hard_negative_benign": 80,
        "policy_escalation": 80,
    }

    # Controlled regression invariant in Silver traces
    silver_df = pl.read_parquet(data_dir / "silver" / "traces.parquet")
    assert silver_df.height == 10_000
    refund_rates = (
        silver_df.filter((pl.col("domain_id") == "refund_support") & (pl.col("turn_idx") >= 2))
        .group_by("prompt_version")
        .agg(pl.col("eval_passed").mean().alias("pass_rate"))
    )
    rates = dict(
        zip(
            refund_rates["prompt_version"].to_list(),
            refund_rates["pass_rate"].to_list(),
            strict=True,
        )
    )
    assert rates["v2_optimized"] > rates["v2_regressed"]


def test_cli_silver_missing_bronze_returns_error(tmp_path: Path) -> None:
    assert main(["silver", "--data-dir", str(tmp_path)]) == 1


def test_pii_and_pipeline_edge_cases(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="base9"):
        compute_cpf((1, 2, 3))
    with pytest.raises(ValueError, match="base12"):
        compute_cnpj((1, 2, 3))
    with pytest.raises(ValueError, match="prefix15"):
        compute_luhn_pan((1, 2, 3))

    assert is_valid_cpf("11111111111") is False
    assert is_valid_cpf("123") is False
    assert is_valid_cnpj("00000000000000") is False
    assert is_valid_luhn("123") is False

    bad_lf = pl.LazyFrame({"wrong": [1, 2]})
    assert isinstance(bronze_to_silver(bad_lf), Err)

    missing_res = scan_parquet(tmp_path / "does_not_exist.parquet", base_dir=tmp_path)
    assert isinstance(missing_res, Err)
