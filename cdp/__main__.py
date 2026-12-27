"""CLI entry point for the Mini Clinical Data Platform."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

import uvicorn

from cdp.api import QueryRequest, create_app, execute_audited_query
from cdp.auditor import QueryRefusedError, SessionAuditor
from cdp.cohort_pandas import run_cohort_pandas, sensitivity_analysis
from cdp.cohort_sql import run_cohort_sql
from cdp.config import DEFAULT_DATA_DIR, DEFAULT_KEY_FILE, DEFAULT_OUT_DIR, CohortQueryParams
from cdp.ingest import ingest_dataset


def _cmd_run(args: argparse.Namespace) -> int:
    data_dir = Path(args.data)
    out_dir = Path(args.out)
    key_file = Path(args.key_file)
    shift_dates = not args.no_shift_dates

    params = CohortQueryParams(
        drug_keyword=args.drug,
        condition_code=args.condition_code,
        lab_code=args.lab_code,
        lab_unit=args.lab_unit,
        lab_threshold=Decimal(args.lab_threshold),
        min_age_years=args.min_age,
        strict_later_day=not args.allow_same_day,
    )

    print(f"[1/4] Ingesting from {data_dir} -> {out_dir} (shift_dates={shift_dates})...")
    db_path, reject_path, stats = ingest_dataset(
        data_dir=data_dir,
        out_dir=out_dir,
        key_path=key_file,
        shift_dates=shift_dates,
    )

    print("[2/4] Running cohort query on privacy-protected store (SQLite SQL + pandas)...")
    sql_res = run_cohort_sql(db_path, params)
    pd_res = run_cohort_pandas(db_path, params)
    parity = sql_res == pd_res

    # Compare against unshifted dates in a temporary directory (deleted immediately)
    pre_shift_count: int | None = None
    if shift_dates:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_db, _, _ = ingest_dataset(
                data_dir=data_dir,
                out_dir=Path(tmp_dir),
                key_path=key_file,
                shift_dates=False,
            )
            pre_shift_count = run_cohort_sql(tmp_db, params).final_cohort_count

    print("[3/4] Running sensitivity analysis...")
    sens = sensitivity_analysis(db_path, params)

    summary = {
        "protected_store": str(db_path),
        "reject_log": str(reject_path),
        "shift_dates": shift_dates,
        "sql_result": sql_res.__dict__,
        "pandas_result": pd_res.__dict__,
        "sql_pandas_parity": parity,
        "pre_shift_count": pre_shift_count,
        "post_shift_count": sql_res.final_cohort_count,
        "date_shift_invariant": (pre_shift_count == sql_res.final_cohort_count)
        if shift_dates
        else True,
        "sensitivity": sens,
        "ingest_stats": stats.to_dict(),
    }
    summary_path = out_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("\n=== RESEARCH QUESTION RESULTS (PROTECTED STORE) ===")
    print(f"Total patients loaded:                 {sql_res.total_patients:,}")
    print(f"With condition ({params.condition_code}):          {sql_res.condition_patients:,}")
    print(f"With drug ({params.drug_keyword}):                 {sql_res.drug_patients:,}")
    print(f"Condition + Drug:                      {sql_res.condition_and_drug_patients:,}")
    print(
        f"Age >= {params.min_age_years} at first drug date:         "
        f"{sql_res.adult_at_first_drug_patients:,}"
    )
    print(
        f"Final cohort (lab {params.lab_code} > {params.lab_threshold}{params.lab_unit} later): "
        f"{sql_res.final_cohort_count:,}"
    )
    print(f"SQL vs pandas match:                   {parity}")
    if shift_dates:
        print(
            f"Date-shift check (before -> after):    {pre_shift_count:,} -> "
            f"{sql_res.final_cohort_count:,} "
            f"(invariant={pre_shift_count == sql_res.final_cohort_count})"
        )
    print("\nNormalisation / rejection rule counts:", dict(stats.rule_counts))
    print(f"Summary written to {summary_path}")
    return 0 if parity else 1


def _cmd_query(args: argparse.Namespace) -> int:
    auditor = SessionAuditor()
    req = QueryRequest(
        condition_code=args.condition_code,
        drug_keyword=args.drug,
        lab_code=args.lab_code,
        lab_unit=args.lab_unit,
        lab_gt=args.lab_gt,
        gender=args.gender,
        state=args.state,
    )
    try:
        res = execute_audited_query(Path(args.db), req, auditor)
        print(json.dumps(res))
        return 0
    except QueryRefusedError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2


def _cmd_serve(args: argparse.Namespace) -> int:
    app = create_app(Path(args.db))
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m cdp", description="Mini Clinical Data Platform"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser(
        "run", help="Ingest CSVs, protect privacy, and answer the research question"
    )
    p_run.add_argument("--data", default=str(DEFAULT_DATA_DIR), help="Folder containing the 4 CSVs")
    p_run.add_argument(
        "--out", default=str(DEFAULT_OUT_DIR), help="Output folder for protected DB & logs"
    )
    p_run.add_argument(
        "--key-file", default=str(DEFAULT_KEY_FILE), help="HMAC secret key path (outside git)"
    )
    p_run.add_argument(
        "--no-shift-dates", action="store_true", help="Disable per-patient date shifting"
    )
    p_run.add_argument("--drug", default=CohortQueryParams.drug_keyword)
    p_run.add_argument("--condition-code", default=CohortQueryParams.condition_code)
    p_run.add_argument("--lab-code", default=CohortQueryParams.lab_code)
    p_run.add_argument("--lab-unit", default=CohortQueryParams.lab_unit)
    p_run.add_argument("--lab-threshold", default=str(CohortQueryParams.lab_threshold))
    p_run.add_argument("--min-age", type=int, default=CohortQueryParams.min_age_years)
    p_run.add_argument("--allow-same-day", action="store_true")
    p_run.set_defaults(func=_cmd_run)

    p_q = sub.add_parser("query", help="Run an aggregate query against the protected SQLite store")
    p_q.add_argument("--db", default=str(DEFAULT_OUT_DIR / "clinical_protected.sqlite"))
    p_q.add_argument("--condition-code", default=None)
    p_q.add_argument("--drug", default=None)
    p_q.add_argument("--lab-code", default=None)
    p_q.add_argument("--lab-unit", default=None)
    p_q.add_argument("--lab-gt", type=float, default=None)
    p_q.add_argument("--gender", default=None)
    p_q.add_argument("--state", default=None)
    p_q.set_defaults(func=_cmd_query)

    p_s = sub.add_parser("serve", help="Start the FastAPI query server")
    p_s.add_argument("--db", default=str(DEFAULT_OUT_DIR / "clinical_protected.sqlite"))
    p_s.add_argument("--host", default="127.0.0.1")
    p_s.add_argument("--port", type=int, default=8000)
    p_s.set_defaults(func=_cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
