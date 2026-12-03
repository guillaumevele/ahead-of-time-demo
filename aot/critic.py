"""The critic: reads an agent's answer against the numbers it claims to quote.

Two layers, like the rest of the project:

1. Code checks the figures. Every number, hour and date in the text must exist in
   the tool result (within the rounding the text shows), and the critic records
   which field each one came from.
2. Rules, then optionally Mistral, check the meaning. A figure taken from an
   anomaly must not be called "the peak"; a 7-day slope must not be called a
   monthly one. The rules are fixed and testable; the model only adds notes.

The critic never trusts numbers handed over by the agent: the MCP tool
recomputes the tool result from the SQL itself.

Seen on 2026-12-03 with Vibe (mistral-medium-3.5): "Le pic horaire atteint 61 760 MW
le 13 novembre à 07h00 UTC". The figure is exact, but it is an anomaly, not the
peak. That sentence is the first test case.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from datetime import datetime
from typing import Callable

MONTHS = {
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6,
    "juillet": 7, "août": 8, "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11,
    "décembre": 12, "decembre": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}
_MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))
_DATE = re.compile(
    rf"\b(\d{{1,2}})(?:er)?(?:\s*[-–—]\s*(\d{{1,2}}))?\s+({_MONTH_RE})(?:\s+(\d{{4}}))?\b", re.IGNORECASE
)
# ISO dates and date-times ("2026-10-22", "2026-11-18T23:00:00+00:00"): read as a date and an
# hour, never as numbers. Until 03/12 "-10" and "-22" were reported as invented figures, and Vibe
# kept "correcting" a right answer until its turn limit.
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?\b")
_TIME = re.compile(r"\b(\d{1,2})\s*(?:h|:)\s*(\d{2})\b", re.IGNORECASE)
_NUMBER = re.compile(r"(?<![\w.])[-−+]?\d{1,3}(?:[   ]\d{3})+(?:[.,]\d+)?|(?<![\w.])[-−+]?\d+(?:[.,]\d+)?")

# What a field means, and the words that would mislabel it in a sentence.
# (path prefix, plain meaning, forbidden words when the figure comes from that field)
FIELD_RULES = [
    ("anomalies.top", "an abnormal hour (outlier on the residual), not the peak",
     ("pic", "maximum", "record", "plus haut", "peak", "highest")),
    ("seasonality.peak_at", "hour of the peak of the average daily cycle", ("anomal", "creux", "trough")),
    ("seasonality.trough_at", "hour of the trough of the average daily cycle", ("pic", "peak", "maximum")),
]
# Direction words: a figure from a signed field must not be described in the wrong direction.
# Values are matched on their absolute value ("recule de 52,6" quotes -52.6), so the sign is checked here.
SIGNED_FIELDS = ("per_day", "per_day_pct_of_level", "change_pct")  # path endings; window lengths are not signed
UP_WORDS = ("progresse", "augmente", "hausse", "monte", "croît", "croit", "grimpe", "rises", "increase", "grows")
DOWN_WORDS = ("recule", "baisse", "diminue", "descend", "chute", "décroît", "decroit", "recul", "falls", "decrease", "drops")

# Slopes have no word rule: one sentence often quotes the 7-day and the 28-day slope together,
# so "28" near a 7-day slope is not an error. Their meaning is left to the model review.
MEANINGS = {
    "trend_slope.7d": "slope of the trend over the last 7 days, per day",
    "trend_slope.28d": "slope of the trend over the last 28 days, per day",
    "week_over_week": "mean of the last 7 days against the 7 days before",
    "seasonality.amplitude": "difference between the peak and the trough of the average daily cycle",
}


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _flatten(obj, path="") -> list[tuple[str, object]]:
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            out += _flatten(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += _flatten(v, f"{path}[{i}]")
    else:
        out.append((path, obj))
    return out


def _family(path: str) -> str:
    """'anomalies.top[1].value' -> 'anomalies.top'."""
    return re.sub(r"\[\d+\].*$", "", path)


def _parse_number(raw: str) -> tuple[float, int]:
    s = raw.replace(" ", "").replace(" ", "").replace(" ", "").replace("−", "-")
    decimals = len(s.split(",")[1]) if "," in s else (len(s.split(".")[1]) if "." in s else 0)
    return float(s.replace(",", ".")), decimals


def _known(result: dict):
    """Numbers, hours and days present in a tool result, each with the fields it comes from."""
    numbers, hours, days = [], {}, {}
    for path, v in _flatten(result):
        if isinstance(v, bool) or v is None:
            continue
        if isinstance(v, (int, float)):
            numbers.append((float(v), path))
        elif isinstance(v, str):
            m = re.fullmatch(r"(\d{2}):(\d{2})(?: \w+)?", v)
            if m:
                hours.setdefault(f"{int(m[1]):02d}:{m[2]}", []).append(path)
                continue
            try:
                t = datetime.fromisoformat(v)
            except ValueError:
                continue
            hours.setdefault(t.strftime("%H:%M"), []).append(path)
            days.setdefault((t.month, t.day), []).append(path)
    # window lengths in days ("sur 7 jours"), derived from the windows themselves
    for key in ("7d", "28d"):
        if key in result.get("trend_slope", {}):
            numbers.append((float(key[:-1]), f"trend_slope.{key}.window"))
    if "week_over_week" in result:
        numbers.append((7.0, "week_over_week.last_week"))
    return numbers, hours, days


def _match_number(x: float, decimals: int, numbers) -> list[str]:
    paths = []
    for v, path in numbers:
        if round(v, decimals) == round(x, decimals) or round(abs(v), decimals) == round(abs(x), decimals):
            paths.append(path)
        elif decimals == 0 and abs(x) >= 100 and abs(abs(v) - abs(x)) <= 0.5:
            paths.append(path)
    return paths


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-ÖØ-Þ\"«(])", text.strip())
    return [p.strip() for p in parts if p.strip()]


def check(answer: str, result: dict) -> dict:
    """Deterministic review of `answer` against `result` (a tool output)."""
    numbers, hours, days = _known(result)
    values = {path: v for v, path in numbers}
    claims, unmatched, mislabels = [], [], []

    for sentence in _sentences(_norm(answer)):
        rest = sentence
        found = []  # (kind, text, paths)
        for m in _ISO.finditer(sentence):
            found.append(("date", m[0][:10], days.get((int(m[2]), int(m[3])), [])))
            if m[4]:
                hhmm = f"{m[4]}:{m[5]}"
                found.append(("hour", hhmm, hours.get(hhmm, [])))
            rest = rest.replace(m[0], " ")
        for m in _DATE.finditer(rest):
            month = MONTHS[m[3].lower()]
            for d in filter(None, (m[1], m[2])):
                found.append(("date", f"{d} {m[3]}", days.get((month, int(d)), [])))
            rest = rest.replace(m[0], " ")
        for m in _TIME.finditer(rest):
            hhmm = f"{int(m[1]):02d}:{m[2]}"
            found.append(("hour", m[0], hours.get(hhmm, [])))
        rest = _TIME.sub(" ", rest)
        for m in _NUMBER.finditer(rest):
            x, dec = _parse_number(m[0])
            if 1900 <= x <= 2100 and dec == 0:  # a year
                continue
            found.append(("number", m[0].strip(), _match_number(x, dec, numbers)))

        low = sentence.lower()
        for kind, text, paths in found:
            claims.append({"sentence": sentence, "kind": kind, "text": text, "fields": sorted(set(paths))})
            if not paths:
                unmatched.append({"sentence": sentence, "kind": kind, "text": text})
                continue
            # A figure is mislabelled only if EVERY field it could come from forbids a word the
            # sentence uses: an exact value shared by a legitimate field is given the benefit of the doubt.
            verdicts = []
            for path in paths:
                rule = next((r for r in FIELD_RULES if _family(path).startswith(r[0])), None)
                bad = [w for w in rule[2] if w in low] if rule else []
                verdicts.append((path, rule, bad))
            # Direction: the nearest direction word before the figure must match the sign of its field.
            signed = [p for p in paths if p.endswith(SIGNED_FIELDS) and p in values]
            if kind == "number" and signed:
                before = low[: low.find(text.lower())] if text.lower() in low else low
                ups = max((before.rfind(w) for w in UP_WORDS), default=-1)
                downs = max((before.rfind(w) for w in DOWN_WORDS), default=-1)
                said = "up" if ups > downs else "down" if downs > ups else None
                if said and all((values[p] > 0) != (said == "up") and values[p] != 0 for p in signed):
                    mislabels.append(
                        {
                            "sentence": sentence,
                            "text": text,
                            "field": signed[0],
                            "field_means": f"signed value {values[signed[0]]}: the sentence says the opposite direction",
                            "misleading_words": [w for w in (UP_WORDS if said == "up" else DOWN_WORDS) if w in before],
                        }
                    )
                    continue
            if verdicts and all(bad for _, _, bad in verdicts):
                path, rule, bad = verdicts[0]
                mislabels.append(
                    {
                        "sentence": sentence,
                        "text": text,
                        "field": path,
                        "field_means": rule[1],
                        "misleading_words": bad,
                    }
                )

    return {
        "ok": not unmatched and not mislabels,
        "claims": claims,
        "unmatched": unmatched,
        "mislabels": mislabels,
    }


LLM = Callable[[list[dict]], str]

REVIEW_SYSTEM = (
    "You review an analyst's short answer against the tool result it quotes. Code has already "
    "checked that each figure exists and found the field it comes from. Your job is the meaning: "
    "for each sentence, say whether the words used match what the field means (an anomaly is not "
    "a peak, a 7-day slope is not a monthly one, a forecast median is not a certainty). Do not "
    "recompute anything. Answer with a JSON object: {\"notes\": [{\"sentence\": ..., \"problem\": "
    "..., \"fix\": ...}]}, with an empty list if every sentence is faithful. Write in the language "
    "of the answer."
)


def mistral_review(messages: list[dict], max_tokens: int = 6000) -> str:
    """One JSON call to Mistral, low reasoning effort.

    Large 4 always reasons, and its reasoning counts against max_tokens: on 2026-12-03 a decision
    prompt used 1,558 reasoning tokens, so a 1,500 limit returned an empty answer."""
    import urllib.request

    body = {
        "model": os.environ.get("MISTRAL_MODEL", "mistral-large-4"),
        "reasoning_effort": "low",
        "max_tokens": max_tokens,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": messages,
    }
    req = urllib.request.Request(
        "https://api.mistral.ai/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {os.environ['MISTRAL_API_KEY']}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        choice = json.load(r)["choices"][0]
    content = choice["message"]["content"]
    if not isinstance(content, str):  # chunked content: keep the text chunks only
        content = "".join(c.get("text", "") for c in content if c.get("type") == "text")
    if not content and choice.get("finish_reason") == "length":
        raise RuntimeError(f"the model spent its {max_tokens} tokens reasoning and gave no answer; raise max_tokens")
    return content


def review(answer: str, result: dict, llm: LLM | None = None) -> dict:
    """`check`, then the model's notes on meaning if an LLM is available."""
    out = check(answer, result)
    if llm is None and os.environ.get("MISTRAL_API_KEY"):
        llm = mistral_review
    if llm is None:
        out["model_notes"] = None
        out["model_notes_skipped"] = "no MISTRAL_API_KEY in the server environment"
        return out
    meanings = {**MEANINGS, **{r[0]: r[1] for r in FIELD_RULES}}
    evidence = [
        {**c, "field_means": sorted({m for p in c["fields"] for k, m in meanings.items() if _family(p).startswith(k)})}
        for c in out["claims"]
    ]
    msg = json.dumps({"answer": answer, "figures_and_their_fields": evidence}, ensure_ascii=False)
    try:
        notes = json.loads(llm([{"role": "system", "content": REVIEW_SYSTEM}, {"role": "user", "content": msg}]))
        out["model_notes"] = notes.get("notes", [])
    except Exception as exc:  # the deterministic verdict stands on its own
        out["model_notes"] = None
        out["model_notes_skipped"] = f"model review failed: {type(exc).__name__}"
    return out
