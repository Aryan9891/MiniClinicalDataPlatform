"""Aggregate-only Query API (Python helper + FastAPI HTTP service)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from cdp.auditor import QueryRefusedError, SessionAuditor


class QueryRequest(BaseModel):
    """Parameters for an aggregate patient count query."""

    condition_code: str | None = Field(default=None, description="SNOMED condition code")
    drug_keyword: str | None = Field(default=None, description="Generic drug name or RxNorm code")
    lab_code: str | None = Field(default=None, description="LOINC lab code")
    lab_unit: str | None = Field(default=None, description="Expected lab unit (e.g. %)")
    lab_gt: float | None = Field(default=None, description="Minimum numeric lab value (strict >)")
    gender: str | None = Field(default=None, description="Patient gender (M/F)")
    state: str | None = Field(default=None, description="Patient state")
    session_id: str = Field(default="default", description="Auditor session identifier")


def fetch_matching_patient_ids(db_path: Path, req: QueryRequest) -> set[str]:
    """Return matching pseudonymised patient IDs internally for auditing (never exposed)."""
    clauses: list[str] = []
    params: list[object] = []

    if req.gender:
        clauses.append("p.gender = ?")
        params.append(req.gender.strip())
    if req.state:
        clauses.append("p.state = ?")
        params.append(req.state.strip())
    if req.condition_code:
        clauses.append(
            "EXISTS (SELECT 1 FROM conditions c WHERE c.patient_id = p.patient_id AND c.code = ?)"
        )
        params.append(req.condition_code.strip())
    if req.drug_keyword:
        kw = req.drug_keyword.strip().lower()
        clauses.append(
            "EXISTS (SELECT 1 FROM medications m WHERE m.patient_id = p.patient_id "
            "AND (LOWER(m.generic_name) LIKE ? OR LOWER(m.description) LIKE ? "
            "OR LOWER(m.code) = ?))"
        )
        params.extend([f"%{kw}%", f"%{kw}%", kw])
    if req.lab_code or req.lab_gt is not None:
        lab_sub = ["o.patient_id = p.patient_id"]
        if req.lab_code:
            lab_sub.append("o.code = ?")
            params.append(req.lab_code.strip())
        if req.lab_unit:
            lab_sub.append("o.units = ?")
            params.append(req.lab_unit.strip())
        if req.lab_gt is not None:
            lab_sub.append("o.value_num IS NOT NULL AND o.value_num > ?")
            params.append(req.lab_gt)
        clauses.append(f"EXISTS (SELECT 1 FROM observations o WHERE {' AND '.join(lab_sub)})")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT p.patient_id FROM patients p {where_sql}"

    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(sql, params).fetchall()
        return {r[0] for r in rows}
    finally:
        conn.close()


def execute_audited_query(
    db_path: Path, req: QueryRequest, auditor: SessionAuditor
) -> dict[str, int]:
    """Run an aggregate count query through the SDC auditor."""
    matched = fetch_matching_patient_ids(db_path, req)
    count = auditor.check_and_record(matched)
    return {"count": count}


def create_app(db_path: Path) -> FastAPI:
    """Create the FastAPI application backed by the protected SQLite store."""
    app = FastAPI(title="Mini Clinical Data Platform API", version="0.1.0")
    sessions: dict[str, SessionAuditor] = {}

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/query")
    def query(req: QueryRequest) -> dict[str, int]:
        auditor = sessions.setdefault(req.session_id, SessionAuditor())
        try:
            return execute_audited_query(db_path, req, auditor)
        except QueryRefusedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    return app
