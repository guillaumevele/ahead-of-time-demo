"""Langfuse tracing. An agent run without a tracer is refused unless explicitly allowed."""

from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from typing import Callable


class UntracedRunError(RuntimeError):
    pass


def short(v, most: int = 6000):
    """What a person can read of a step: long texts and long lists are cut."""
    if isinstance(v, str):
        return v if len(v) <= most else v[:most] + " [...]"
    if isinstance(v, dict):
        return {str(k): short(x, most) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [short(x, most) for x in v[:60]]
    return v if v is None or isinstance(v, (bool, int, float)) else str(v)


class _Observation:
    """Passes everything on to Langfuse, and keeps the same for the page."""

    def __init__(self, step: dict, real=None):
        self.step, self.real = step, real

    def update(self, **kw):
        if "output" in kw:
            self.step["output"] = short(kw["output"])
        if self.real is not None:
            self.real.update(**kw)


class Tracer:
    """Thin wrapper so the agent code is identical with and without Langfuse. Every step goes to Langfuse, stays in
    `steps` (the proposal keeps them in ClickHouse) and is told to `hear` as it starts and ends (the page shows it live)."""

    def __init__(self, client=None, hear: Callable[[dict], None] = lambda step: None):
        self.client, self.hear, self.steps = client, hear, []

    @property
    def enabled(self) -> bool:
        return self.client is not None

    @contextmanager
    def observe(self, as_type: str, name: str, **kwargs):
        step, start = {"n": len(self.steps), "type": as_type, "name": name, "input": short(kwargs.get("input"))}, time.monotonic()
        if as_type != "agent":  # the run itself is not one of its steps
            self.steps.append(step)
            self.hear(step)
        try:
            if not self.client:
                yield _Observation(step)
            else:
                with self.client.start_as_current_observation(as_type=as_type, name=name, **kwargs) as obs:
                    yield _Observation(step, obs)
        finally:
            step["ms"] = round((time.monotonic() - start) * 1000)
            if as_type != "agent":
                self.hear(step)

    def trace_id(self) -> str | None:
        return self.client.get_current_trace_id() if self.client else None

    def url(self, trace_id: str | None) -> str | None:
        try:
            return self.client.get_trace_url(trace_id=trace_id) if self.client and trace_id else None
        except Exception:  # only a link
            return None

    def score(self, trace_id: str | None, name: str, value: float, comment: str = "") -> None:
        """A mark on the trace of the run: how good the forecast is, what the person decided."""
        if self.client and trace_id:
            self.client.create_score(trace_id=trace_id, name=name, value=value, comment=comment or None)

    def flush(self) -> None:
        if self.client:
            self.client.flush()


def from_env(hear: Callable[[dict], None] = lambda step: None) -> Tracer:
    """Real Langfuse client if LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set, else disabled."""
    if os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"):
        from langfuse import Langfuse

        return Tracer(Langfuse(), hear)
    return Tracer(None, hear)


def require(tracer: Tracer, allow_untraced: bool) -> None:
    if not tracer.enabled and not allow_untraced:
        raise UntracedRunError(
            "Langfuse is not configured (LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY). "
            "Agent runs must be traced; pass --allow-untraced to run anyway."
        )
