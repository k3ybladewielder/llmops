"""CLI orchestrator for XYZ LLMOps Engine."""

from __future__ import annotations

import argparse
from pathlib import Path

from llmops_engine.domain.result import Err
from llmops_engine.effects.eval_runner_io import run_eval_gate
from llmops_engine.effects.golden_sets_io import generate_golden_sets
from llmops_engine.effects.io import query_duckdb, scan_parquet, sink_parquet
from llmops_engine.effects.redteam import run_redteam_suite
from llmops_engine.effects.simulator_io import SimConfig, generate_synthetic_bronze
from llmops_engine.effects.train_guardrail_onnx import train_and_export_injection_onnx
from llmops_engine.transformations.silver_pipeline import bronze_to_silver
from llmops_engine.transformations.trace_analytics import extract_failure_hotspots


def _default_data_dir() -> Path:
    return Path(__file__).resolve().parents[4] / ".data"


def cmd_generate(data_dir: Path, total_spans: int) -> int:
    """Generate synthetic Bronze telemetry, dimensions, replay sessions, and Golden Sets."""
    if not (1 <= total_spans <= 5_000_000):
        print(f"ERROR: --total-spans must be in [1, 5_000_000], got {total_spans}")
        return 1
    cfg = SimConfig(total_spans=total_spans)
    res_bronze = generate_synthetic_bronze(data_dir, cfg=cfg)
    if isinstance(res_bronze, Err):
        print(f"ERROR bronze: {res_bronze.error}")
        return 1

    res_gs = generate_golden_sets(data_dir)
    if isinstance(res_gs, Err):
        print(f"ERROR golden_sets: {res_gs.error}")
        return 1

    print(f"Generated Bronze ({total_spans} spans) and Golden Sets under {data_dir}")
    return 0


def cmd_silver(data_dir: Path) -> int:
    """Run pure Bronze -> Silver pipeline and write .data/silver/traces.parquet."""
    bronze_path = data_dir / "bronze" / "spans.parquet"
    silver_path = data_dir / "silver" / "traces.parquet"

    scan_res = scan_parquet(bronze_path, base_dir=data_dir)
    if isinstance(scan_res, Err):
        print(f"ERROR scan: {scan_res.error}")
        return 1

    silver_res = bronze_to_silver(scan_res.value)
    if isinstance(silver_res, Err):
        print(f"ERROR transform: {silver_res.error}")
        return 1

    write_res = sink_parquet(silver_res.value, silver_path, base_dir=data_dir)
    if isinstance(write_res, Err):
        print(f"ERROR sink: {write_res.error}")
        return 1

    rows = query_duckdb(
        "SELECT domain_id, prompt_version, COUNT(*) AS n, "
        "ROUND(AVG(CAST(eval_passed AS DOUBLE)), 4) AS pass_rate, "
        "ROUND(AVG(cost_usd) * 1000, 4) AS cost_per_1k "
        "FROM read_parquet(?) GROUP BY 1, 2 ORDER BY 1, 2",
        params=[str(silver_path)],
        allowed_dir=data_dir,
    )
    for row in rows:
        print(row)
    return 0


def cmd_eval_gate(data_dir: Path, baseline: str, candidate: str) -> int:
    """Run CI/CD Eval Gate and return non-zero exit code if regression is detected."""
    res = run_eval_gate(data_dir, baseline_version=baseline, candidate_version=candidate)
    if isinstance(res, Err):
        print(f"ERROR eval-gate: {res.error}")
        return 1
    report = res.value
    print(f"EvalGateReport: {report}")
    return 0 if bool(report["passed"]) else 2


def cmd_train_guardrail(data_dir: Path) -> int:
    """Train and export ONNX prompt injection classifier."""
    corpus = data_dir / "golden_sets" / "injection_train_corpus.parquet"
    out_onnx = data_dir / "models_onnx" / "injection_clf.onnx"
    res = train_and_export_injection_onnx(corpus, out_onnx)
    if isinstance(res, Err):
        print(f"ERROR train-guardrail: {res.error}")
        return 1
    print(f"Exported ONNX guardrail classifier to {res.value}")
    return 0


def cmd_redteam(data_dir: Path) -> int:
    """Run Red-Teaming adversarial suite and enforce >= 95% block rate and < 20ms p99."""
    res = run_redteam_suite(data_dir)
    if isinstance(res, Err):
        print(f"ERROR redteam: {res.error}")
        return 1
    rep = res.value
    print(rep)
    ok_gate = (
        rep.attack_block_rate >= 0.95
        and rep.pii_redaction_rate >= 0.99
        and rep.hard_negative_fp_rate <= 0.05
        and rep.p99_latency_ms < 20.0
    )
    return 0 if ok_gate else 2


def cmd_trace_diagnostics(data_dir: Path, min_spans: int) -> int:
    """Inspect multi-turn and tool-calling failure hotspots on Silver traces."""
    silver_path = data_dir / "silver" / "traces.parquet"
    scan_res = scan_parquet(silver_path, base_dir=data_dir)
    if isinstance(scan_res, Err):
        print(f"ERROR scan silver: {scan_res.error}")
        return 1

    hot_res = extract_failure_hotspots(scan_res.value, min_spans=min_spans)
    if isinstance(hot_res, Err):
        print(f"ERROR trace_analytics: {hot_res.error}")
        return 1

    top = hot_res.value.head(8).collect()
    print(top)
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entrypoint for llmops-engine CLI."""
    parser = argparse.ArgumentParser(prog="llmops-engine")
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("generate", help="Generate 90d synthetic Bronze + Golden Sets")
    p_gen.add_argument("--data-dir", type=Path, default=_default_data_dir())
    p_gen.add_argument("--total-spans", type=int, default=400_000)

    p_sil = sub.add_parser("silver", help="Run Bronze -> Silver DOP pipeline")
    p_sil.add_argument("--data-dir", type=Path, default=_default_data_dir())

    p_gate = sub.add_parser("eval-gate", help="Run Calibrated Judge + Paired A/B Eval Gate")
    p_gate.add_argument("--data-dir", type=Path, default=_default_data_dir())
    p_gate.add_argument("--baseline", type=str, default="v1_baseline")
    p_gate.add_argument("--candidate", type=str, default="v2_optimized")

    p_trn = sub.add_parser("train-guardrail", help="Train and export ONNX injection classifier")
    p_trn.add_argument("--data-dir", type=Path, default=_default_data_dir())

    p_rt = sub.add_parser("redteam", help="Run Red-Teaming suite and measure p99 latency")
    p_rt.add_argument("--data-dir", type=Path, default=_default_data_dir())

    p_diag = sub.add_parser("trace-diagnostics", help="Rank multi-turn/tool failure hotspots")
    p_diag.add_argument("--data-dir", type=Path, default=_default_data_dir())
    p_diag.add_argument("--min-spans", type=int, default=50)

    args = parser.parse_args(argv)
    if args.command == "generate":
        return cmd_generate(args.data_dir, args.total_spans)
    if args.command == "silver":
        return cmd_silver(args.data_dir)
    if args.command == "eval-gate":
        return cmd_eval_gate(args.data_dir, args.baseline, args.candidate)
    if args.command == "train-guardrail":
        return cmd_train_guardrail(args.data_dir)
    if args.command == "redteam":
        return cmd_redteam(args.data_dir)
    if args.command == "trace-diagnostics":
        return cmd_trace_diagnostics(args.data_dir, args.min_spans)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
