"""Any decision, not only electricity: forecast a series, let Mistral propose, check, record.

A decision is described by a small spec (a TOML file or a dict), so the team can write
the one for its own subject on the day:

    name = "croissants-demain"            # slug, used as the action name
    question = "How many croissants to bake for tomorrow morning?"
    series_sql = "paris_bike"             # a series name, or "SELECT t, v FROM ..." (time, value)
    horizon = 24                           # steps to forecast
    unit = "croissants"
    kind = "quantity"                      # "quantity" | "window" | "threshold"
    action = "bake {value} croissants"     # dry-run text; {value}, {start}, {end}, {act}
    no_action = "leave as is"              # threshold only: what "do not act" means

    # kind = "quantity": how much to prepare over the horizon
    cost_under = 4    # cost of preparing one unit too few ...
    cost_over = 1     # ... against one unit too many: target quantile = 4 / (4 + 1) = 0.8
    aggregate = "sum" # "sum" over the horizon, or "max" (the busiest step)

    # kind = "window": when to run something that lasts `duration` steps
    duration = 4
    objective = "min" # lowest forecast ("min") or highest ("max")

    # kind = "threshold": act or not if the forecast crosses a limit
    threshold = 70000
    above = true      # act if the forecast goes above (false: below)
    level = 0.9       # which quantile must cross it (0.9: act on the plausible high case)

The agent proposes and never executes. Code computes a reference decision from the same
forecast (the rule a careful human would apply), and the proposal records the gap between
the two, so the person who approves sees it. Approval and execution reuse aot.approval.
"""

from __future__ import annotations

import json
import math
import os
import time
import tomllib
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

from . import forecast as F
from . import unseen
from .store import Store, check_select, regular_series, series_sql
from .tracing import Tracer, require

KINDS = ("quantity", "window", "threshold")
MAX_HORIZON = 168
LLM = Callable[[list[dict]], str]


# --- spec ------------------------------------------------------------------


def load_spec(source: str | Path | dict) -> dict:
    """A spec from a TOML file, a JSON file, or a dict; validated."""
    if isinstance(source, dict):
        spec = dict(source)
    else:
        path = Path(source)
        text = path.read_text(encoding="utf-8")
        spec = json.loads(text) if path.suffix == ".json" else tomllib.loads(text)
    return validate_spec(spec)


def validate_spec(spec: dict) -> dict:
    def need(key, kind=str):
        if key not in spec:
            raise ValueError(f"spec: '{key}' is required")
        if not isinstance(spec[key], kind) or (kind is str and not spec[key].strip()):
            raise ValueError(f"spec: '{key}' must be a non-empty {kind.__name__}")
        return spec[key]

    for key in ("name", "question", "series_sql", "unit", "action"):
        need(key)
    if not 1 <= int(need("horizon", int)) <= MAX_HORIZON:
        raise ValueError(f"spec: horizon must be between 1 and {MAX_HORIZON}")
    kind = need("kind")
    if kind not in KINDS:
        raise ValueError(f"spec: kind must be one of {KINDS}")
    if kind == "quantity":
        for key in ("cost_under", "cost_over"):
            if not isinstance(spec.get(key), (int, float)) or spec[key] <= 0:
                raise ValueError(f"spec: '{key}' must be a positive number")
        spec.setdefault("aggregate", "sum")
        if spec["aggregate"] not in ("sum", "max"):
            raise ValueError("spec: aggregate must be 'sum' or 'max'")
    elif kind == "window":
        if not isinstance(spec.get("duration"), int) or not 1 <= spec["duration"] <= spec["horizon"]:
            raise ValueError("spec: duration must be an integer between 1 and the horizon")
        spec.setdefault("objective", "min")
        if spec["objective"] not in ("min", "max"):
            raise ValueError("spec: objective must be 'min' or 'max'")
    else:
        if not isinstance(spec.get("threshold"), (int, float)):
            raise ValueError("spec: threshold must be a number")
        spec.setdefault("above", True)
        spec.setdefault("level", 0.9)
        if not 0 < float(spec["level"]) < 1:
            raise ValueError("spec: level must be between 0 and 1")
    return spec


