import asyncio
import json
import os
from pathlib import Path
import sys

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.cli import write_json, read_json
from app.models.schemas import BaseCVStore
from app.services.decisions import Question, resolve, decide
from app.services.positioning import select_evidence, apply_project_copy, focus_for
from app.services.base_cv_store import cv_for_generation
from app.services.claim_guard import review_claims
from app.sync import synchronize, exchange, encode, decode, inventory
from tests.test_cli import CANDIDATE

CAMPAIGN = {"profile": "developer", "permissions": {"mode": "apply", "submit_authorized": True,
            "authorized_destinations": ["ATS"], "authorized_data_categories": ["CV"]},
            "application_answers": {"salary_policy": {"mode": "hire_first", "target_percentile": 0.75}}}
FORM = {"source_url": "https://example.org/role/1", "question": "Salary?",
        "kind": "expectation", "currency": "COP", "period": "month", "low": 6000000, "high": 10000000}


@pytest.mark.parametrize("job,focus", [
    ("Data Engineer | SQL, TypeScript, Python", "data"),
    ("Ingeniería de datos con SQL", "data"),
    ("AI Engineer, React and PostgreSQL", "ai"),
    ("Líder técnico con React", "lead"),
    ("Frontend Angular", "frontend"),
    ("Ingeniero backend", "backend"),
    ("Full stack developer", "product"),
])
def test_positioning(job, focus):
    assert focus_for(job) == focus


def test_angles_are_candidate_scoped_and_do_not_grant_technology_years():
    store = BaseCVStore.model_validate(CANDIDATE)
    from app.models.schemas import ProjectEntry
    store.cv.projects = [ProjectEntry(name="Client"), ProjectEntry(name="Excluded")]
    store.excluded_projects = ["Excluded"]
    store.project_angles = {"Client": {"data": "Reconciled source records.",
                                       "data.en": "Reconciled client records."},
                            "Excluded": {"data": "Secret"}}
    source = cv_for_generation(store)
    plan = select_evidence(store, source, "Data engineer with Airflow and Angular")
    assert plan["projects"] == ["Client"] and "Airflow" not in plan["skills"]
    assert source.projects[0].description == "Reconciled source records."
    assert not store.cv.projects[0].description
    adapted = source.model_copy(deep=True)
    apply_project_copy(store, source, adapted, plan["focus"])
    assert adapted.projects[0].description == "Reconciled client records."
    adapted.summary = "4 years of Angular and Airflow."
    assert review_claims(source, adapted).status == "blocked"


def test_reusable_salary_and_floors(tmp_path):
    write_json(tmp_path / "campaign.json", CAMPAIGN)
    q = Question(**FORM)
    first = decide(tmp_path, "developer", q)
    assert first["decision"]["value"] == "9000000"
    assert decide(tmp_path, "developer", q) == first
    assert resolve(CAMPAIGN, Question(**FORM, accepts_text=True))["text"] == "Negociable"
    assert resolve(CAMPAIGN, Question(**{**FORM, "kind": "salary_history"}))["action"] == "decline_or_skip"
    cfg = {**CAMPAIGN, "criteria": {"minimum_salary": 11000000, "salary_currency": "COP", "salary_period": "month"}}
    assert resolve(cfg, q)["reason"] == "below_floor"
    assert resolve(cfg, Question(**{**FORM, "period": "year"}))["reason"] == "incomparable_floor"
    assert resolve(CAMPAIGN, Question(**{**FORM, "high": None}))["action"] == "research_or_skip"


def test_terms_depend_on_run_and_scope():
    q = Question(**{**FORM, "kind": "application_terms"}, destination_verified=True, in_scope=True)
    assert resolve(CAMPAIGN, q)["action"] == "skip"
    assert resolve(CAMPAIGN, q, True)["action"] == "accept"
    for change in ({"in_scope": False}, {"required": False}, {"destination_verified": False}):
        assert resolve(CAMPAIGN, q.model_copy(update=change), True)["action"] == "skip"
    assert resolve({**CAMPAIGN, "permissions": {}}, q, True)["action"] == "skip"


