"""Typed stdio tools. Each action uses a fresh CLI process for the configured workspace."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from app.cli import read_json, write_json
from app.services.decisions import Question

mcp = FastMCP("cv-workspace")


def workspace():
    value = os.environ.get("CV_WORKSPACE")
    if not value:
        pointer = Path.home() / ".codex/job-application-assistant/default-campaign.json"
        value = read_json(read_json(pointer)["campaign_file"])["workspace"]
    root = Path(value).expanduser().resolve(strict=True)
    if not (root / "campaign.json").is_file():
        raise ValueError("Configure CV_WORKSPACE with a private campaign")
    return root


def run(command, *args, inputs=None):
    root = workspace()
    campaign = read_json(root / "campaign.json")
    argv = [sys.executable, "-m", "app.cli", "--workspace", str(root),
            "--profile", campaign["profile"], command, *args]
    with tempfile.TemporaryDirectory(dir=root) as folder:
        for flag, value in (inputs or {}).items():
            path = Path(folder) / (flag + ".json")
            if isinstance(value, str):
                path.write_text(value, encoding="utf-8")
            else:
                write_json(path, value)
            argv.extend(["--" + flag, str(path)])
        result = subprocess.run(argv, cwd=Path(__file__).resolve().parents[1],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", timeout=600)
        if result.returncode:
            raise ValueError("CLI failed. Inspect the private workspace and CLI diagnostics.")
        return json.loads(result.stdout)


@mcp.tool()
def overview() -> dict[str, Any]:
    """Show counts, latest CVs and outstanding states without full snapshots."""
    return run("activity")


@mcp.tool()
def plan(job: str) -> dict[str, Any]:
    """Preview relevant verified work for a job, without model charges."""
    return run("plan", inputs={"job": job})


@mcp.tool()
def generate(job: str, template: Literal["technical", "signature", "modern", "classic"] = "signature") -> dict[str, Any]:
    """Generate one draft using the campaign's authorized OpenAI model. May incur API cost."""
    campaign = read_json(workspace() / "campaign.json")
    provider = campaign["provider"]
    if provider != "openai" or provider != campaign["permissions"].get("authorized_ai_provider"):
        raise ValueError("AI provider is not authorized for this campaign")
    return run("generate", "--provider", provider, "--template", template, inputs={"job": job})


@mcp.tool()
def inspect(record_id: str) -> dict[str, Any]:
    """Inspect a CV, its source, PDF checks and individual claim review template."""
    return run("inspect", "--record", record_id)


@mcp.tool()
def revise(record_id: str, cv: dict) -> dict[str, Any]:
    """Create a new version from edited CVData without another AI call."""
    return run("revise", "--record", record_id, inputs={"cv": cv})


@mcp.tool()
def confirm(record_id: str, review: dict) -> dict[str, Any]:
    """Record a completed evidence-based review bound to this exact version."""
    return run("confirm", "--record", record_id, inputs={"review": review})


@mcp.tool()
def export(record_id: str) -> dict[str, Any]:
    """Export the validated PDF into a unique private directory and return path and SHA-256."""
    report = run("inspect", "--record", record_id)
    target = workspace() / "exports" / uuid.uuid4().hex / Path(report["pdf_path"]).name
    return run("export", "--record", record_id, "--out", str(target))


@mcp.tool()
def decide(question: Question, apply: bool = False) -> dict[str, Any]:
    """Record a scoped salary or routine consent decision. Never operates the portal."""
    return run("decide", *(["--apply"] if apply else []), inputs={"question": question.model_dump(mode="json")})


@mcp.tool()
def track(job: dict, state: str, record_id: str = "", note: str = "", evidence: dict | None = None) -> dict[str, Any]:
    """Log an observed state. Never submits. A submitted state requires a portal receipt."""
    inputs = {"job": job}
    if evidence is not None:
        inputs["evidence"] = evidence
    return run("track", "--state", state, "--record", record_id, "--note", note, inputs=inputs)


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
