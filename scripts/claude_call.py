#!/usr/bin/env python
"""
Claude Sonnet backend for scholarpeer.py: one fresh headless Claude Code session per call, with
the built-in WebSearch/WebFetch tools for search steps (the closest match to the paper's
Gemini + Google Search setup). Same return shape as gemini.generate().

  python scripts/claude_call.py ping      # one tiny call, no tools

Env: CLAUDE_MODEL (default claude-sonnet-5-5; verified id, the alias `sonnet` also works).

Design rules: no session persistence, no slash commands/skills, no MCP, no tools except
WebSearch,WebFetch when search=True; run from the project root with stdin carrying the prompt
(never blocks, no argv length limit); 600 s timeout. Every call appends to state/usage.jsonl.
A schema is enforced with --json-schema and read back from `structured_output`; array schemas are
wrapped in an object (structured output needs an object root) and unwrapped here. Search calls are
asked to append a ```sources block (title + url of everything used) which is stripped from `text`
and returned as `grounding`. Failures raise RuntimeError after the usage line is written.
"""
import json, os, re, subprocess, sys
from common import ROOT, logger, now

log = logger("claude")
DEFAULT_MODEL = "claude-sonnet-5-5"
TIMEOUT = 600
SETTINGS = "config/orchestrator.settings.json"
SOURCES_ASK = ("\n\nAFTER your final answer, append a fenced block exactly of the form\n"
               "```sources\n[{\"title\": \"...\", \"url\": \"...\"}]\n```\n"
               "listing every web page you actually used (search results or fetched pages). "
               "Use [] if none.")
_FENCE = re.compile(r"```sources\s*(.*?)```", re.S)


def _model(model):
    return model or os.getenv("CLAUDE_MODEL") or DEFAULT_MODEL


def _usage(caller, model, env, error):
    u = (env or {}).get("usage") or {}
    p = ROOT / "state" / "usage.jsonl"
    p.parent.mkdir(exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps({"ts": now(), "stage": "scholarpeer", "type": caller, "provider": "claude",
                            "model": model, "cost_usd": (env or {}).get("total_cost_usd"),
                            "turns": (env or {}).get("num_turns"),
                            "in": u.get("input_tokens", 0), "cache_read": u.get("cache_read_input_tokens", 0),
                            "cache_write": u.get("cache_creation_input_tokens", 0),
                            "out": u.get("output_tokens", 0), "error": error}) + "\n")


def generate(prompt, *, system=None, search=False, schema=None, caller="claude", model=None):
    """-> {"text", "json", "grounding", "usage", "cost_usd"}. `json` is set only when `schema` is given."""
    model = _model(model)
    wrapped = bool(schema) and schema.get("type") == "array"
    if wrapped:
        schema = {"type": "object", "required": ["items"], "properties": {"items": schema}}
    cmd = ["claude", "-p", "--model", model, "--no-session-persistence", "--disable-slash-commands",
           "--strict-mcp-config", "--exclude-dynamic-system-prompt-sections", "--settings", SETTINGS,
           "--output-format", "json"]
    cmd += ["--tools", "WebSearch,WebFetch", "--allowed-tools", "WebSearch,WebFetch"] if search else ["--tools", ""]
    if schema:
        cmd += ["--json-schema", json.dumps(schema)]
    if system:
        cmd += ["--append-system-prompt", system]
    stdin = prompt + (SOURCES_ASK if search else "")
    env, err = None, None
    try:
        r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, cwd=ROOT, timeout=TIMEOUT)
        try:
            env = json.loads(r.stdout)
        except ValueError:
            raise RuntimeError(f"claude returned non-JSON (exit {r.returncode}): {(r.stdout or r.stderr)[:500]}")
        if env.get("is_error") or r.returncode:
            raise RuntimeError(f"claude error (exit {r.returncode}): {str(env.get('result'))[:500]}")
        text = env.get("result") or ""
        out = env.get("structured_output")
        if schema and out is None:
            raise RuntimeError("no structured_output in claude envelope: " + text[:300])
    except subprocess.TimeoutExpired:
        err = f"timeout after {TIMEOUT}s"
        _usage(caller, model, None, err)
        raise RuntimeError(err)
    except RuntimeError as e:
        _usage(caller, model, env, str(e)[:300])
        raise
    grounding = []
    m = _FENCE.search(text)
    if m:
        try:
            grounding = [{"uri": s.get("url"), "title": s.get("title")} for s in json.loads(m.group(1)) if isinstance(s, dict)]
        except ValueError:
            pass
        text = _FENCE.sub("", text).strip()
    if schema:
        out = out["items"] if wrapped else out
        text = json.dumps(out, ensure_ascii=False)
    _usage(caller, model, env, None)
    u = env.get("usage") or {}
    return {"text": text, "json": out if schema else None, "grounding": grounding if search else [],
            "usage": {"in": u.get("input_tokens", 0), "out": u.get("output_tokens", 0)},
            "cost_usd": env.get("total_cost_usd")}


if __name__ == "__main__":
    r = generate("Reply OK", caller="ping")
    print(json.dumps({"model": _model(None), "text": r["text"].strip(), "cost_usd": r["cost_usd"]}))
