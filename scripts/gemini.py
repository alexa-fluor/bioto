#!/usr/bin/env python
"""
Minimal Gemini REST client (plain `requests`, no SDK). Used by scholarpeer.py so the
peer-review stage runs on Gemini + Google Search instead of the Claude orchestrator model.

  python scripts/gemini.py models     # list model ids this key can use (verify GEMINI_MODEL)
  python scripts/gemini.py ping       # one tiny call

Env: GEMINI_API_KEY (keys.env), GEMINI_MODEL (default gemini-3.6-flash), GEMINI_RPM (default 8,
free tier is ~10/min), GEMINI_MOCK (=1, or path to a .py defining respond(caller, prompt, **kw)).

Design rules: every call is appended to state/usage.jsonl (cost_usd null: free tier / unpriced);
retries only on 429/500/503; any other HTTP error raises with the body truncated.
Search grounding: a search=True call whose 429 is a quota error (RESOURCE_EXHAUSTED) after the
normal retries raises GroundingUnavailable; so does GEMINI_SEARCH=off, immediately and with no
HTTP call. The fact is remembered for the rest of the process so later steps skip grounding.
"""
import argparse, json, os, pathlib, re, sys, time
import requests
from common import ROOT, logger, now

log = logger("gemini")
BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-3.6-flash"
_calls = []  # monotonic times of recent requests, for the rate limiter
_grounding_off = False  # set once grounding proved unavailable; later search=True calls fail fast


class GroundingUnavailable(RuntimeError):
    """Google Search grounding cannot be used (quota exhausted, or GEMINI_SEARCH=off)."""


def grounding_unavailable():
    return _grounding_off or os.getenv("GEMINI_SEARCH", "").lower() == "off"


def _model(model):
    return model or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL


def _key():
    k = os.getenv("GEMINI_API_KEY")
    if not k:
        raise RuntimeError("GEMINI_API_KEY is not set (put it in keys.env)")
    return k


def _throttle():
    rpm = max(1, int(os.getenv("GEMINI_RPM", "8")))
    now_m = time.monotonic()
    while _calls and now_m - _calls[0] > 60:
        _calls.pop(0)
    if len(_calls) >= rpm:
        wait = 60 - (now_m - _calls[0]) + 0.1
        log(f"rate limit: sleeping {wait:.0f}s")
        time.sleep(wait)
    _calls.append(time.monotonic())


def extract_json(text):
    """Tolerant parse for search-enabled steps (no JSON mode there): strip ``` fences,
    else take the outermost {...} or [...] span."""
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    try:
        return json.loads(t)
    except ValueError:
        pass
    starts = [i for i in (t.find("{"), t.find("[")) if i >= 0]
    if not starts:
        raise ValueError("no JSON found in model output: " + text[:200])
    s = min(starts)
    e = t.rfind("}" if t[s] == "{" else "]")
    return json.loads(t[s:e + 1])


def _usage(caller, model, tin, tout):
    p = ROOT / "state" / "usage.jsonl"
    p.parent.mkdir(exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps({"ts": now(), "stage": "gemini", "type": caller, "provider": "gemini",
                            "model": model, "in": tin, "out": tout, "cost_usd": None}) + "\n")


def _mock(caller, prompt, system, search, schema):
    spec = os.getenv("GEMINI_MOCK")
    if spec == "1":
        return {"text": "{}" if schema else "mock", "grounding": []}
    import importlib.util
    sp = importlib.util.spec_from_file_location("gemini_mock", spec)
    mod = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(mod)
    out = mod.respond(caller, prompt, system=system, search=search, schema=schema)
    return out if isinstance(out, dict) else {"text": out, "grounding": []}


def generate(prompt, *, system=None, search=False, schema=None, temperature=0.7, model=None,
             caller="gemini"):
    """-> {"text", "json", "grounding", "usage": {"in","out"}}. `json` is parsed only when `schema` is given."""
    global _grounding_off
    model = _model(model)
    if search and grounding_unavailable():
        raise GroundingUnavailable("search grounding unavailable (GEMINI_SEARCH=off or quota exhausted earlier)")
    if os.getenv("GEMINI_MOCK"):
        try:
            r = _mock(caller, prompt, system, search, schema)
        except GroundingUnavailable:
            _grounding_off = True
            raise
        text, grounding = r["text"], r.get("grounding", [])
        tin, tout = len(prompt) // 4, len(text) // 4
    else:
        body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": temperature}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if search:
            body["tools"] = [{"google_search": {}}]
        if schema:
            # Gemini rejects google_search combined with JSON mode / responseSchema, so callers
            # must NOT pass schema together with search=True: search steps ask for JSON in the
            # prompt and the caller parses it with extract_json().
            if search:
                raise ValueError("schema and search cannot be combined; ask for JSON in the prompt")
            body["generationConfig"].update(responseMimeType="application/json", responseSchema=schema)
        try:
            data = _post(f"{BASE}/models/{model}:generateContent", body, search)
        except GroundingUnavailable:
            _grounding_off = True
            raise
        cands = data.get("candidates") or []
        if not cands or "content" not in cands[0]:
            raise RuntimeError("Gemini returned no content: " + json.dumps(data)[:500])
        text = "".join(p.get("text", "") for p in cands[0]["content"].get("parts", []))
        grounding = [{"uri": c["web"].get("uri"), "title": c["web"].get("title")}
                     for c in cands[0].get("groundingMetadata", {}).get("groundingChunks", []) if "web" in c]
        um = data.get("usageMetadata", {})
        tin, tout = um.get("promptTokenCount", 0), um.get("candidatesTokenCount", 0)
    _usage(caller, "mock" if os.getenv("GEMINI_MOCK") else model, tin, tout)
    return {"text": text, "json": extract_json(text) if schema else None,
            "grounding": grounding if search else [], "usage": {"in": tin, "out": tout}}


def _post(url, body, search=False):
    delays = [2, 4, 8, 16]
    for attempt in range(5):
        _throttle()
        r = requests.post(url, json=body, headers={"x-goog-api-key": _key()}, timeout=300)
        if r.ok:
            return r.json()
        if r.status_code in (429, 500, 503) and attempt < 4:
            ra = r.headers.get("Retry-After")
            wait = float(ra) if ra and ra.replace(".", "", 1).isdigit() else delays[attempt]
            log(f"HTTP {r.status_code}, retry in {wait:.0f}s")
            time.sleep(wait)
            continue
        if search and r.status_code == 429 and re.search(r"quota|RESOURCE_EXHAUSTED", r.text, re.I):
            raise GroundingUnavailable(f"Gemini HTTP 429 on search grounding: {r.text[:300]}")
        raise RuntimeError(f"Gemini HTTP {r.status_code}: {r.text[:500]}")


def list_models():
    r = requests.get(f"{BASE}/models?pageSize=200", headers={"x-goog-api-key": _key()}, timeout=60)
    if not r.ok:
        raise RuntimeError(f"Gemini HTTP {r.status_code}: {r.text[:500]}")
    return [m["name"].split("/", 1)[-1] for m in r.json().get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["models", "ping"])
    a = ap.parse_args()
    if a.cmd == "models":
        print("\n".join(list_models()))
        print(f"# configured: {_model(None)}", file=sys.stderr)
    else:
        r = generate("Reply with the single word: pong", temperature=0, caller="ping")
        print(json.dumps({"model": _model(None), "text": r["text"].strip(), "usage": r["usage"]}))
