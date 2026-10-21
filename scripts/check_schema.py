#!/usr/bin/env python
"""Validate an artifact Opus wrote against its schema (Claude Code steps have no structured output).
  python scripts/check_schema.py schemas/artifacts/idea.json state/artifacts/ideas/h3.json"""
import json, sys
import jsonschema
schema, doc = (json.load(open(p)) for p in sys.argv[1:3])
errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.path))
print(json.dumps({"valid": not errs, "errors": [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in errs[:20]]}, indent=2))
sys.exit(1 if errs else 0)
