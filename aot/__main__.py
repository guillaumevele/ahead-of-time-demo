"""Command line: python -m aot {propose,review,screen,execute,log,sources}

The persistent database accepts one process at a time, so every command opens it for a moment
and gives it back: a person thinking in `review`, or Mistral thinking in `propose`, blocks nobody.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from . import tracing

if TYPE_CHECKING:
    from .store import Store


class _Log:
    """What a proposal writes: its events and its forecasts, each in a short-lived connection."""

    @staticmethod
    def log_event(*args) -> None:
        from .store import Store

        with Store.brief() as store:
            store.log_event(*args)

    @staticmethod
    def log_forecast(*args, **kw) -> None:
        from .store import Store

        with Store.brief() as store:
            store.log_forecast(*args, **kw)


def _data() -> Store:
    """Every series, in memory (no lock on the persistent database), read-only: the SQL may come from an agent."""
    from . import sources
    from .store import MORE_SERIES, SERIES, Store

    data = Store()
    for name in SERIES | MORE_SERIES:
        data.load_series(name)
    sources.load(data)
    data.lock()
    return data


def _line(o: dict) -> None:
    print(json.dumps(o, ensure_ascii=False), flush=True)


def _page_tracer():
    return tracing.from_env(lambda s: _line({"done" if "ms" in s else "doing": s}))


def _ask(args) -> int:
    """One sentence from the page. Prints one JSON object per line: the steps, then the end."""
    from . import ask, memo, screen
    from .store import DEFAULT_DB_PATH

    text = sys.stdin.read()
    if text.lstrip()[:7].lower().startswith(("select ", "select\n", "with ")):  # a query pasted in the field: new data
        sys.stdin, args.file = io.StringIO(text), None
        return _add(args)
    everything = screen.proposals(DEFAULT_DB_PATH, replaced=True)
    current = next((p for p in everything if p["id"] == args.id), None)
    data = _data()
    try:
        told = memo.stories(everything[:12], data)
        days = memo.replayed()
        told = memo.known(told, days=days) + [{"to_remember": memo.lessons(told, days=days)}]
        _line({"end": ask.run(text, current, data, _Log(), _page_tracer(), history=told,
                              say=lambda step: _line({"step": step}), allow_untraced=args.allow_untraced)})
    except (ValueError, tracing.UntracedRunError) as err:
        print(f"refused: {err}", file=sys.stderr)
        return 2
    finally:
        data.close()
    return 0


def _add(args) -> int:
    """New data (a file, or a ClickHouse query on stdin) and the first decision on them. Same output as `ask`."""
    import re

    from . import decision as generic
    from . import intake

    _line({"step": "data"})
    tracer = _page_tracer()
    try:
        if args.file:
            path = Path(args.file).resolve()
            source, spec = intake.add({"file": str(path)}, path.name.split(".")[0], tracer=tracer)
        else:
            sql = sys.stdin.read().strip().rstrip(";")
            table = re.search(r"\bfrom\s+[`\"]?([\w.]+)", sql, re.IGNORECASE)
            source, spec = intake.add({"cloud_sql": sql}, table[1].split(".")[-1] if table else "requete", tracer=tracer)
        data = _data()
        try:
            y = generic.series(data, spec["series_sql"])
        finally:
            data.close()
        r = generic.propose(_Log(), spec, tracer, y=y, allow_untraced=args.allow_untraced, say=lambda step: _line({"step": step}))
        _line({"end": {"do": "proposed", "id": r["id"], "data": source["about"]} if r["status"] == "proposed" else
               {"do": "answer", "text": "Les données sont prêtes, mais l'agent n'a pas trouvé de proposition valable. Pose-moi une question."}})
    except (OSError, ValueError, tracing.UntracedRunError) as err:
        _line({"end": {"do": "answer", "text": str(err)[:300] or "Je n'ai pas pu lire ces données."}})
    return 0


def _share(args) -> int:
    """One total, several places: what each part may need. Same output as `ask`."""
    from . import screen, share
    from .store import DEFAULT_DB_PATH

    p = next((p for p in screen.proposals(DEFAULT_DB_PATH, replaced=True) if p["id"] == args.id), None)
    tracer = _page_tracer()
    try:
        tracing.require(tracer, args.allow_untraced)
        with tracer.observe("agent", "share", input={"id": args.id}) as root:
            out = share.split(p or {}, tracer)
            root.update(output={"parts": len(out["parts"])})
        tracer.flush()
        _line({"end": {"do": "share", **out}})
    except (KeyError, ValueError, OSError, tracing.UntracedRunError) as err:
        _line({"end": {"do": "answer", "text": str(err)[:300] if isinstance(err, ValueError) else "Je ne peux pas répartir cette décision."}})
    return 0


def _memo(args) -> int:
    """How each decision was made, what happened, and three lessons."""
    from . import memo, screen
    from .store import DEFAULT_DB_PATH

    everything = screen.proposals(DEFAULT_DB_PATH, replaced=False)
    data = _data()
    try:
        told = memo.stories(everything[:12], data)
    finally:
        data.close()
    days = memo.replayed()
    _line({"stories": told, "replayed": days, "lessons": memo.lessons(told, days=days)})
    return 0


def _propose(args) -> int:
    from . import agent
    from . import decision as generic
    from .store import DEFAULT_DB_PATH, Store, regular_series

    try:
        if args.bundle:  # written by the MCP server: the points, never the agent's SQL
            bundle = json.loads(Path(args.bundle).read_text(encoding="utf-8"))
            spec, y = bundle["spec"], regular_series(bundle["points"]["time"], bundle["points"]["value"])
        elif args.spec or args.note:
            if args.note:  # the same decision again, with what the team knows (the message comes on stdin)
                with Store.brief() as store:
                    spec = generic.validate_spec((store.proposal(args.note) or {}).get("spec", {}))
            else:
                spec = generic.load_spec(args.spec)
            data = _data()
            try:
                y = generic.series(data, spec["series_sql"])
            finally:
                data.close()
        else:  # the original flexible-load agent
            store = Store(DEFAULT_DB_PATH)
            try:
                store.load_series()
                result = agent.propose(store, tracing.from_env(), allow_untraced=args.allow_untraced)
            finally:
                store.close()
        if args.bundle or args.spec or args.note:
            result = generic.propose(_Log(), spec, tracing.from_env(), allow_untraced=args.allow_untraced, y=y,
                                     note=sys.stdin.read().strip() if args.note else "", replaces=args.note or "")
    except (ValueError, tracing.UntracedRunError) as err:
        if type(err).__name__ == "Unchanged":
            print(json.dumps({"status": "unchanged", "reason": str(err)}, ensure_ascii=False))
            return 0
        print(f"refused: {err}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    if result["status"] == "proposed":
        print(f"\nNothing was executed. A human must run: python -m aot review {result['id']}")
    return 0


def _review(action_id: str) -> int:
    if not sys.stdin.isatty():
        print("refused: review needs an interactive terminal", file=sys.stderr)
        return 2
    from . import approval
    from .store import Store

    with Store.brief() as store:
        proposal = store.proposal(action_id)
    if proposal is None:
        print(f"no proposal with id {action_id}", file=sys.stderr)
        return 1
    print(json.dumps({k: v for k, v in proposal.items() if k not in ("chart", "steps")}, indent=2, ensure_ascii=False))
    operator = input("Operator name: ")
    typed = input(f"Type '{approval.confirmation_phrase(action_id)}' to approve, anything else rejects: ")
    with Store.brief() as store:
        verdict = approval.decide(store, action_id, operator, typed)
    print(verdict)
    if verdict == "approved":
        print(f"receipt: receipts/{action_id}/attestation.json")
    return 0


def _ready() -> int:
    """Everything is loaded before the question comes: one line on stdin says what to run, once. The screen keeps one of these."""
    from . import ask, forecast, intake, memo, note, screen  # noqa: F401

    try:
        import langfuse  # noqa: F401

        forecast._load_timestral()
    except Exception:  # the run itself will say what is wrong
        pass
    line = sys.stdin.readline()
    if not line:  # the screen closed
        return 0
    order = json.loads(line)
    if order["args"][0] not in ("ask", "add", "memo", "share"):
        return 2
    sys.stdin, sys.argv = io.StringIO(order["text"]), ["aot", *order["args"]]
    return main()


def main() -> int:
    ap = argparse.ArgumentParser(prog="aot")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("propose", help="run the agent once; writes a proposal, executes nothing")
    p.add_argument("--allow-untraced", action="store_true", help="run even if Langfuse is not configured")
    p.add_argument("--spec", help="a decision spec (TOML or JSON, see aot/decision.py and specs/); "
                   "without it, the original flexible-load agent runs")
    p.add_argument("--note", metavar="ID", help="propose ID again with a message from the team, read on stdin")
    p.add_argument("--bundle", help="JSON with a spec and the series points, written by the MCP server")
    k = sub.add_parser("ask", help="a question, a new decision or what the team knows, read on stdin")
    k.add_argument("id", nargs="?", default="", help="the proposal on the screen")
    k.add_argument("--allow-untraced", action="store_true")
    d = sub.add_parser("add", help="new data and the first decision on them: a file, or a ClickHouse query on stdin")
    d.add_argument("file", nargs="?")
    d.add_argument("--allow-untraced", action="store_true")
    q = sub.add_parser("share", help="one total, several places: how much for each")
    q.add_argument("id")
    q.add_argument("--allow-untraced", action="store_true")
    sub.add_parser("ready", help="wait for one order from the screen, everything loaded")
    sub.add_parser("memo", help="how each decision was made, what happened, and what to remember")
    r = sub.add_parser("review", help="human decision on a proposal (interactive terminal only)")
    r.add_argument("id")
    e = sub.add_parser("execute", help="dry-run an approved action")
    e.add_argument("id")
    sub.add_parser("log", help="print the action log")
    sub.add_parser("sources", help="load the team's data (sources.toml) and show what was read")
    w = sub.add_parser("screen", help="the decision screen, on this machine only (interactive terminal only)")
    w.add_argument("--port", type=int, default=18770)
    args = ap.parse_args()

    if args.cmd == "propose":
        return _propose(args)
    if args.cmd == "ready":
        return _ready()
    if args.cmd in ("ask", "add", "memo", "share"):
        return {"ask": _ask, "add": _add, "memo": _memo, "share": _share}[args.cmd](args)
    if args.cmd == "review":
        return _review(args.id)
    if args.cmd == "screen":
        from . import screen

        return screen.main(args.port)
    from .store import Store

    if args.cmd == "sources":
        from . import sources

        store = Store()
        try:
            report = sources.load(store)
        finally:
            store.close()
        if not report:
            print(f"no source: copy sources.example.toml to {sources.DEFAULT_PATH.name} and fill it in")
        for item in report:
            print(json.dumps(item, ensure_ascii=False))
        return 1 if any("error" in item for item in report) else 0
    with Store.brief() as store:
        if args.cmd == "execute":
            from . import approval

            try:
                print(approval.execute(store, args.id))
            except approval.ApprovalError as err:
                print(f"refused: {err}", file=sys.stderr)
                return 2
        else:
            ev = store.events()
            if ev.empty:
                print("(empty)")
            else:  # the payloads hold whole forecasts: one line per event is enough here
                print(ev[["id", "event", "ts", "actor"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
