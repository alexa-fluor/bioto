"""The demo bundle must be self-consistent (offline)."""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import demo_slice
from setup_gui import normalise_doi


def test_bundle_files_exist_and_parse():
    p = json.loads((ROOT / "examples/oligomer-slice/problem.json").read_text())
    assert p["primary_metric"].rsplit("/", 1)[-1] in p["benchmark"]["metrics"]
    assert "SPURS.pdf" not in (ROOT / "examples/oligomer-slice/STEER.md").read_text()


def test_paper_dois_are_valid_and_unique():
    dois = [d for d, _, _ in demo_slice.PAPERS]
    assert len(set(dois)) == len(dois)
    assert all(normalise_doi(d) == d for d in dois)
    assert any(req for _, _, req in demo_slice.PAPERS)


def test_repos_are_pinned_to_commits():
    for name, url, sha in demo_slice.REPOS:
        assert url.startswith("https://github.com/") and re.fullmatch(r"[0-9a-f]{40}", sha), name


def test_demo_inputs_are_what_the_stage_spec_names():
    spec = demo_slice.STAGE_SPEC
    for doi, _, _ in demo_slice.PAPERS:
        assert demo_slice.safe_key(doi) in spec


def test_pristine_workspace_detection():
    fresh = {"current_stage": "0-setup", "ideas": [], "claims": [], "jobs": [], "log": [{"msg": "init"}]}
    assert demo_slice.pristine(fresh)
    assert not demo_slice.pristine({**fresh, "current_stage": "3.1-mining"})
    assert not demo_slice.pristine({**fresh, "ideas": [{"id": "h1"}]})
    assert not demo_slice.pristine({**fresh, "log": [{"actor": "opus", "msg": "x"}]})
    assert demo_slice.pristine({**fresh, "log": [{"actor": "ingest", "msg": "ingested"}] * 3})