# --- data and forecast -----------------------------------------------------


def series(store: Store, sql: str) -> pd.Series:
    """The spec's series, by name or by one read-only SELECT (same checks as the MCP server)."""
    full, start = check_select(series_sql(sql)), time.monotonic()
    df = store.session.query(full, "DataFrame")
    ms = round((time.monotonic() - start) * 1000)
    if df.shape[1] < 2:
        raise ValueError("series_sql must return two columns: time, value")
    y = regular_series(df.iloc[:, 0], df.iloc[:, 1])
    y.attrs = {"sql": full, "rows": len(df), "query_ms": ms}
    return y


def chart(y: pd.Series, fc: F.QuantileForecast) -> dict:
    """What the decision screen draws: the recent past and the whole forecast distribution."""
    horizon = len(fc.quantiles)
    step = y.index[1] - y.index[0]
    future = pd.date_range(y.index[-1] + step, periods=horizon, freq=step)
    past = y.iloc[-max(14, min(240, 4 * horizon)):]
    week = max(1, int(round(pd.Timedelta(weeks=1) / step)))
    num = lambda a: [None if not np.isfinite(v) else round(float(v), 3) for v in a]  # noqa: E731
    return {
        "step_seconds": int(step.total_seconds()),
        "past": {"time": [t.isoformat() for t in past.index], "value": num(past)},
        "future": {"time": [t.isoformat() for t in future], "levels": [float(v) for v in fc.levels],
                   "quantiles": [num(row) for row in fc.quantiles]},
        "same_time_last_week": num(F.seasonal_naive(y.to_numpy(), horizon, week)),
    }


def forecast_table(y: pd.Series, horizon: int, levels=(0.1, 0.5, 0.9), extra_level: float | None = None,
                   fc: F.QuantileForecast | None = None) -> pd.DataFrame:
    fc = fc or F.timestral_forecast(y.to_numpy(), horizon)
    step = y.index[1] - y.index[0]
    index = pd.date_range(y.index[-1] + step, periods=horizon, freq=step)
    table = pd.DataFrame({"time_utc": index.strftime("%Y-%m-%dT%H:%MZ")})
    wanted = list(levels) + ([extra_level] if extra_level is not None else [])
    for lv in wanted:
        nearest = float(fc.levels[np.argmin(np.abs(fc.levels - lv))])
        table[f"q{round(nearest * 100):02d}"] = np.round(fc.quantile(nearest), 3)
    return table


def keep_forecast(store, tracer: Tracer, forecast_id: str, spec: dict, y: pd.Series, fc: F.QuantileForecast, stage: str) -> None:
    """Every forecast lands in ClickHouse (aot.forecasts) with when it was made and which model size made it.
    A store that cannot keep forecasts (a test double) is skipped; a busy database is noted in the trace, not fatal."""
    keep = getattr(store, "log_forecast", None)
    if keep is None:
        return
    step = y.index[1] - y.index[0]
    times = pd.date_range(y.index[-1] + step, periods=len(fc.quantiles), freq=step)
    with tracer.observe("tool", "clickhouse.store_forecast", input={"forecast_id": forecast_id, "stage": stage, "table": "aot.forecasts"}) as obs:
        try:
            keep(forecast_id, spec["name"], times, fc.levels, fc.quantiles, stage, F.MODEL_ID, F.MODEL_REVISION)
            obs.update(output={"rows": len(times) * len(fc.levels)})
        except Exception as exc:  # the decision goes on; the trace says the forecast was not kept
            obs.update(output={"not_kept": f"{type(exc).__name__}: {str(exc)[:200]}"})


def _nearest_col(table: pd.DataFrame, level: float) -> str:
    cols = [c for c in table.columns if c.startswith("q")]
    return min(cols, key=lambda c: abs(int(c[1:]) / 100 - level))


# --- the reference decision (code) and the guardrail ------------------------


def critical_level(spec: dict) -> float:
    return spec["cost_under"] / (spec["cost_under"] + spec["cost_over"])


