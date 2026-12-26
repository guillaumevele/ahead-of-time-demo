"""Several projects, one tool: each keeps its own data, decisions, name and colours, in its own folder.

The example lives where it always did (.chdb and data/kit). Another project is born in .projects/<id>/ and never moves:
the paths written in its data stay true. `.projects/current` says which one is open, for every process started after.
"""

from __future__ import annotations

import json
import re
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = ROOT / ".projects"
EXAMPLE = "exemple"


def current() -> str:
    try:
        name = (HOME / "current").read_text(encoding="utf-8").strip()
    except OSError:
        return EXAMPLE
    return name if re.fullmatch(r"[a-z0-9]{6,12}", name) and (HOME / name).is_dir() else EXAMPLE


def places(name: str) -> tuple[Path, Path]:
    """Where its decisions are, and where its data are."""
    return (ROOT / ".chdb", ROOT / "data" / "kit") if name == EXAMPLE else (HOME / name / ".chdb", HOME / name / "kit")


def choose(name: str) -> str:
    if name != EXAMPLE and not (re.fullmatch(r"[a-z0-9]{6,12}", name) and (HOME / name).is_dir()):
        raise ValueError("no such project")
    HOME.mkdir(exist_ok=True)
    (HOME / "current").write_text(name, encoding="utf-8")
    return name


def create() -> str:
    """An empty one. Nothing of the others is touched."""
    name = secrets.token_hex(4)
    places(name)[1].mkdir(parents=True)
    return name


def look(name: str, new: dict | None = None) -> dict:
    """The name and the colours of a project, next to its data. They change how the page looks, nothing else."""
    path = places(name)[1] / "project.json"
    if new is not None:
        kept = {"name": str(new.get("name", "")).strip()[:40], "colour": str(new.get("colour", "")), "coat": str(new.get("coat", ""))[:10]}
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", kept["colour"]):
            kept.pop("colour")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(kept, ensure_ascii=False), encoding="utf-8")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def about(name: str) -> str:
    """What its data are, in the words found when they were read."""
    for f in sorted(places(name)[1].glob("*.source.json"), key=lambda f: f.stat().st_mtime, reverse=True):
        try:
            return str(json.loads(f.read_text(encoding="utf-8")).get("about", ""))[:120]
        except (OSError, ValueError):
            continue
    return ""


def every() -> list[dict]:
    """The example first, then the others, the newest on top."""
    def born(p: Path) -> float:
        s = p.stat()
        return getattr(s, "st_birthtime", s.st_mtime)  # Linux does not give the birth of a folder

    others = sorted((p for p in HOME.glob("*") if p.is_dir()), key=born, reverse=True) if HOME.exists() else []
    return [{"id": n, "about": about(n)} | look(n) for n in [*(p.name for p in others), EXAMPLE]]
