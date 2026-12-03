# AGENTS.md

Rules for any coding agent working in this repository (Mistral Vibe, Claude Code, Codex).

- Figures come from tools, never from memory or mental arithmetic: the MCP server
  `aot/mcp_server.py` (`list_series`, `trends`, `forecast`), and answers about trends pass
  through `check_answer` before they are given.
- An agent proposes; a human approves. Approval is typed by a person in their own terminal
  (`uv run python -m aot review <id>`). Never call `approval.decide`, `aot review` or
  `aot execute`, and never edit `aot/approval.py`, `aot/proof.py` or `PREREG.md` unless the
  human asks for it in so many words.
- Before saying a change works: `uv run --frozen pytest -q`, plus
  `uv run python -m aot.backtest --check` if the backtest is touched. Quote the output.
- Never read a `.env` file, never print a key or a password. Secrets live outside the repo
  (`~/.config/...`), and the repo is public.
- Vibe profiles for this project are in `.vibe/agents/`: `aot-operateur` (no shell, no
  writes: forecasts, trends, proposals) and `aot-constructeur` (builds the code).
