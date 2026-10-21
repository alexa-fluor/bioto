"""Offline smoke tests: no model, no network, no GPU. Run with `pytest -q`."""
import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_schemas_are_valid_json_schema():
    jsonschema = pytest.importorskip("jsonschema")
    files = sorted((ROOT / "schemas").glob("*.json"))
    assert files
    for f in files:
        jsonschema.Draft202012Validator.check_schema(json.loads(f.read_text()))


def test_no_prompt_is_draft():
    for f in (ROOT / "prompts").glob("*.md"):
        head = f.read_text().splitlines()[:15]
        assert not any(l.strip() == "status: DRAFT" for l in head), f.name


def test_tool_registry_entries_have_ids_and_fixtures_exist():
    reg = json.loads((ROOT / "tools" / "registry.json").read_text())["tools"]
    assert len(reg) >= 1
    assert all("id" in t for t in reg)
    assert (ROOT / "tests" / "fixtures").is_dir()


def test_example_configs_parse():
    for name in ("problem.example.json", "compute.json", "effort.json", "models.json"):
        json.loads((ROOT / "config" / name).read_text())


def test_cli_help_runs():
    r = subprocess.run([str(ROOT / "bioto"), "help"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0
    assert "bioto" in r.stdout


def test_no_secret_files_are_tracked_by_ignore_rules():
    ignore = (ROOT / ".gitignore").read_text()
    assert ".env" in ignore and "keys.env" in ignore


def test_license_is_osi_style():
    assert "Permission is hereby granted" in (ROOT / "LICENSE").read_text()