def reference(spec: dict, table: pd.DataFrame) -> dict:
    """What a careful human would decide from the same forecast, computed by code."""
    kind = spec["kind"]
    if kind == "quantity":
        col = _nearest_col(table, critical_level(spec))
        agg = table[col].sum() if spec["aggregate"] == "sum" else table[col].max()
        return {"value": round(float(agg), 3), "quantile": col, "critical_level": round(critical_level(spec), 3),
                "note": "per-step quantiles summed, their spread measured on hidden periods when there are enough (aot/unseen.py)"
                if spec["aggregate"] == "sum" else "busiest step"}
    if kind == "window":
        d = spec["duration"]
        means = table["q50"].rolling(d).mean().shift(-(d - 1))
        i = int(means.idxmin() if spec["objective"] == "min" else means.idxmax())
        return {"start_utc": table.time_utc.iloc[i], "window_mean_q50": round(float(means.iloc[i]), 3)}
    col = _nearest_col(table, float(spec["level"]))
    crossing = table[col] > spec["threshold"] if spec["above"] else table[col] < spec["threshold"]
    first = table.time_utc[crossing].iloc[0] if crossing.any() else None
    return {"act": bool(crossing.any()), "quantile": col, "first_crossing_utc": first}


def check_proposal(raw: str, spec: dict, table: pd.DataFrame) -> tuple[dict | None, str | None]:
    """Guardrail. Returns (proposal, None) or (None, reason). Never trusts the model's numbers."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        return None, f"not JSON: {e}"
    if not isinstance(data, dict):
        return None, "not a JSON object"
    if data.get("confidence") not in ("low", "medium", "high"):
        return None, "confidence must be low, medium or high"
    ref = reference(spec, table)
    kind = spec["kind"]
    out = {"rationale": str(data.get("rationale", ""))[:600], "confidence": data["confidence"], "reference": ref}
    if kind == "quantity":
        v = data.get("value")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
            return None, "value must be a non-negative number"
        ceiling = 10 * max(1.0, float(table[[c for c in table.columns if c.startswith("q")]].to_numpy().max()) * len(table))
        if v > ceiling:
            return None, "value is out of any plausible range for this forecast"
        out |= {"value": round(float(v), 3), "gap_vs_reference": round(float(v) - ref["value"], 3)}
        decided = f"{out['value']:g} {spec['unit']}"
    elif kind == "window":
        try:
            start = pd.Timestamp(data.get("start_utc"))
            start = start.tz_localize("UTC") if start.tzinfo is None else start.tz_convert("UTC")
        except (ValueError, TypeError):
            return None, "start_utc is not a timestamp"
        key = start.strftime("%Y-%m-%dT%H:%MZ")
        times = list(table.time_utc)
        if key not in times:
            return None, "start_utc is outside the forecast horizon"
        i = times.index(key)
        if i + spec["duration"] > len(times):
            return None, "the window does not fit inside the forecast horizon"
        step = pd.Timestamp(times[1]) - pd.Timestamp(times[0]) if len(times) > 1 else pd.Timedelta(hours=1)
        end = (start + step * spec["duration"]).strftime("%Y-%m-%dT%H:%MZ")
        mean = float(table["q50"].iloc[i : i + spec["duration"]].mean())
        out |= {"start_utc": key, "end_utc": end, "window_mean_q50": round(mean, 3),
                "gap_vs_reference": round(mean - ref["window_mean_q50"], 3)}
        decided = f"{key} -> {end}"
    else:
        if not isinstance(data.get("act"), bool):
            return None, "act must be true or false"
        out |= {"act": data["act"], "agrees_with_reference": data["act"] == ref["act"]}
        decided = "act" if data["act"] else "do not act"
    value = out.get("value")
    fill = {"value": f"{value:g}" if value is not None else None,
            "start": out.get("start_utc") or table.time_utc.iloc[0],  # a quantity covers the whole horizon
            "end": out.get("end_utc") or table.time_utc.iloc[-1], "act": out.get("act")}
    # Plain token replacement, not str.format: the template may come from an agent.
    # Deciding not to act is a decision too: it must not read like the action itself.
    action_text = spec.get("no_action", "ne rien faire") if out.get("act") is False else spec["action"]
    for key, val in fill.items():
        action_text = action_text.replace("{" + key + "}", str(val))
    out |= {
        "decision": decided,
        "action_text": action_text,
        "target": f"{spec['name']}: {action_text}",
        "dry_run": f"DRY RUN - would {action_text}. Nothing was sent.",
        "subject": spec["question"],
        "reference_check": f"reference={json.dumps(ref, sort_keys=True)} gap={out.get('gap_vs_reference', out.get('agrees_with_reference'))}",
    }
    return out, None


# --- the agent run ---------------------------------------------------------

SYSTEM = (
    "You advise one human who must make a single decision. You receive the question, the unit, "
    "and a probabilistic forecast of the series (quantiles per step). Propose ONE decision. You "
    "cannot execute anything: the human reviews your proposal and approves it or not. Mention the "
    "uncertainty. Write the rationale in the language of the question, for someone who does not know statistics: plain words, "
    "what it protects from, no 'quantile', no 'q75', no formula. Answer with a single JSON "
    "object, nothing else."
)

ANSWER_FORMAT = {
    "quantity": '{"value": <number of {unit} to prepare over the horizon>, "rationale": "<two sentences at most>", "confidence": "low|medium|high"}',
    "window": '{"start_utc": "<one of the listed times>", "rationale": "<two sentences at most>", "confidence": "low|medium|high"}',
    "threshold": '{"act": true|false, "rationale": "<two sentences at most>", "confidence": "low|medium|high"}',
}


def _brief(spec: dict) -> str:
    kind = spec["kind"]
    lines = [f"Question: {spec['question']}", f"Unit: {spec['unit']}", f"Horizon: {spec['horizon']} steps"]
    if kind == "quantity":
        lines.append(
            f"Costs: one {spec['unit']} too few costs {spec['cost_under']}, one too many costs {spec['cost_over']}. "
            f"Total over the horizon: {spec['aggregate']}."
        )
    elif kind == "window":
        lines.append(f"Choose when to start something that lasts {spec['duration']} steps, at the "
                     f"{'lowest' if spec['objective'] == 'min' else 'highest'} forecast.")
    else:
        lines.append(f"Act if the forecast goes {'above' if spec['above'] else 'below'} {spec['threshold']} {spec['unit']}.")
    lines.append("Answer format: " + ANSWER_FORMAT[kind].replace("{unit}", spec["unit"]))
    return "\n".join(lines)


def default_llm(messages: list[dict]) -> str:
    from .critic import mistral_review  # one Mistral call, JSON mode, low reasoning effort

    return mistral_review(messages)


def propose(store: Store, spec: dict, tracer: Tracer, llm: LLM | None = None, allow_untraced: bool = False,
            y: pd.Series | None = None, note: str = "", replaces: str = "",
            reader: LLM | None = None, say: Callable[[str], None] = lambda step: None) -> dict:
    """One agent run for any decision. Writes a proposal; never executes it. `y` is the series when the
    caller already read it (the MCP server does); otherwise the spec's SQL runs on this store. `note` is a
    message from the team that may correct the forecast (aot/note.py); note.Unchanged is raised if it does not.
    `reader` reads that message (a faster model is enough), `say` hears each step."""
    spec = validate_spec(dict(spec))
    require(tracer, allow_untraced)
    llm = llm or default_llm
    action_id = uuid.uuid4().hex[:8]
    with tracer.observe("agent", f"decide:{spec['name']}", input={"action_id": action_id, "spec": spec}) as root:
        with tracer.observe("tool", "clickhouse.series", input={"sql": spec["series_sql"]}) as obs:
            y = series(store, spec["series_sql"]) if y is None else y
            obs.update(output=dict(y.attrs) | {"points": len(y), "first": str(y.index[0]), "last": str(y.index[-1]),
                                                "sample": [[str(t), round(float(v), 1)] for t, v in y.iloc[-5:].items()]})
        extra = critical_level(spec) if spec["kind"] == "quantity" else spec.get("level") if spec["kind"] == "threshold" else None
        say("forecast")
        with tracer.observe("tool", "timestral.forecast", input={"model": F.MODEL_ID, "horizon": spec["horizon"]}) as obs:
            fc = F.timestral_forecast(y.to_numpy(), spec["horizon"])
            table = forecast_table(y, spec["horizon"], extra_level=extra, fc=fc)
            obs.update(output=table.to_dict("records"))
        keep_forecast(store, tracer, action_id, spec, y, fc, "timestral")
        with tracer.observe("tool", "backtest", input={"horizon": spec["horizon"]}) as obs:
            whole = spec["kind"] == "quantity" and spec["aggregate"] == "sum"
            tested = unseen.score(y, spec["horizon"], costs=(spec["cost_under"], spec["cost_over"]) if whole else None)  # same data, hidden periods
            obs.update(output=tested)
        if tested and "spread" in tested:  # the hours are not all high together: measured on the hidden periods
            mid = fc.median[:, None]
            fc = replace(fc, quantiles=mid + tested["spread"] * (fc.quantiles - mid))
            table = forecast_table(y, spec["horizon"], extra_level=extra, fc=fc)
        if spec["kind"] == "quantity":
            with tracer.observe("tool", "cost.level", input={k: spec[k] for k in ("cost_under", "cost_over")}) as obs:
                obs.update(output={"level": extra, "value": reference(spec, table).get("value")})
        context, told = None, ""
        if note:
            from . import note as N

            with tracer.observe("tool", "team.note", input={"note": note}) as obs:
                before = reference(spec, table)
                try:
                    fc, context = N.apply(note, y, fc, reader or llm, say=say)
                except N.Unchanged as why:
                    obs.update(output={"unchanged": str(why)})
                    raise
                table = forecast_table(y, spec["horizon"], extra_level=extra, fc=fc)
                context |= {"before": before, "replaces": replaces}
                obs.update(output=context)
            told = (f"\n\nThe team reported: \"{context['quote']}\" ({context['kind']}, {context['date']}). The forecast below already "
                    f"includes its measured effect (x{context['factor']} over {len(context['past'])} comparable days): do not apply it again.")
        keep_forecast(store, tracer, action_id, spec, y, fc, "final")
        messages = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": _brief(spec) + told + "\n\nForecast:\n" + table.to_csv(index=False)},
        ]
        say("decide")
        with tracer.observe("generation", "mistral.chat", input=messages) as gen:
            try:
                raw, failure = llm(messages), None
            except Exception as exc:  # a failed call is an invalid proposal, not a crash
                raw, failure = "", f"model call failed: {type(exc).__name__}: {str(exc)[:200]}"
            gen.update(output=raw or failure)
        with tracer.observe("guardrail", "check-proposal", input=raw) as obs:
            proposal, reason = (None, failure) if failure else check_proposal(raw, spec, table)
            obs.update(output=proposal or {"rejected": reason})
        trace_id = tracer.trace_id()
        if proposal is None:
            store.log_event(action_id, "invalid", "guardrail", {"reason": reason, "raw": raw[:600], "trace_id": trace_id})
            result = {"id": action_id, "status": "invalid", "reason": reason}
        else:
            proposal |= {"llm_model": os.environ.get("MISTRAL_MODEL", "mistral-large-4"), "action": spec["name"], "kind": spec["kind"], "spec": spec,
                         "forecast_model": F.MODEL_ID, "trace_id": trace_id, "chart": chart(y, fc), "tested": tested, "trace_url": tracer.url(trace_id),
                         "steps": tracer.steps}
            if context:
                proposal["context"] = context
            elif replaces:
                proposal["replaces"] = replaces  # the same decision, with another cost
            store.log_event(action_id, "proposed", "agent:mistral", proposal)
            tracer.steps = []  # the next run starts from nothing
            result = {"id": action_id, "status": "proposed", **{k: v for k, v in proposal.items() if k not in ("spec", "chart", "steps")}}
        root.update(output=result)
        if tested:
            tracer.score(trace_id, "backtest_gain", tested["gain"], f"error against copying the week before, {tested['periods']} hidden periods")
    tracer.flush()
    return result | {"traced": tracer.enabled}
