"""One bounded noninteractive campaign session. Never schedules itself."""
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

from filelock import FileLock

from app.cli import now, read_json, write_json


def command(agent, root, mode):
    campaign = read_json(root / "campaign.json")
    repo = Path(__file__).resolve().parents[1]
    skill = repo / "skills/job-application-assistant/SKILL.md"
    if not skill.is_file():
        raise ValueError("Run from the portable generator or an editable checkout with the skill")
    if Path(campaign["workspace"]).expanduser().resolve() != root:
        raise ValueError("Campaign and workspace do not match")
    if campaign.get("agent") and campaign["agent"] != agent:
        raise ValueError("Campaign pins a different agent. No agent was started.")
    permissions = campaign.get("permissions", {})
    if mode == "apply" and not (
        permissions.get("mode") == "apply" and permissions.get("submit_authorized") is True
        and permissions.get("recurring_apply_authorized") is True
        and permissions.get("authorized_destinations") and permissions.get("authorized_data_categories")
    ):
        raise ValueError("Recurring applications not authorized. Use scout or prepare")
    limit = int(campaign["criteria"]["max_applications_per_session"])
    if limit <= 0:
        raise ValueError("Campaign limit must be positive")
    instructions = {
        "scout": f"Explora según references/recurring.md. Guarda una nueva cola en scout/ con hasta {min(5, limit)} ofertas. "
                 "Solo búsqueda pública y plan sin IA de pago. No inicies sesión, generes CV ni envíes.",
        "prepare": f"Prepara hasta {limit} borradores con evidencia y PDF. No operes formularios ni envíes.",
        "apply": f"Postula a un máximo de {limit} vacantes autorizadas. Registra cada envío con comprobante."
                 " Sin navegador o sesión válida, conserva la cola y termina.",
    }
    prompt = (f"Lee la skill en {skill} y la campaña en {root / 'campaign.json'}. "
              f"Usa {sys.executable} -m app.cli desde {repo}. {instructions[mode]} "
              "Utiliza exclusivamente OpenAI para generar y revisar CV. Respeta el modelo fijado en la campaña. "
              "Ejecuta solo una corrida. No modifiques configuración, autorización, código ni horarios. "
              "Si falta una capacidad, registra el impedimento. Devuelve un resumen verificable.")
    if agent == "codex":
        return ["codex", "exec", "--sandbox", "workspace-write", "--skip-git-repo-check",
                "--ephemeral", "--add-dir", str(root), prompt]
    return ["claude", "-p", prompt, "--add-dir", str(root), "--max-budget-usd", "1"]


def run(root, agent, mode, dry_run=False):
    argv = command(agent, root, mode)
    if dry_run:
        return {"agent": agent, "mode": mode, "dry_run": True, "prompt": argv[-1] if agent == "codex" else argv[2]}
    binary = shutil.which(argv[0])
    if not binary:
        raise ValueError(f"Agent CLI unavailable: {agent}")
    argv[0] = binary
    folder = root / "runs"
    folder.mkdir(exist_ok=True)
    with FileLock(str(folder / ".agent.lock"), timeout=0):
        run_id = uuid.uuid4().hex
        record = {"id": run_id, "agent": agent, "mode": mode, "started": now(), "state": "running"}
        target = folder / (run_id + ".json")
        write_json(target, record)
        try:
            from app.sync import synchronize
            paired = (root / ".sync.json").is_file() and read_json(root / ".sync.json").get("host")
            if paired:
                synchronize(root)
            before = set((root / "scout").glob("*.json"))
            with (folder / (run_id + ".log")).open("xb") as output:
                subprocess.run(argv, cwd=Path(__file__).resolve().parents[1], stdin=subprocess.DEVNULL,
                               stdout=output, stderr=subprocess.STDOUT, timeout=3600, check=True)
            if mode == "scout":
                new = set((root / "scout").glob("*.json")) - before
                if not new or any(not isinstance(read_json(path).get("jobs"), list) for path in new):
                    raise ValueError("Agent returned without a new, valid scout queue")
                record["queues"] = sorted(p.name for p in new)
            if paired:
                synchronize(root)
            record["state"] = "finished"
        except Exception as error:
            record.update(state="failed", error=type(error).__name__)
            raise RuntimeError(f"Agent session failed. See private run {run_id}") from error
        finally:
            write_json(target, {**record, "ended": now()})
        return read_json(target)
