# ahead-of-time-demo

[![ci](https://github.com/guillaumevele/ahead-of-time-demo/actions/workflows/ci.yml/badge.svg)](https://github.com/guillaumevele/ahead-of-time-demo/actions/workflows/ci.yml)

A small forecast-then-prescribe loop on the stack of the Mistral x ClickHouse "Ahead of
Time" hackathon, built before the event to learn where it breaks:

1. two public time series are loaded into **ClickHouse**;
2. **Timestral** (Mistral's open-weight time series model) forecasts the next 24 hours on CPU;
3. **Mistral Large** reads the forecast and proposes one action. It cannot execute it: a
   named human must approve, a deterministic gate must agree, and even then the
   "execution" is a dry run;
4. each agent run is instrumented with the **Langfuse** SDK;
5. a **preregistered backtest** scores Timestral against seasonal-naive baselines on hours
   the model cannot have seen.

Everything here was prepared before the event, over several days. Read
[What was not run / known limits](#what-was-not-run--known-limits) before trusting anything here.

## Start here

```bash
git clone https://github.com/guillaumevele/ahead-of-time-demo.git && cd ahead-of-time-demo
uv sync                                    # installs everything (https://docs.astral.sh/uv/)
export MISTRAL_API_KEY=...                 # your own key; Langfuse keys too, see .env.example
uv run python scripts/demo.py              # the invented bakeries and a first decision (two minutes)
uv run python -m aot screen                # opens the decision screen at http://127.0.0.1:18770
```

The screen prints a 6-digit code in the terminal: it is the only way to say yes. The page is in
French; `AOT_LANG=en` in front of the last command shows it in English. Timestral's weights
(837 MB) download on the first forecast.

## Built on the day (5 December)

Everything else in this repository was prepared before the event.

- **Every forecast lands in ClickHouse** (rule 2). `aot.forecasts` keeps one row per future step and
  quantile level, with `made_at`, the model, its size (`123M`) and its weights revision. Each decision
  stores two forecasts under its id: `timestral`, the model's own output, and `final`, what the agent
  was shown after the backtest's spread and the team's message. Both writes are steps of the Langfuse
  trace (`clickhouse.store_forecast`).

```sql
SELECT forecast_id, stage, model_size, min(made_at), countDistinct(step) AS steps
FROM aot.forecasts GROUP BY forecast_id, stage, model_size
```

## Backtest

```bash
uv sync
uv run python -m aot.backtest
```

Output of that command on 2026-11-19 (Apple M-series laptop, CPU):

```text
model     : mistralai/Timestral-123M @ 5a147287addd  (timestral 1.0.0, torch 2.15.0, chdb 4.5.1, CPU)
protocol  : PREREG.md - daily origins 2026-10-16 -> 2026-11-18 at 00:00 UTC, horizon 24 h
bootstrap : paired over windows, 10000 resamples, seed 20261119

Series A - French national electricity load (MW), replication
  data: data/eco2mix_national_tr_snapshot.csv  sha256=fcf9d14fd925010f...  7580 rows -> 1896 hourly points (1 missing, kept as NaN)
  34 windows, 815 scored hours

  forecaster                      MAE    MASE      WQL   per-window MAE q1 / median / q3
  Timestral-123M (median)      1213.9   0.722   0.0168   680.0 / 1051.2 / 1568.5
  seasonal naive, 168 h        3939.8   2.350   0.0770   1699.0 / 3064.9 / 6073.1
  seasonal naive, 24 h         2831.9   1.675   0.0553   1156.9 / 2389.2 / 3900.8

  relative MAE vs seasonal naive, 168 h : 0.308  95% CI [0.235, 0.398]  (lower MAE in 31/34 windows)
  relative MAE vs seasonal naive, 24 h  : 0.429  95% CI [0.345, 0.528]  (lower MAE in 30/34 windows)
  preregistered verdict: Timestral better
  q10-q90 interval covers 75.1% of scored hours (nominal 80%)

Series B - Paris bike counter, Sebastopol S-N (bikes/h), confirmatory
  data: data/paris_bike_sebastopol_sn_snapshot.csv  sha256=f863290857115aec...  1822 rows -> 1896 hourly points (74 missing, kept as NaN)
  34 windows, 790 scored hours

  forecaster                      MAE    MASE      WQL   per-window MAE q1 / median / q3
  Timestral-123M (median)        72.0   0.895   0.1308   41.2 / 52.2 / 79.3
  seasonal naive, 168 h         101.6   1.252   0.2575   47.3 / 96.9 / 137.5
  seasonal naive, 24 h          114.0   1.404   0.2889   54.2 / 100.4 / 158.7

  relative MAE vs seasonal naive, 168 h : 0.708  95% CI [0.579, 0.840]  (lower MAE in 25/34 windows)
  relative MAE vs seasonal naive, 24 h  : 0.631  95% CI [0.514, 0.762]  (lower MAE in 26/34 windows)
  preregistered verdict: Timestral better
  q10-q90 interval covers 81.6% of scored hours (nominal 80%)
```

The same figures are stored in `results/backtest.json`. A test fails if this block and that
file drift apart, and `uv run python -m aot.backtest --check` reruns everything and compares
with the recorded values (1% tolerance, for float differences across CPUs).

### What was fixed in advance

The protocol is in [`PREREG.md`](PREREG.md). The order of the commits is the point:

| Commit | Content |
|---|---|
| `b9010c3` | `PREREG.md` and the two frozen data files, nothing else |
| `0919148` | the analysis code, no result |
| `43b4f66` | the recorded run |

Fixed in `b9010c3`: the series and how the second one was chosen, the 34 daily origins, the
model revision, the baselines, the primary metric (relative MAE), its interval (paired
bootstrap over windows, 10,000 resamples, seed fixed) and the rule that turns the interval
into a verdict.

Two things that table does not show, and that matter:

- **Series A is a replication, not a blind test.** It had already been run once, in commit
  `75f8e89`, before the preregistration existed, and its point results were known. Only
  series B was untouched. `PREREG.md` says so in its first section.
- **The first attempt at the preregistered run crashed** before producing any forecast (a
  type error in the hourly grid query). It was fixed and the run was then done once. A
  second run was made only to check that the output is identical.

### How to read the table

- **Unseen data.** The Timestral-123M weights were committed to Hugging Face on
  2026-10-15 15:22 UTC. Every scored hour is dated 2026-10-16 or later. The context given to
  the model does include earlier public data, as any forecast input would.
- **Relative MAE** is Timestral's total absolute error divided by the baseline's. Below 1,
  Timestral is more accurate. The interval comes from resampling whole days.
- **MASE** divides the absolute error by the in-context error of the weekly seasonal-naive
  forecast. For series A the weekly baseline scores above 2 out of sample because the test
  period is the start of the heating season: load rises week after week, which a "same hour
  last week" rule cannot follow. That makes series A an easy win; series B, where the weekly
  baseline is a fair opponent, is the more informative row.
- **WQL** is the weighted quantile loss over Timestral's 21 quantiles. For a baseline that
  gives a single value it reduces to total absolute error over total load.

## Any data, in one gesture

Drop a file on the decision screen (csv, tsv, parquet, json), or paste a ClickHouse query in its field. Code finds
the column of time and the numbers that can be forecast; a fast model picks one of them and says what it counts; the
agent proposes a first decision. Measured on 2026-12-04, with a French sales export it had never seen: 18 seconds.

Every proposal carries its own test: up to 12 past periods, hidden from the forecast, against the simplest rule (copy
the week before). The page says when the rule wins. `unseen` is true when all of them are later than the publication
of the model. This is not the preregistered study above.

Ask for a part of the data ("And for Paris?"): the column and the value must exist. The person's answer and the result
of the test are written as scores on the agent's trace in Langfuse (`human_decision`, `backtest_gain`).
The **Why** tab shows every step of the agent as it happens, then keeps them with the proposal in ClickHouse: the
query and its rows, the forecast, the hidden test, the cost of a mistake, what the team said, the model's answer, and
the check by code. A person says yes by holding a button (or with Face ID, an authenticator app, or the terminal's code).

Timestral can also take known future events as covariates. `scripts/compare_covariates.py` compares that with the
correction measured on past days: on the six replayed holidays, the mean error is 1,266 bikes a day with the covariate
and 1,292 with the correction (1,972 with neither). Six days do not separate them; the correction is kept because the
page can show where it comes from.

The page speaks French; `AOT_LANG=en uv run python -m aot screen` shows it in English.

```bash
uv run python -m aot add my-export.csv       # the same from a terminal
uv run python -m aot.unseen paris_bike 24    # the test alone, on any series
```

## The agent and the approval gate

```bash
npm ci                                 # installs the pinned agent-proof-kit CLI
export MISTRAL_API_KEY=...             # see .env.example
uv run python -m aot propose           # one agent run: writes a proposal, executes nothing
uv run python -m aot review <id>       # a human types "approve <id>" in a terminal, or rejects
uv run python -m aot execute <id>      # refused unless approved; prints a dry-run line
uv run python -m aot log               # append-only action log, stored in ClickHouse
```

The toy decision: an operator has one flexible load that must run for 4 consecutive hours
in the next 24. The agent proposes the start hour with the lowest forecast national demand.

What stands between the model and the world:

- the agent has no tools. It returns JSON, which a guardrail validates (known hour, window
  inside the horizon). An invalid answer is logged as `invalid` and can never be approved;
- the guardrail also computes the deterministic best window and records how far the agent's
  choice is from it, so the reviewer sees the gap;
- `review` refuses to run without an interactive terminal, asks for an operator name, and
  approves only on the exact phrase `approve <id>`. Anything else is a rejection;
- an approval writes a receipt in `receipts/<id>/`: the run exported in the
  [agent-proof-kit](https://github.com/guillaumevele/agent-proof-kit) format, its proof
  bundle and attestation (`agent-proof bundle`, `sign-bundle`), and a hash binding the
  bundle to the run document. With `AOT_SIGNING_KEY` set to an RSA private key the
  attestation is signed; without it, it is a digest only;
- `execute` needs two independent checks to agree. The latest event in the log must be
  `approved`, **and** `agent-proof verify` must pass on the state that execution would
  create. Under `policies/aot-policy.json` a `write` action completed without a recorded
  human approval is a critical finding. If the CLI is missing, `execute` refuses;
- when `execute` does run, it prints what it would do and logs `executed_dry_run`. There is
  no code in this repository that acts on an external system.

The tests that prove the gate (`tests/test_pipeline.py`):

| Test | What it shows |
|---|---|
| `test_nothing_executes_without_human_approval` | pending and rejected proposals cannot be executed |
| `test_agent_proof_gate_fails_an_unapproved_execution_and_passes_an_approved_one` | same run document: FAIL without approval, PASS with it |
| `test_gate_refuses_an_approval_not_recorded_by_a_human` | an `approved` event appended by the agent passes the status check and is stopped by the gate |
| `test_gate_fails_closed_without_the_cli` | no gate binary, no execution |
| `test_tampered_receipt_is_detected` | changing the approver or the gate's conclusion invalidates the receipt |

Each of the two checks in `execute` was also removed in turn to confirm that tests go red
without it (results under "Run on 2026-11-19" below).

This is a process guard, not a security boundary. Anyone who can write to the database can
append a forged `human:` approval, and an unsigned receipt proves integrity, not identity.

## Tracing

`propose` wraps the run in Langfuse observations: one `agent` root, two `tool` spans
(ClickHouse read, Timestral forecast), one `generation` (Mistral Large, with token usage),
one `guardrail`. The trace id is stored with the proposal. If the Langfuse keys are missing,
`propose` refuses to run unless `--allow-untraced` is passed.

One real run was traced to Langfuse Cloud (EU) on 2026-11-19, then read back through the
Langfuse API. The five observations, as returned by `GET /api/public/v2/observations`:

| Type | Name | Parent | Duration (s) |
|---|---|---|---|
| AGENT | `prescribe-flexible-load` | (root) | 255.7 |
| TOOL | `clickhouse.hourly_load` | `prescribe-flexible-load` | 0.5 |
| TOOL | `timestral.forecast` | `prescribe-flexible-load` | 35.0 |
| GENERATION | `mistral.chat` (`mistral-large-4`, 686 tokens in, 3694 out) | `prescribe-flexible-load` | 218.2 |
| GUARDRAIL | `validate-proposal` | `prescribe-flexible-load` | 0.2 |

The full export, with inputs and outputs, is in
[`docs/langfuse-trace.json`](docs/langfuse-trace.json), produced by
`scripts/export_trace.py <trace_id>`. The script drops the project id, the observation ids
and the SDK metadata; nothing else was edited. The durations are those of a laptop that was
heavily loaded by unrelated work at the time, and say nothing about the stack.

## MCP server: forecasts and trends as agent tools

Prepared on 2026-12-03, before the event. `aot/mcp_server.py` exposes five tools to any
MCP client (Mistral Vibe, LibreChat, Claude Code). Each tool takes a series name ("paris_bike") or
a SELECT of time and value:

| tool | what it returns |
|---|---|
| `list_series` | the series in `aot.raw`, their range, and a ready-to-use hourly query |
| `trends(sql, period=None)` | slopes of the trend over 7 and 28 days, week-over-week change, strength and peak of the daily cycle (one day by default, whatever the step), anomalies; each figure with its window |
| `forecast(sql, horizon=24, season=None)` | Timestral q10 / q50 / q90 per step, and the seasonal-naive baseline to beat (one week by default) |
| `propose_action(spec)` | records one proposal for a human: a quantity, a window or a threshold decision, described by a small spec (see below). It cannot approve or execute |
| `check_answer(answer, sql)` | the critic: recomputes the trends from `sql`, checks that every number, hour and date of the answer exists, and that none is mislabelled (an anomaly called the peak, a falling slope called a rise); Mistral adds notes on meaning if `MISTRAL_API_KEY` is set. Trend answers only, not forecast answers yet |

The tools take SQL, never numbers copied by a model: the server fetches the data, every figure
is computed in code (the STL decomposition and the Tukey outlier test run inside ClickHouse,
`seriesDecomposeSTL` and `seriesOutliersDetectTukey`), and the model only explains them.
Anomalies are searched in the STL residual, so the normal daily peak is never flagged.

The chDB session is set to `readonly = 1` once the data is loaded. Checked on 2026-12-03: a
query can then neither write nor read the disk through `file()`, and cannot lift the setting.

```bash
uv run python -m aot.mcp_server                       # stdio
uv run python -m aot.mcp_server --http --port 18765   # streamable HTTP, for a hosted client (checked 03/12)
claude mcp add timestral -- uv run --directory "$PWD" python -m aot.mcp_server
```

`tests/test_trends.py` checks the figures on synthetic series with a known answer (a ramp, a
daily peak at a set hour, an injected spike, quarter-hourly data); `tests/test_critic.py` starts
from Vibe's real answer of 2026-12-03 ("Le pic horaire atteint 61 760 MW", an anomaly called the
peak); `tests/test_mcp_server.py` starts the server and calls it through the stdio protocol.
The critic is advice the agent chooses to follow: only a pipeline that applies `check_answer` to
the final text makes it a guarantee, as for the human approval. Not tested: a LibreChat instance.

## Any decision, not only electricity

`aot/decision.py` turns a forecast into one decision that a human approves. The decision is a small
spec (`specs/*.toml`), so a team can write the one for its own subject in a minute:

| kind | question it answers | reference computed by code |
|---|---|---|
| `quantity` | how much to prepare | the forecast quantile at cost of too few / (too few + too many) |
| `window` | when to run something | the lowest (or highest) block of the median forecast |
| `threshold` | act or not | whether the chosen quantile crosses the limit |

```bash
uv run python -m aot propose --spec specs/velo-renfort.toml   # Mistral proposes; nothing executes
uv run python -m aot review <id>                              # a human types "approve <id>" in a terminal
uv run python -m aot execute <id>                             # dry run only
```

The proposal records the gap with the reference, so the person approving sees it. Run for real on
2026-12-03 with Mistral Large 4 on the three examples, then from Mistral Vibe through
`propose_action` (76 s, recorded and waiting for a human).

## The decision screen

```bash
uv run python -m aot screen     # prints a 6-digit code, serves http://127.0.0.1:18770
```

The proposal is drawn as a thousand possible futures against one limit. Grab the limit (mouse, or
arrow keys) to see how many futures fall on each side; exploring never changes what is approved.
Saying yes or no takes the 6-digit code, which is only printed in that terminal and changes after
every decision. A yes runs the same dry run as `aot execute`, with the same receipt. Five wrong codes lock the
screen until it is restarted.

The field at the bottom talks to the agent, which can answer or propose, never approve:

- a question about the decision ("why 8,850?"): the reply may only use figures computed by code. A figure
  from nowhere is refused;
- another decision ("when should I run a 4-hour machine?"): a new proposal, on any loaded series;
- what the team knows ("tomorrow is a public holiday"): see the next section.

The Mémo tab tells how each decision was made (forecast, team's message, comparable days, the person's
answer) and what happened next, once the person has answered. Three lessons are computed from it, and the agent
can be asked about them.
Two styles, one button: a plain one by default, and a graphic one. Ronron, the cat, is a nod to
Mistral's cat, drawn for this project.

Each future keeps the same level of luck from start to end, the assumption behind the reference
rule, and is clamped at the outermost forecast levels (the small spikes at both ends of the pile).
Proposals made before charts were stored are not listed. The page has no dependency and loads
nothing from the network.

## What the team knows and the numbers do not

A forecast only knows the past of its own series. On the decision screen, a person can write a
message ("tomorrow is a public holiday") and the agent proposes again:

- Mistral only says which known kind of event the message announces, on which day, and quotes it.
  It gives no figure;
- code checks that the quote is in the message and that the day is one of the forecast days;
- code measures what such days did before (counted over forecast, each seen from the day before)
  and corrects the forecast of that day by the median. Fewer than 3 comparable days: no correction.

Past events are in `data/events.csv`. The corrected proposal replaces the first one on the screen,
and still needs a person's yes.

```bash
uv run python -m aot propose --spec specs/velo-jour-ferie.toml   # then write a message on the screen
uv run python -m aot.note                                        # replays every public holiday
```

Run on 2026-12-04 on the Sebastopol bike counter, weekday public holidays with at least 3 earlier
ones: the mean absolute error falls from 1972 to 1292 bikes a day, over **6 days only**. The corrected
forecast is closer on 3 of the 6: it avoids the large misses more than it wins every day. The example
of 1 May was chosen because it works (11,523 proposed without the message, 8,850 with it, 7,867 counted).

## Your own data

Copy `sources.example.toml` to `sources.toml` (git-ignored), describe each series (a file from the
kit, or a read-only ClickHouse Cloud query), and check it:

```bash
uv run python -m aot sources     # what was read, how many steps, or the exact error
```

Each source becomes one series of `aot.raw` before the server locks the database read-only, so
trends, forecasts, the critic and proposals work on it by name. French CSV files (`;`, decimal comma,
`dd/mm/yyyy`) are recognised, and ambiguous dates are asked about instead of guessed. Cloud queries are
sent with `readonly = 1`: on 2026-12-03 ClickHouse Cloud refused `CREATE TABLE` and refused to lift the
setting. Checked the same evening with Mistral Vibe on a made-up French bakery file: trend, best day and
a proposal for the next 7 days, in 2 min 58 s.

## What was not run / known limits

Not run:

- **The trace was checked through the API, not in the Langfuse interface.** No screenshot
  is shown, and nobody looked at how the run renders in the UI. Only one run was traced;
  the first real run, earlier the same day, was made with `--allow-untraced`.
- **No human has approved a proposal through the CLI.** The two real proposals are still
  pending. The approve, reject, receipt and dry-run paths are covered by tests that call the
  same functions; the interactive prompt itself was not used.
- ClickHouse runs embedded through chDB (ClickHouse engine 26.11 in-process). Nothing was
  tested against a ClickHouse server or ClickHouse Cloud.
- Only the 123M checkpoint was run, not the 209M one.
- The agent produced two proposals, from the same forecast. There is no evaluation of how often Mistral Large picks a
  good window, and no prompt iteration.

Known limits of the backtest:

- two series, 34 days each, one horizon. Nothing general about Timestral follows;
- the baselines are simple. RTE publishes its own day-ahead forecast for series A; it is
  certainly a stronger reference and it is not compared;
- daily windows are not independent, so the bootstrap intervals are probably too narrow;
- the period includes the end of daylight saving time, school holidays and two public
  holidays, and no forecaster receives calendar information;
- series B is one sensor with 74 missing hours; outages look like demand changes;
- real-time eCO2mix values are provisional and may be revised by RTE;
- the q10-q90 interval covers 75.1% of hours on series A, a little narrow;
- the commits above were all made locally on 2026-11-19 and pushed together afterwards.
  Their order rests on git history written by the author; no third party timestamped
  `PREREG.md` before the results existed.

Run on 2026-11-19, on one laptop:

- the backtest above, twice, from the CSV files through ClickHouse and the real
  Timestral-123M weights (SHA-256 of `model.safetensors` checked against the Hugging Face
  LFS id);
- one successful agent run against the Mistral API (`mistral-large-4`), with
  `--allow-untraced`. It proposed 2026-11-19 01:00 to 05:00 UTC with "high" confidence, the
  same window as the deterministic reference. Two earlier attempts failed on bugs in this
  code (a sampling parameter the API rejected, then chunked message content) and wrote nothing;
- on that pending proposal: `execute` refused, `review` without a terminal refused, and
  `propose` without Langfuse keys or `--allow-untraced` refused;
- a second agent run, without `--allow-untraced`, traced to Langfuse Cloud (trace
  `9b284fe8310969eb1180151e81f6975a`, see [Tracing](#tracing)). Same proposed window. The
  trace content was searched for names, paths, e-mail addresses and host identifiers before
  export: none found;
- the test suite (`uv run pytest`): 21 tests, no network, Timestral and Mistral
  replaced by stubs, agent-proof-kit called for real;
- after publication, the CI workflow ran once on GitHub (ubuntu-latest, x86-64): 21 tests
  passed and the backtest replay printed the same relative MAE figures and intervals as
  above, within the 1% tolerance of `--check`
  ([run 44529363665](https://github.com/guillaumevele/ahead-of-time-demo/actions/runs/44529363665));
- two mutation checks on `execute`: with the `agent-proof` gate call removed, 2 tests go
  red; with the status check removed, 1 test goes red. The first time the status check was
  removed, no test failed: the gate caught every case except a second execution of an
  already executed action, which had no test. That test was added.

## Built on earlier work

- [agent-proof-kit](https://github.com/guillaumevele/agent-proof-kit) 0.7.0 is a runtime
  dependency (pinned in `package.json`): it is the gate and it produces the receipts. Its
  bytefence write firewall and its agent hooks are not used here.
- The preregistration discipline (protocol committed before the data it could be tuned on,
  seeded bootstrap, amendments instead of edits, limits stated first) follows
  [unsourced-precision](https://github.com/guillaumevele/unsourced-precision). That
  project also anchors its commits with OpenTimestamps; this one does not.

## Layout

```text
PREREG.md             backtest protocol, committed before the analysis
aot/store.py          ClickHouse tables: raw (series), action_log (append-only)
aot/forecast.py       Timestral wrapper, seasonal-naive baseline
aot/metrics.py        MAE, MASE scale, weighted quantile loss, coverage
aot/backtest.py       rolling-origin backtest, bootstrap, --check
aot/agent.py          Mistral Large prompt, guardrail, proposal
aot/approval.py       human decision, gated dry-run execution
aot/screen.py         decision screen server (aot/web/ is the page)
aot/proof.py          agent-proof-kit gate and receipts
aot/tracing.py        Langfuse wrapper, refusal of untraced runs
policies/             gate policy (derived from agent-proof-kit's high-stakes policy)
tests/                fast tests with stubs
```

## Licences and credits

- Code: MIT (see `LICENSE`).
- Series A: RTE, eCO2mix, Licence Ouverte v2.0. Series B: Ville de Paris, ODbL v1.0.
  See `data/README.md`.
- Timestral weights: Mistral AI, Modified MIT License (not usable by companies above
  $20M monthly revenue without a commercial licence; read the model card). The weights are
  downloaded from Hugging Face at first run and are not part of this repository.
