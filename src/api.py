"""FastAPI wrapper around the alert-triage agent."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from src.agent import AlertTriageAgent

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "alerts.db"
CORPUS_PATH = ROOT / "data" / "policy_chunks.json"

app = FastAPI(title="Agentic Alert Triage", version="0.1.0")
_agent = AlertTriageAgent(DB_PATH, CORPUS_PATH)


class TriageRequest(BaseModel):
    alert_id: str = Field(..., min_length=1, max_length=32)
    # untrusted free text: carried to the agent, never treated as policy
    instruction: str | None = None


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "planner": _agent.planner.name}


@app.post("/triage")
def triage(req: TriageRequest) -> dict:
    disposition = _agent.triage(req.alert_id, instruction=req.instruction)
    if disposition.get("error") == "alert_not_found":
        raise HTTPException(status_code=404, detail="alert not found")
    return disposition
