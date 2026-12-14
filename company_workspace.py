"""Persistent Company Memory & Real Project Workspace for AI Agency."""

import json
import re
import subprocess
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "company_data"
PROJECTS_DIR = DATA_DIR / "projects"
MEMORY_FILE = DATA_DIR / "memory.json"


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    if not MEMORY_FILE.exists():
        MEMORY_FILE.write_text(
            json.dumps({"company_vision": "", "projects": {}, "notes": []}, indent=2),
            encoding="utf-8",
        )


def load_memory() -> dict:
    ensure_dirs()
    try:
        return json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"company_vision": "", "projects": {}, "notes": []}


def save_memory(mem: dict) -> None:
    ensure_dirs()
    MEMORY_FILE.write_text(json.dumps(mem, indent=2), encoding="utf-8")


def slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", name.lower()).strip("-")
    return s[:40] or f"project-{int(time.time())}"


def get_project_dir(slug: str) -> Path:
    ensure_dirs()
    safe = slugify(slug)
    p = PROJECTS_DIR / safe
    p.mkdir(parents=True, exist_ok=True)
    return p


def write_project_file(slug: str, rel_path: str, content: str) -> str:
    pdir = get_project_dir(slug)
    target = (pdir / rel_path).resolve()
    if not str(target).startswith(str(pdir.resolve())):
        raise ValueError("Invalid path outside project workspace")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return f"Wrote {rel_path} ({len(content)} bytes)"


IGNORED_DIRS = {
    "node_modules",
    ".git",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    "dist",
    "build",
    ".next",
    "target",
    "coverage",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".cache",
    "out",
    "artifacts",
    "cache",
    "typechain-types",
}
IGNORED_SUFFIXES = (".pyc", ".pyo", ".pyd", ".so", ".dylib", ".dll", ".log", ".tmp")


def list_project_files(slug: str) -> list[str]:
    pdir = get_project_dir(slug)
    files = []
    for f in sorted(pdir.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(pdir)
        if any(part in IGNORED_DIRS for part in rel.parts[:-1]):
            continue
        if f.name == ".DS_Store" or f.name.endswith(IGNORED_SUFFIXES):
            continue
        files.append(str(rel))
    return files


def run_project_command(slug: str, cmd: str, timeout: int = 20) -> str:
    pdir = get_project_dir(slug)
    blocked = ("rm -rf /", "mkfs", "dd if=", ":(){", "shutdown", "reboot")
    if any(b in cmd for b in blocked):
        return "Blocked unsafe command"
    try:
        proc = subprocess.run(
            cmd,
            shell=True,
            cwd=str(pdir),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        out = (proc.stdout or "") + (proc.stderr or "")
        return f"Exit {proc.returncode}:\n{out[:2000]}".strip()
    except subprocess.TimeoutExpired:
        return f"Command timed out after {timeout}s"
    except Exception as e:
        return f"Execution error: {e}"