def test_sync_incremental_two_way_conflicts_and_no_secrets(tmp_path):
    left, right = tmp_path / "left", tmp_path / "right"
    for path in (left, right):
        write_json(path / ".sync.json", {"pair": "test"})
    write_json(left / "data/base_cv.json", CANDIDATE)
    write_json(left / "data/history.json", [{"id": "123", "pdf_filename": "CV.pdf", "date": "2026-01-01"}])
    (left / "saved").mkdir()
    (left / "saved/CV.pdf").write_bytes(b"%PDF-fake")
    write_json(left / "campaign.json", CAMPAIGN)
    write_json(left / "applications.json", [{"key": "a", "updated_at": "2026-01-02"}])
    (left / ".env").write_text("secret")

    def transport(config, request):
        return decode(encode(exchange(right, decode(encode(request)))))

    assert synchronize(left, transport)["pushed"] == 4
    assert inventory(left) == inventory(right)
    assert not (right / ".env").exists() and not (right / "campaign.json").exists()
    assert synchronize(left, transport)["pushed"] == 0
    write_json(right / "scout/first.json", {"jobs": []})
    assert synchronize(left, transport)["pulled"] == 1
    for path, value in ((left, "A"), (right, "B")):
        write_json(path / "scout/first.json", {"jobs": [value]})
    with pytest.raises(ValueError, match="Concurrent"):
        synchronize(left, transport)
    assert read_json(left / "scout/first.json")["jobs"] == ["A"]
    assert read_json(right / "scout/first.json")["jobs"] == ["B"]
    with pytest.raises(ValueError):
        exchange(right, {"pair": "wrong"})
    with pytest.raises(ValueError):
        exchange(right, {"pair": "test", "base": {}, "changes": {"reviews/../evil.json": {}}})


def test_owner_and_activity(tmp_path, monkeypatch):
    from app import main
    monkeypatch.setattr(main.settings, "cv_workspace", tmp_path)
    monkeypatch.setattr(main.settings, "cv_require_owner", True)
    monkeypatch.setattr(main, "load_history", lambda: [])
    write_json(tmp_path / "applications.json", [{"profile_id": "developer", "updated_at": "2026-01-02",
               "job": {"company": "Example", "title": "Engineer"}, "state": "uncertain",
               "events": [{"note": "private-answer"}]}])
    client = TestClient(main.app)
    assert client.get("/api/activity").status_code == 403
    result = client.get("/api/activity", headers={"X-MH-Analytics-Owner": "1"})
    assert result.json()["counts"] == {"uncertain": 1}
    assert "private-answer" not in result.text
    assert "no-store" in result.headers["cache-control"]


def test_mcp_real_stdio(tmp_path):
    write_json(tmp_path / "data/base_cv.json", CANDIDATE)
    write_json(tmp_path / "campaign.json", CAMPAIGN)
    async def test():
        params = StdioServerParameters(command=sys.executable, args=["-m", "app.mcp_server"],
                                       env={**os.environ, "CV_WORKSPACE": str(tmp_path)})
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                assert len((await session.list_tools()).tools) >= 9
                result = await session.call_tool("plan", {"job": "Data Engineer"})
                assert not result.isError and result.structuredContent["focus"] == "data"
                result = await session.call_tool("decide", {"question": FORM})
                assert not result.isError and result.structuredContent["decision"]["value"] == "9000000"
                result = await session.call_tool("overview", {})
                assert not result.isError and result.structuredContent["cvs"] == 0
    asyncio.run(test())


def test_agent_preview_and_stop_conditions(tmp_path, monkeypatch):
    from app.runner import run
    campaign = {**CAMPAIGN, "workspace": str(tmp_path), "criteria": {"max_applications_per_session": 3}}
    write_json(tmp_path / "campaign.json", campaign)
    for agent in ("claude", "codex"):
        assert run(tmp_path, agent, "scout", dry_run=True)["dry_run"]
        with pytest.raises(ValueError, match="not authorized"):
            run(tmp_path, agent, "apply", dry_run=True)
    monkeypatch.setattr("app.runner.shutil.which", lambda name: name)
    monkeypatch.setattr("app.runner.subprocess.run", lambda *args, **kwargs: None)
    with pytest.raises(RuntimeError):
        run(tmp_path, "codex", "scout")
    def scout(*args, **kwargs):
        write_json(tmp_path / "scout/new.json", {"jobs": []})
    monkeypatch.setattr("app.runner.subprocess.run", scout)
    assert run(tmp_path, "claude", "scout")["queues"] == ["new.json"]
