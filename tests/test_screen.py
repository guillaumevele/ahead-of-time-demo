"""The decision screen's server: what it shows, and who can say yes."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from aot import decision, proof, screen, tracing
from aot.store import Store

SPEC = {"name": "stock", "question": "Combien ?", "series_sql": "fr_load", "horizon": 8, "unit": "pièces",
        "kind": "quantity", "cost_under": 4, "cost_over": 1, "action": "préparer {value} pièces du {start} au {end}"}
needs_cli = pytest.mark.skipif(not proof.CLI.exists(), reason="agent-proof CLI not installed")


@pytest.fixture()
def running(tmp_path, flat_forecast):
    db = tmp_path / "db"
    with Store.brief(db) as s:
        s.load_series()
        r = decision.propose(s, SPEC, tracing.Tracer(None), allow_untraced=True,
                             llm=lambda m: json.dumps({"value": 900, "rationale": "r", "confidence": "medium"}))
    codes = []
    server = screen.Screen(0, codes.append, db, tmp_path / "receipts")
    # shutdown() waits for the next poll. Keep the real HTTP loop and close it for every test.
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield server, codes, r["id"]
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def call(server, path, body=None, **headers):
    data = None if body is None else json.dumps(body).encode()
    base = {"Origin": server.url.rstrip("/"), "Content-Type": "application/json"} if data else {}
    req = urllib.request.Request(server.url.rstrip("/") + path, data=data, headers=base | headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def test_the_page_gets_the_past_and_the_whole_forecast(running):
    server, codes, action_id = running
    status, data = call(server, "/api/proposals")
    (p,) = data["proposals"]
    assert status == 200 and p["id"] == action_id and p["status"] == "proposed"
    assert len(p["chart"]["future"]["quantiles"]) == 8 and len(p["chart"]["past"]["value"]) >= 14
    assert "None" not in p["dry_run"]
    assert codes[0] not in json.dumps(data)  # the code is never sent to the page


def test_conditional_poll_tracks_the_device_lock_and_external_writes(running):
    server, _, action_id = running
    url = server.url + "api/proposals"
    with urllib.request.urlopen(url, timeout=60) as first:
        tag = first.headers["ETag"]
        assert tag and first.headers["Cache-Control"] == "no-store"
        assert not json.load(first)["mine"]
    headers = {"If-None-Match": tag}
    with pytest.raises(urllib.error.HTTPError) as same:
        urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60)
    with same.value as response:
        assert response.code == 304 and response.read() == b""
        assert response.headers["ETag"] == tag and response.headers["Cache-Control"] == "no-store"
    assert call(server, "/api/proposals", **headers, Host="evil.example")[0] == 403
    assert call(server, "/api/proposals", **(headers | {"X-Device": server.device}))[1]["mine"]
    for _ in range(screen.MAX_WRONG):
        server.code.use("")
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as locked:
        assert json.load(locked)["locked"]
        headers["If-None-Match"] = locked.headers["ETag"]
    with Store.brief(server.db) as store:
        store.log_event("another", "proposed", "agent", {"chart": {}})
    status, data = call(server, "/api/proposals", **headers)
    assert status == 200 and [p["id"] for p in data["proposals"]] == ["another", action_id]


def test_no_yes_without_the_code_shown_in_the_terminal(running):
    server, codes, action_id = running
    wrong = "000000" if codes[0] != "000000" else "111111"
    body = {"id": action_id, "verdict": "approve", "operator": "alice", "code": wrong}
    for _ in range(screen.MAX_WRONG - 1):
        assert call(server, "/api/decide", body)[0] == 401
    assert call(server, "/api/decide", body)[0] == 423
    assert call(server, "/api/decide", body | {"code": codes[0]})[0] == 423  # locked, even with the right code
    assert call(server, "/api/proposals")[1]["proposals"][0]["status"] == "proposed"


def test_other_origins_and_hosts_are_refused(running):
    server, codes, action_id = running
    body = {"id": action_id, "verdict": "approve", "operator": "alice", "code": codes[0]}
    assert call(server, "/api/decide", body, Origin="http://evil.example")[0] == 403
    assert call(server, "/api/decide", body, **{"Content-Type": "text/plain"})[0] == 403
    assert call(server, "/api/proposals", Host="evil.example")[0] == 403
    assert call(server, "/../approval.py")[0] == 404


@needs_cli
def test_a_yes_runs_the_dry_run_and_uses_up_the_code(running):
    server, codes, action_id = running
    body = {"id": action_id, "verdict": "approve", "operator": "alice", "code": codes[0], "reason": "ok"}
    status, data = call(server, "/api/decide", body)
    assert status == 200 and data["result"].startswith("DRY RUN - would préparer 900 pièces"), data
    assert len(codes) == 2 and call(server, "/api/decide", body)[0] == 401
    p = call(server, "/api/proposals")[1]["proposals"][0]
    assert p["status"] == "executed_dry_run" and p["decided"]["by"] == "alice" and p["decided"]["reason"] == "ok"


def test_a_no_keeps_its_reason_and_runs_nothing(running):
    server, codes, action_id = running
    body = {"id": action_id, "verdict": "reject", "operator": "alice", "code": codes[0], "reason": "jour férié"}
    assert call(server, "/api/decide", body) == (200, {"status": "rejected", "result": ""})
    p = call(server, "/api/proposals")[1]["proposals"][0]
    assert p["status"] == "rejected" and p["decided"]["reason"] == "jour férié" and "result" not in p


def test_a_held_finger_counts_only_on_a_known_screen(running, monkeypatch):
    server, _, action_id = running
    mine = {"X-Device": server.device}
    body = {"id": action_id, "verdict": "approve", "operator": "alice", "how": "hold"}
    assert call(server, "/api/hold", {"id": action_id})[0] == 403  # the agent has no finger
    hold = call(server, "/api/hold", {"id": action_id}, **mine)[1]["hold"]
    assert call(server, "/api/decide", body | {"hold": hold}, **mine)[0] == 401  # let go too early
    monkeypatch.setattr(server.holds, "LEAST", 0)
    hold = call(server, "/api/hold", {"id": "another"}, **mine)[1]["hold"]
    assert call(server, "/api/decide", body | {"hold": hold}, **mine)[0] == 401  # held for something else
    hold = call(server, "/api/hold", {"id": action_id}, **mine)[1]["hold"]
    assert call(server, "/api/decide", body | {"hold": hold})[0] == 401  # another screen
    assert call(server, "/api/proposals")[1]["proposals"][0]["status"] == "proposed"


def test_a_refusal_needs_no_proof_on_a_known_screen(running):
    server, _, action_id = running
    body = {"id": action_id, "verdict": "reject", "operator": "alice", "how": "hold", "reason": "non"}
    assert call(server, "/api/decide", body)[0] == 401
    assert call(server, "/api/decide", body, **{"X-Device": server.device})[0] == 200


def test_an_authenticator_code_counts_only_on_a_known_screen(running, monkeypatch):
    server, _, action_id = running
    monkeypatch.setattr(server.app, "check", lambda code: True)
    body = {"id": action_id, "verdict": "approve", "operator": "alice", "how": "app", "code": "123456"}
    assert call(server, "/api/decide", body)[0] == 401
    assert call(server, "/api/proposals")[1]["proposals"][0]["status"] == "proposed"


def test_the_look_of_the_project_is_kept_and_only_a_known_screen_changes_it(running, monkeypatch, tmp_path):
    server, _, _ = running
    monkeypatch.setattr(screen.projects, "ROOT", tmp_path)
    monkeypatch.setattr(screen.projects, "HOME", tmp_path / ".projects")
    new = {"name": "La Cantine", "colour": "#0b6b4f", "coat": "noir", "more": "x"}
    assert call(server, "/api/project", new)[0] == 403
    assert call(server, "/api/project", new | {"colour": "red;}"}, **{"X-Device": server.device})[1] == {"name": "La Cantine", "coat": "noir"}
    assert call(server, "/api/project", new, **{"X-Device": server.device})[0] == 200
    assert call(server, "/api/proposals")[1]["project"] == {"id": "exemple", "name": "La Cantine", "colour": "#0b6b4f", "coat": "noir"}


def test_each_project_keeps_its_own_decisions_and_data(running, monkeypatch, tmp_path):
    server, _, action_id = running
    monkeypatch.setattr(screen.projects, "ROOT", tmp_path)
    monkeypatch.setattr(screen.projects, "HOME", tmp_path / ".projects")
    monkeypatch.setattr(screen.intake.sources, "KIT", tmp_path / "data" / "kit")
    example, mine = server.db, {"X-Device": server.device}
    assert call(server, "/api/projects", {"name": "Livraisons"})[0] == 403  # a known screen only
    new = call(server, "/api/projects", {"name": "Livraisons", "colour": "#0b6b4f", "coat": "noir"}, **mine)[1]["id"]
    got = call(server, "/api/proposals")[1]
    assert got["proposals"] == [] and got["project"]["name"] == "Livraisons" and [p["id"] for p in got["projects"]] == [new, "exemple"]
    assert screen.projects.current() == new and screen.intake.sources.KIT == tmp_path / ".projects" / new / "kit"
    with screen.Store.brief(server.db) as store:
        store.log_event("other1", "proposed", "agent", {"chart": {}, "kind": "quantity"})
    monkeypatch.setattr(screen.projects, "places", lambda n, real=screen.projects.places: (example, real(n)[1]) if n == "exemple" else real(n))
    assert call(server, "/api/projects", {"id": "exemple"}, **mine)[0] == 200
    assert [p["id"] for p in call(server, "/api/proposals")[1]["proposals"]] == [action_id]
    assert call(server, "/api/projects", {"id": new}, **mine)[0] == 200
    assert [p["id"] for p in call(server, "/api/proposals")[1]["proposals"]] == ["other1"]
    assert call(server, "/api/projects", {"id": "../../etc"}, **mine)[0] == 404
    with server.talking:  # the agent is answering: its answer belongs to the project it was asked in
        assert call(server, "/api/projects", {"id": "exemple"}, **mine)[0] == 409


def test_a_refused_proposal_can_come_back_and_the_refusal_stays(running):
    server, _, action_id = running
    mine = {"X-Device": server.device}
    assert call(server, "/api/again", {"id": action_id}, **mine)[0] == 409  # not decided yet
    call(server, "/api/decide", {"id": action_id, "verdict": "reject", "operator": "alice", "how": "hold"}, **mine)
    assert call(server, "/api/again", {"id": action_id})[0] == 403
    new = call(server, "/api/again", {"id": action_id, "operator": "alice"}, **mine)[1]["id"]
    got = {p["id"]: p["status"] for p in call(server, "/api/proposals")[1]["proposals"]}
    assert got == {action_id: "rejected", new: "proposed"}


def test_the_split_is_worked_out_once_and_never_blocks_a_question(running):
    server, _, action_id = running
    asked = []

    def fake(args, text="", waiting=True):
        asked.append((args, waiting))
        yield {"end": {"do": "share", "parts": []}}

    server.agent = fake
    with server.talking:  # a question is being answered
        for _ in range(2):
            assert call(server, "/api/share", {"id": action_id}) == (200, {"end": {"do": "share", "parts": []}})
    assert asked == [(["share", action_id], False)]


def test_split_cache_is_scoped_to_the_project(running):
    server, _, action_id = running

    def fake(*args):
        yield {"end": {"do": "share", "parts": [server.project]}}

    server.agent = fake
    for project in ("first", "second", "first"):
        server.project = project
        assert call(server, "/api/share", {"id": action_id})[1]["end"]["parts"] == [project]


def test_poll_never_combines_two_projects(running, monkeypatch, tmp_path):
    server, _, _ = running
    monkeypatch.setattr(screen.projects, "ROOT", tmp_path)
    monkeypatch.setattr(screen.projects, "HOME", tmp_path / ".projects")
    monkeypatch.setattr(screen.intake.sources, "KIT", tmp_path / "kit")
    second = screen.projects.create()
    original = screen.proposals

    def interrupted(db):
        rows = original(db)
        server.open(second)
        return rows

    monkeypatch.setattr(screen, "proposals", interrupted)
    assert call(server, "/api/proposals")[0] == 409
    monkeypatch.setattr(screen, "proposals", original)
    status, data = call(server, "/api/proposals")
    assert status == 200 and data["project"]["id"] == second and data["proposals"] == []


def test_share_discards_a_result_if_the_project_changed_and_came_back(running, monkeypatch, tmp_path):
    server, _, action_id = running
    monkeypatch.setattr(screen.projects, "ROOT", tmp_path)
    monkeypatch.setattr(screen.projects, "HOME", tmp_path / ".projects")
    monkeypatch.setattr(screen.intake.sources, "KIT", tmp_path / "kit")
    first, second = server.project, screen.projects.create()

    def interrupted(*args):
        server.open(second)
        used = screen.projects.current()
        server.open(first)
        yield {"end": {"do": "share", "parts": [used]}}

    server.agent = interrupted
    assert call(server, "/api/share", {"id": action_id})[0] == 409
    server.agent = lambda *args: iter([{"end": {"do": "share", "parts": [first]}}])
    assert call(server, "/api/share", {"id": action_id})[1]["end"]["parts"] == [first]
