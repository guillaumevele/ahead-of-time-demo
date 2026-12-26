"""The decision screen: a local page where a person sees the forecast and says yes or no.

    uv run python -m aot screen        # then open the address it prints

The yes does not travel through the agent. The address printed in the terminal carries a key that only the person's
browser gets. From there the person picks how to say yes: keep a finger on the button (the time is measured here),
Face ID or Touch ID, an authenticator app, or a one-time code shown in the terminal (aot/passkey.py). Five wrong
codes in a row lock the codes until the screen is restarted.

Guards, and what they are for:
- it listens on 127.0.0.1 and checks the Host header: no other machine, no DNS rebinding;
- a decision must come from the page itself (Origin, JSON body): no other website can post one;
- starting it needs an interactive terminal, like `aot review`.
This is a process guard, not a security boundary: an agent with a free shell on this machine
could still write to the database. The operator profile of Vibe has no shell.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import os
import secrets
import subprocess
import sys
import threading
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Iterator

from . import approval, intake, projects
from .passkey import Authenticator, Holds, Passkeys
from .store import DEFAULT_DB_PATH, ROOT, Store

WEB = Path(__file__).resolve().parent / "web"
MAX_BODY = 8_000
MAX_FILE = 200_000_000
MAX_WRONG = 5
MAX_TEXT = 2000
AGENT_TIME = 240  # seconds
_DB = threading.Lock()  # one chDB connection at a time inside this process too
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


class OneTimeCode:
    """Six digits for the next decision. `announce` is the only place the code is ever shown."""

    def __init__(self, announce: Callable[[str], None]):
        self._announce, self._wrong, self._lock = announce, 0, threading.Lock()
        self._renew()

    def _renew(self) -> None:
        self._code = f"{secrets.randbelow(10**6):06d}"
        self._announce(self._code)

    @property
    def locked(self) -> bool:
        return self._wrong >= MAX_WRONG

    def use(self, typed: str) -> bool:
        with self._lock:
            digits = "".join(c for c in str(typed) if c.isdigit())
            if self.locked:
                return False
            if not hmac.compare_digest(digits, self._code):
                self._wrong += 1
                return False
            self._wrong = 0
            self._renew()
            return True


def proposals(db: Path | str, replaced: bool = False) -> list[dict]:
    """Every proposal that carries its forecast, newest first, with where it stands."""
    with _DB, Store.brief(db) as store:
        ev = store.events()
    out: dict[str, dict] = {}
    for row in ev.itertuples():
        payload = json.loads(row.payload) if row.payload else {}
        if row.event == "proposed":
            if "chart" in payload:
                out[row.id] = payload | {"id": row.id, "proposed_at": row.ts.isoformat(), "status": "proposed"}
        elif row.id in out:
            out[row.id]["status"] = row.event
            if row.event in ("approved", "rejected"):
                out[row.id]["decided"] = {"by": row.actor.removeprefix("human:"), "at": row.ts.isoformat(),
                                          "reason": payload.get("reason", "")}
            if row.event == "executed_dry_run":
                out[row.id]["result"] = payload.get("message", "")
    # A proposal made again with what the team knows takes the place of the first one, until a person decides.
    old = {p.get("context", {}).get("replaces") or p.get("replaces") for p in out.values()}
    kept = [p for p in out.values() if replaced or p["id"] not in old or p["status"] != "proposed"]
    return sorted(kept, key=lambda p: p["proposed_at"], reverse=True)


def keys_for_agent() -> dict:
    """The agent's keys, for the process that proposes: from the environment, else the usual files of this machine."""
    env = dict(os.environ)
    for var, default in (("AOT_ENV_FILE", "~/.vibe/.env"), ("AOT_LANGFUSE_FILE", "~/.config/langfuse/credentials.env")):
        path = Path(env.get(var, default)).expanduser()
        for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
            k, sep, v = line.strip().removeprefix("export ").partition("=")
            if sep and k.strip() in ("MISTRAL_API_KEY", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_HOST"):
                env.setdefault(k.strip(), v.strip().strip("'\""))
    return env


_waiting: list[subprocess.Popen] = []  # an agent already loaded, for the next question


def _spawn(args: list[str]) -> subprocess.Popen:
    env = keys_for_agent() | {"HF_HUB_OFFLINE": "1", "PYTHONUNBUFFERED": "1"}
    env.pop("AOT_DEVICE", None)  # the key of the person's browser
    return subprocess.Popen([sys.executable, "-m", "aot", *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, cwd=ROOT, text=True, env=env)


def agent(args: list[str], text: str = "", waiting: bool = True) -> Iterator[dict]:
    """One run of the agent in its own process: it can answer or propose, never approve. Yields what it prints, line by line.
    `waiting` uses the agent that is already loaded; work done aside leaves it for the next question."""
    p, keep = None, waiting and bool(_waiting)
    while waiting and _waiting and p is None:
        p = _waiting.pop()
        p = p if p.poll() is None else None
    if p:
        text = json.dumps({"args": args, "text": text}) + "\n"
    else:
        p = _spawn(args)
    stop = threading.Timer(AGENT_TIME, p.kill)
    stop.start()
    try:
        p.stdin.write(text)
        p.stdin.close()
        for line in p.stdout:
            if line.startswith("{"):
                yield json.loads(line)
    finally:
        stop.cancel()
        p.kill()
        p.wait()
        if keep:
            try:
                _waiting.append(_spawn(["ready"]))
            except OSError:  # the next question will just start an agent itself
                pass


def mark(trace_id: str | None, event: str, reason: str) -> None:
    """The person's answer becomes a score on the agent's trace in Langfuse. Never blocks the decision."""
    if not trace_id:
        return
    env = keys_for_agent()
    if not env.get("LANGFUSE_SECRET_KEY"):
        return
    try:
        from langfuse import Langfuse

        from .tracing import Tracer

        t = Tracer(Langfuse(public_key=env["LANGFUSE_PUBLIC_KEY"], secret_key=env["LANGFUSE_SECRET_KEY"], host=env.get("LANGFUSE_HOST")))
        t.score(trace_id, "human_decision", float(event == "approved"), reason)
        t.flush()
    except Exception:  # the decision is already recorded here
        pass


def again(db: Path | str, action_id: str, operator: str) -> str:
    """A person changes their mind after a refusal: the same proposal comes back, under a new id. The refusal stays in the log."""
    with _DB, Store.brief(db) as store:
        if store.status(action_id) != "rejected":
            raise approval.ApprovalError("only a refused proposal can come back")
        new = uuid.uuid4().hex[:8]
        store.log_event(new, "proposed", f"human:{operator[:60] or 'someone'}", store.proposal(action_id) | {"again": action_id})
    return new


def decide(db: Path | str, body: dict, receipts: Path | None = None) -> dict:
    """Record the person's decision; an approval is followed by the dry run, and nothing else."""
    action_id, verdict = str(body.get("id", "")), body.get("verdict")
    if verdict not in ("approve", "reject"):
        raise approval.ApprovalError("verdict must be approve or reject")
    typed = approval.confirmation_phrase(action_id) if verdict == "approve" else "reject"
    with _DB, Store.brief(db) as store:
        event = approval.decide(store, action_id, str(body.get("operator", ""))[:60], typed, receipts,
                                reason=str(body.get("reason", "")), channel=str(body.get("how", "code"))[:20])
        result = approval.execute(store, action_id, receipts) if event == "approved" else ""
        trace = (store.proposal(action_id) or {}).get("trace_id")
    if receipts is None and trace:
        threading.Thread(target=mark, args=(trace, event, str(body.get("reason", ""))[:200]), daemon=True).start()
    return {"status": "executed_dry_run" if result else event, "result": result}


class _Handler(BaseHTTPRequestHandler):
    server: "Screen"

    def log_message(self, *_):  # the terminal is for the codes
        pass

    def _head(self, status: int, kind: str, **more: str) -> None:
        self.send_response(status)
        for k, v in ({"Content-Type": kind, "Cache-Control": "no-store", "Content-Security-Policy": CSP,
                      "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"} | more).items():
            self.send_header(k, v)
        self.end_headers()

    def _send(self, status: int, body: bytes, kind: str = "application/json", **headers: str) -> None:
        self._head(status, kind, **{"Content-Length": str(len(body))}, **headers)
        self.wfile.write(body)

    def _json(self, status: int, data) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode())

    def _local(self) -> bool:
        if self.headers.get("Host", "") in self.server.hosts:
            return True
        self._json(403, {"error": "this screen only answers on this machine"})
        return False

    def do_GET(self) -> None:
        if not self._local():
            return
        path = self.path.split("?")[0]
        if path == "/api/proposals":
            try:
                with _DB:
                    revision, project, db = self.server.project_revision, self.server.project, self.server.db
                data = {"proposals": proposals(db), "locked": self.server.code.locked, "mine": self._mine(),
                        "operator": os.environ.get("AOT_OPERATOR", ""), "project": projects.look(project) | {"id": project},
                        "projects": projects.every(), "app": bool(self.server.app.secret())}
                if revision != self.server.project_revision:
                    return self._json(409, {"error": "project changed"})
                # Another process can write to the log. Validate the entire view, including device and lock.
                body = json.dumps(data, ensure_ascii=False).encode()
                tag = '"' + hashlib.sha256(body).hexdigest() + '"'
                if self.headers.get("If-None-Match") == tag:
                    return self._head(304, "application/json", ETag=tag, Vary="X-Device")
                return self._send(200, body, ETag=tag, Vary="X-Device")
            except Exception as exc:
                return self._json(503, {"error": str(exc).splitlines()[0][:200]})
        target = (WEB / (path.lstrip("/") or "index.html")).resolve()
        if not target.is_relative_to(WEB) or not target.is_file():
            return self._json(404, {"error": "not found"})
        kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        page = target.read_bytes()
        if target.name == "index.html" and os.environ.get("AOT_LANG") == "en":
            page = page.replace(b'lang="fr"', b'lang="en"', 1)
        self._send(200, page, kind + ("; charset=utf-8" if kind.startswith("text/") else ""))

    def do_POST(self) -> None:
        if not self._local():
            return
        origin = self.headers.get("Origin", "").removeprefix("http://")
        if origin in self.server.hosts and self.path.startswith("/api/data?"):
            return self._data()
        if origin not in self.server.hosts or self.headers.get("Content-Type") != "application/json":
            return self._json(403, {"error": "a decision must come from the page itself"})
        length = int(self.headers.get("Content-Length") or 0)
        if self.path not in ("/api/decide", "/api/ask", "/api/memo", "/api/key", "/api/hold", "/api/app", "/api/project", "/api/projects", "/api/again", "/api/share") or not 0 < length <= MAX_BODY:
            return self._json(404, {"error": "not found"})
        try:
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": "not a JSON object"})
        if self.path == "/api/memo":
            return self._agent(["memo"])
        if self.path == "/api/share" and str(body.get("id", "")).isalnum():
            return self._share(str(body["id"]))
        keys, purpose = self.server.keys, f"{body.get('verdict')} {body.get('id')}"
        if self.path == "/api/key":
            return self._json(200, keys.ask("add" if body.get("add") else purpose))
        if self.path == "/api/ask":
            action_id, text = str(body.get("id") or ""), str(body.get("text", "")).strip()
            if (action_id and not action_id.isalnum()) or not 0 < len(text) <= MAX_TEXT:
                return self._json(400, {"error": "a sentence is required"})
            return self._agent(["ask", *([action_id] if action_id else [])], text)
        if self.path in ("/api/hold", "/api/app", "/api/project", "/api/projects", "/api/again"):
            if not self._mine():
                return self._json(403, {"error": "open the page from the address of the terminal"})
            if self.path == "/api/again":
                try:
                    return self._json(200, {"id": again(self.server.db, str(body.get("id")), str(body.get("operator", "")))})
                except approval.ApprovalError as err:
                    return self._json(409, {"error": str(err)})
            if self.path == "/api/project":
                return self._json(200, projects.look(self.server.project, body))
            if self.path == "/api/projects":
                return self._open(body)
            return self._json(200, {"hold": self.server.holds.start(str(body.get("id")))} if self.path == "/api/hold" else self.server.app.start())
        status, error = self._person(body, keys, purpose)
        if error:
            return self._json(status, error)
        try:
            self._json(200, decide(self.server.db, body, self.server.receipts))
        except approval.ApprovalError as err:
            self._json(409, {"error": str(err).splitlines()[0][:300]})
    def _mine(self) -> bool:
        return hmac.compare_digest(self.headers.get("X-Device", "").encode(), self.server.device.encode())

    def _person(self, body: dict, keys: Passkeys, purpose: str) -> tuple[int, dict | None]:
        """Is it a person who answers, and who?"""
        how, code = body.get("how"), self.server.code
        if how == "face" and body.get("key"):
            body["operator"] = keys.check(body["key"], purpose)  # the name is the one of that device
            return (200, None) if body["operator"] else (401, {"error": "not recognised", "field": "key"})
        if not str(body.get("operator", "")).strip():
            return 400, {"error": "a name is required", "field": "operator"}
        if how == "face" and self._mine():  # a new device: its first signature is the answer
            try:
                keys.add(body["add"], str(body["operator"]).strip()[:60])
                return 200, None
            except (ValueError, KeyError, TypeError, IndexError, OSError):
                return 401, {"error": "not recognised", "field": "key"}
        if how == "hold" and self._mine() and self.server.holds.done(body.get("hold"), str(body.get("id"))):
            return 200, None
        if body.get("verdict") == "reject" and self._mine():  # a refusal starts nothing
            return 200, None
        if how == "app" and self._mine():  # the code alone is not enough: the screen must be known too
            return (200, None) if self.server.app.check(body.get("code", "")) else (401, {"error": "wrong code", "field": "code"})
        if how in (None, "code") and code.use(body.get("code", "")):
            return 200, None
        return (423 if code.locked else 401), {"error": "locked" if code.locked else "wrong code", "field": "code"}

    def _data(self) -> None:
        """A file dropped on the page: kept in data/kit/, then the agent reads it and proposes."""
        length = int(self.headers.get("Content-Length") or 0)
        name = urllib.parse.unquote(self.path.partition("?name=")[2])[:120]
        if not 0 < length <= MAX_FILE:
            return self._json(413, {"error": "Ce fichier est trop gros."})
        data = self.rfile.read(length)
        try:
            path = intake.keep(name, data)
        except ValueError as err:
            return self._json(400, {"error": str(err)})
        self._agent(["add", str(path)])

    def _open(self, body: dict) -> None:
        """Another project, or a new one. Not while the agent works: its answer belongs to the project it was asked in."""
        if not self.server.talking.acquire(blocking=False):
            return self._json(409, {"error": "busy"})
        try:
            name = str(body.get("id", ""))
            if not name:
                name = projects.create()
                projects.look(name, body)
            self._json(200, {"id": self.server.open(name)})
        except ValueError as err:
            self._json(404, {"error": str(err)})
        finally:
            self.server.talking.release()

    def _share(self, action_id: str) -> None:
        """How much for each part: worked out aside, once, so that a question never waits for it."""
        with _DB:
            key = (self.server.project, action_id)
            revision = self.server.project_revision
        with self.server.sharing:
            item = self.server.splits.get(key)
            if item is None and revision == self.server.project_revision:
                for message in self.server.agent(["share", action_id], "", False):
                    if "end" in message:
                        item = message
            # The worker reads the current project on startup. Even a switch back invalidates its result.
            with _DB:
                changed = revision != self.server.project_revision
                if item and not changed:
                    self.server.splits[key] = item
        if changed:
            return self._json(409, {"error": "project changed"})
        try:
            self._head(200, "application/x-ndjson; charset=utf-8")
            item = item or {"end": {"do": "answer", "text": "Je ne peux pas répartir cette décision."}}
            self.wfile.write(json.dumps(item, ensure_ascii=False).encode() + b"\n")
        except ConnectionError:
            pass

    def _agent(self, args: list[str], text: str = "") -> None:
        """Streams the agent's steps to the page, one JSON object per line. One run at a time."""
        if not self.server.talking.acquire(blocking=False):
            return self._json(409, {"error": "busy"})
        try:
            self._head(200, "application/x-ndjson; charset=utf-8")
            for item in self.server.agent(args, text):
                self.wfile.write(json.dumps(item, ensure_ascii=False).encode() + b"\n")
                self.wfile.flush()
        except ConnectionError:
            pass
        finally:
            self.server.talking.release()


class Screen(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64  # the page asks for all its files at once; with 5, the last one was refused

    def __init__(self, port: int, announce: Callable[[str], None], db: Path | str = DEFAULT_DB_PATH,
                 receipts: Path | None = None):
        super().__init__(("127.0.0.1", port), _Handler)
        port = self.server_address[1]
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.url = f"http://127.0.0.1:{port}/"
        self.db, self.receipts, self.code = db, receipts, OneTimeCode(announce)
        self.talking, self.agent = threading.Lock(), agent
        self.sharing, self.splits = threading.Lock(), {}
        self.keys, self.holds, self.app = Passkeys(os.environ.get("AOT_ORIGIN", "")), Holds(), Authenticator()
        self.project = projects.current()
        self.project_revision = 0
        self.device = os.environ.get("AOT_DEVICE") or secrets.token_urlsafe(18)

    def open(self, name: str) -> str:
        """The page, and every agent started from now on, work on this project."""
        with _DB:
            db, kit = projects.places(projects.choose(name))
            self.project_revision += 1
            self.project, self.db, intake.sources.KIT = name, db, kit
        if _waiting:  # it was loaded with the other project
            while _waiting:
                _waiting.pop().kill()
            _waiting.append(_spawn(["ready"]))
        return name

    def handle_error(self, request, client_address) -> None:
        if not isinstance(sys.exc_info()[1], ConnectionError):  # a closed tab must not cover the code in the terminal
            super().handle_error(request, client_address)


def main(port: int) -> int:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("refused: the decision screen needs an interactive terminal", file=sys.stderr)
        return 2
    screen = Screen(port, lambda code: print(f"  Code pour la prochaine décision : {code[:3]} {code[3:]}", flush=True))
    print(f"\n  Écran de décision : {screen.url}#cle={screen.device}\n  Ctrl+C pour l'arrêter.\n", flush=True)
    _waiting.append(_spawn(["ready"]))
    try:
        screen.serve_forever()
    except KeyboardInterrupt:
        print()
    return 0
