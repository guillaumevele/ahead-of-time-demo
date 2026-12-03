"""Command line: python -m aot {propose,review,execute,log,sources}"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import agent, approval, sources, tracing
from . import decision as generic
from .store import DEFAULT_DB_PATH, SERIES, Store, regular_series


def main() -> int:
    ap = argparse.ArgumentParser(prog="aot")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("propose", help="run the agent once; writes a proposal, executes nothing")
    p.add_argument("--allow-untraced", action="store_true", help="run even if Langfuse is not configured")
    p.add_argument("--spec", help="a decision spec (TOML or JSON, see aot/decision.py and specs/); "
                   "without it, the original flexible-load agent runs")
    p.add_argument("--bundle", help="JSON with a spec and the series points, written by the MCP server")
    r = sub.add_parser("review", help="human decision on a proposal (interactive terminal only)")
    r.add_argument("id")
    e = sub.add_parser("execute", help="dry-run an approved action")
    e.add_argument("id")
    sub.add_parser("log", help="print the action log")
    sub.add_parser("sources", help="load the team's data (sources.toml) and show what was read")
    args = ap.parse_args()

    store = Store(DEFAULT_DB_PATH)
    try:
        if args.cmd == "propose":
            try:
                if args.bundle:
                    bundle = json.loads(Path(args.bundle).read_text(encoding="utf-8"))
                    y = regular_series(bundle["points"]["time"], bundle["points"]["value"])
                    result = generic.propose(store, bundle["spec"], tracing.from_env(),
                                             allow_untraced=args.allow_untraced, y=y)
                elif args.spec:
                    spec = generic.load_spec(args.spec)
                    for name in SERIES:
                        store.load_series(name)
                    sources.load(store)
                    result = generic.propose(store, spec, tracing.from_env(), allow_untraced=args.allow_untraced)
                else:
                    store.load_series()
                    result = agent.propose(store, tracing.from_env(), allow_untraced=args.allow_untraced)
            except ValueError as err:
                print(f"refused: {err}", file=sys.stderr)
                return 2
            except tracing.UntracedRunError as err:
                print(f"refused: {err}", file=sys.stderr)
                return 2
            print(json.dumps(result, indent=2))
            if result["status"] == "proposed":
                print(f"\nNothing was executed. A human must run: python -m aot review {result['id']}")
        elif args.cmd == "review":
            if not sys.stdin.isatty():
                print("refused: review needs an interactive terminal", file=sys.stderr)
                return 2
            proposal = store.proposal(args.id)
            if proposal is None:
                print(f"no proposal with id {args.id}", file=sys.stderr)
                return 1
            print(json.dumps(proposal, indent=2))
            operator = input("Operator name: ")
            typed = input(f"Type '{approval.confirmation_phrase(args.id)}' to approve, anything else rejects: ")
            decision = approval.decide(store, args.id, operator, typed)
            print(decision)
            if decision == "approved":
                print(f"receipt: receipts/{args.id}/attestation.json")
        elif args.cmd == "execute":
            try:
                print(approval.execute(store, args.id))
            except approval.ApprovalError as err:
                print(f"refused: {err}", file=sys.stderr)
                return 2
        elif args.cmd == "sources":
            report = sources.load(store)
            if not report:
                print(f"no source: copy sources.example.toml to {sources.DEFAULT_PATH.name} and fill it in")
            for item in report:
                print(json.dumps(item, ensure_ascii=False))
            return 1 if any("error" in item for item in report) else 0
        elif args.cmd == "log":
            ev = store.events()
            print(ev.to_string(index=False) if not ev.empty else "(empty)")
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
