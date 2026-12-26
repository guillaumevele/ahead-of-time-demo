"""Puts the demo back to its start, between two rehearsals. Nothing is deleted: what was there goes to .demo/.

    uv run python scripts/demo.py          # one second
    uv run python scripts/demo.py --new    # two minutes: asks the agent again (AOT_LANG=en for English)
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
(ROOT / ".projects").mkdir(exist_ok=True)
(ROOT / ".projects" / "current").write_text("exemple")  # the other projects stay as they are
from aot import screen, sources  # noqa: E402

DEMO, DB = ROOT / ".demo", ROOT / ".chdb"
# Offline only once Timestral's weights are on this machine: a new teammate downloads them on the first run.
CACHE = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub" / "models--mistralai--Timestral-123M"
OFFLINE = {"HF_HUB_OFFLINE": "1"} if CACHE.exists() else {}
START = DEMO / f"start-{os.environ.get('AOT_LANG', 'fr')}"


def aside() -> None:
    """The decisions and the dropped data of the last rehearsal."""
    away = DEMO / datetime.now().strftime("%Y%m%d-%H%M%S")
    away.mkdir(parents=True)
    for p in [DB, *sources.KIT.glob("*.source.json"), sources.KIT / "project.json", sources.KIT / "evenements.csv"]:
        if p.exists():
            shutil.move(str(p), away / p.name)


def agent(*args: str, text: str = "") -> str:
    r = subprocess.run([sys.executable, "-m", "aot", *args], input=text, capture_output=True, text=True, cwd=ROOT,
                       env=screen.keys_for_agent() | OFFLINE)
    if r.returncode:
        sys.exit(r.stderr[-400:])
    return r.stdout


if subprocess.run(["pgrep", "-f", "aot screen"], capture_output=True).stdout:
    sys.exit("Arrête d'abord l'écran (Ctrl+C dans son terminal).")
aside()
sources.KIT.mkdir(parents=True, exist_ok=True)
shutil.copy(ROOT / "data" / "croissants_exemple.source.json", sources.KIT)  # the invented bakeries
if "--new" in sys.argv or not START.exists():
    spec = str(ROOT / "specs" / "croissants.toml")
    first = agent("propose", "--spec", spec).rsplit(" ", 1)[-1].strip()
    print("sans le message :", first, flush=True)
    said = agent("ask", first, text="Tomorrow is a public holiday." if os.environ.get("AOT_LANG") == "en" else "Demain c'est férié.")
    print("avec le message (secours) :", json.loads(said.strip().splitlines()[-1])["end"], flush=True)
    print("pour la démo :", agent("propose", "--spec", spec).rsplit(" ", 1)[-1].strip(), flush=True)
    if START.exists():
        shutil.move(str(START), DEMO / f"{START.name}-{datetime.now():%Y%m%d-%H%M%S}")
    shutil.copytree(DB, START, symlinks=True)  # ClickHouse links its databases
else:
    shutil.copytree(START, DB, symlinks=True)
print("Prêt : uv run python -m aot screen")
