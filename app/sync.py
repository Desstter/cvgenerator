"""Incremental, two-way SSH exchange. No public sync endpoint or remote file paths from jobs."""
import base64
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

from app.cli import now, read_json, write_json
from app.services.workspace import workspace_lock


def digest(value):
    data = value if isinstance(value, bytes) else json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(data).hexdigest()


def safe_name(name, extension):
    if (not re.fullmatch(r"[\w .()+@-]+", name) or not name.endswith(extension)
            or name.startswith(".") or len(name) > 245):
        raise ValueError("Invalid workspace filename")
    return name


def inventory(root):
    items = {}
    for filename in ("base_cv.json", "base_cv_bilingual.json"):
        path = root / "data" / filename
        if path.exists():
            items["profile/" + filename] = read_json(path)
    for kind, filename, key in (("record", "data/history.json", "id"),
                                ("application", "applications.json", "key")):
        path = root / filename
        for row in read_json(path) if path.exists() else []:
            label = kind + "/" + row[key]
            if label in items:
                raise ValueError("Duplicate workspace key")
            items[label] = row
            if kind == "record":
                name = safe_name(row["pdf_filename"], ".pdf")
                pdf = root / "saved" / name
                if pdf.is_file() and not pdf.is_symlink():
                    items["saved/" + name] = pdf.read_bytes()
    for folder in ("scout", "reviews", "decisions"):
        for path in (root / folder).glob("*.json"):
            if not path.is_symlink():
                items[folder + "/" + safe_name(path.name, ".json")] = read_json(path)
    return items


def manifest(items):
    return {key: digest(value) for key, value in items.items()}


def delta(items, hashes, previous):
    return {k: base64.b64encode(v).decode() if isinstance(v, bytes) else v
            for k, v in items.items() if hashes[k] != previous.get(k)}


def merge(current, changes, previous):
    """Three-way union. Never propagate deletion or silently overwrite concurrent edits."""
    result = current.copy()
    for key, value in changes.items():
        kind, name = key.split("/", 1)
        if kind == "saved":
            safe_name(name, ".pdf")
            value = base64.b64decode(value, validate=True)
            if not value.startswith(b"%PDF"):
                raise ValueError("Invalid PDF")
        elif kind in {"scout", "reviews", "decisions"}:
            safe_name(name, ".json")
        elif kind == "profile" and name in {"base_cv.json", "base_cv_bilingual.json"}:
            from app.models.schemas import BaseCVStore
            BaseCVStore.model_validate(value)
            if key in current and current[key]["cv"]["contact"] != value["cv"]["contact"]:
                raise ValueError("Profile identity conflict")
        elif kind in {"application", "record"} and value["id" if kind == "record" else "key"] == name:
            if kind == "record":
                safe_name(value["pdf_filename"], ".pdf")
        else:
            raise ValueError("Unknown sync object")
        if key in current and current[key] != value:
            if kind == "saved" or digest(current[key]) != previous.get(key):
                raise ValueError(f"Concurrent edit to {key}. Both copies preserved")
        result[key] = value
    return result


def persist(root, old, new):
    changed = {k for k in new if old.get(k) != new[k]}
    for key in changed:
        kind, name = key.split("/", 1)
        if kind in ("application", "record"):
            continue
        folder = root / ("data" if kind == "profile" else kind)
        folder.mkdir(exist_ok=True)
        target = folder / name
        if kind == "saved":
            tmp = folder / (uuid.uuid4().hex + ".tmp")
            try:
                tmp.write_bytes(new[key])
                os.replace(tmp, target)
            finally:
                tmp.unlink(missing_ok=True)
        else:
            if key in old:
                write_json(root / "data" / "revisions" / (uuid.uuid4().hex + ".json"), old[key])
            write_json(target, new[key])
    for kind, filename, field in (("record/", "data/history.json", "date"),
                                  ("application/", "applications.json", "updated_at")):
        if any(key.startswith(kind) for key in changed):
            rows = [row for key, row in new.items() if key.startswith(kind)]
            write_json(root / filename, sorted(rows, key=lambda row: row[field], reverse=True))


def exchange(root, request):
    with workspace_lock(root / "data"):
        if request["pair"] != read_json(root / ".sync.json")["pair"]:
            raise ValueError("Wrong workspace pair")
        before = inventory(root)
        after = merge(before, request["changes"], request["base"])
        hashes = manifest(after)
        persist(root, before, after)
        write_json(root / ".sync-state.json", {"at": now(), "pair": request["pair"]})
        return {"changes": delta(after, hashes, request["hashes"]), "hashes": hashes}


def encode(value):
    return gzip.compress(json.dumps(value, ensure_ascii=False).encode(), compresslevel=2)


def decode(data):
    return json.loads(gzip.decompress(data))


def ssh_exchange(config, request):
    host = config["host"]
    if not re.fullmatch(r"[a-zA-Z0-9][\w.-]*", host):
        raise ValueError("Use a configured SSH alias")
    # Only operator-managed configuration, never a job or a model-provided command.
    command = config["receiver"]
    process = subprocess.run(["ssh", "-T", "-oBatchMode=yes", "-oConnectTimeout=8",
                              "-oStrictHostKeyChecking=yes", host, command],
                             input=encode(request), capture_output=True, timeout=90)
    if process.returncode:
        raise RuntimeError("SSH exchange failed. Check receiver, pairing and conflicting edits")
    return decode(process.stdout)


def synchronize(root, transport=ssh_exchange):
    config = read_json(root / ".sync.json")
    state = root / ".sync-state.json"
    with workspace_lock(root / "data"):
        prior = read_json(state) if state.exists() else {}
        if prior and prior["pair"] != config["pair"]:
            raise ValueError("Workspace pairing changed")
        previous = prior.get("hashes", {})
        before = inventory(root)
        hashes = manifest(before)
        outgoing = delta(before, hashes, previous)
        response = transport(config, {"pair": config["pair"], "base": previous,
                                      "changes": outgoing, "hashes": hashes})
        after = merge(before, response["changes"], previous)
        if manifest(after) != response["hashes"]:
            raise ValueError("Manifest mismatch. No local data replaced")
        persist(root, before, after)
        summary = {"at": now(), "pushed": len(outgoing), "pulled": len(response["changes"]),
                   "objects": len(after)}
        write_json(state, {"pair": config["pair"], "hashes": response["hashes"], **summary})
        return summary


def auto_sync(root):
    if not (root / ".sync.json").exists():
        return
    try:
        if read_json(root / ".sync.json").get("host"):
            synchronize(root)
            (root / ".sync-pending").unlink(missing_ok=True)
    except Exception as exc:
        (root / ".sync-pending").touch()
        print(f"Saved locally. Sync pending ({type(exc).__name__}). Retry with sync.", file=sys.stderr)


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve(strict=True)
    sys.stdout.buffer.write(encode(exchange(root, decode(sys.stdin.buffer.read()))))
