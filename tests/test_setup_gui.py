"""Tests for the browser setup wizard's logic (no browser, no network)."""
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))


@pytest.fixture()
def sg(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    (tmp_path / "state").mkdir()
    (tmp_path / ".env.example").write_text("# comment\nUNPAYWALL_EMAIL=\nNCBI_API_KEY=\n")
    monkeypatch.setenv("BIOTO_SETUP_ROOT", str(tmp_path))
    import importlib
    import setup_gui
    return importlib.reload(setup_gui)


ANSWERS = {"doi": "arxiv.org/abs/2410.09543", "metric": "Pearson correlation", "datasets": "A, B",
           "published": {"A": "0.54", "B": "0.6"}, "guard_metric": "RMSE (error, lower is better)",
           "identity": 30, "cost": "3", "goal": "Make it work for complexes.", "env": {"UNPAYWALL_EMAIL": "a@b.edu"}}


def test_normalise_doi(sg):
    assert sg.normalise_doi("https://doi.org/10.1038/s41586-021-03819-2") == "10.1038/s41586-021-03819-2"
    assert sg.normalise_doi("arXiv:2410.09543v2") == "10.48550/arXiv.2410.09543"
    assert sg.normalise_doi("not a doi") is None


def test_problem_has_what_selftest_requires(sg):
    p = sg.build_problem(ANSWERS)
    for k in ["primary_metric", "direction", "benchmark", "metric_directions", "min_seeds", "split"]:
        assert k in p
    assert p["primary_metric"].rsplit("/", 1)[-1] in p["benchmark"]["metrics"]
    assert p["published_sota"] == {"A/pearson": 0.54, "B/pearson": 0.6}
    assert p["primary_metric"] == "pearson"
    single = sg.build_problem({**ANSWERS, "datasets": "", "published": {"main": "0.5"}})
    assert single["published_sota"] == {"pearson": 0.5}
    assert p["guard_metrics"] == {"rmse": 0.02} and p["guard_directions"] == {"rmse": "min"}
    assert p["split"]["min_id"] == 0.3


@pytest.mark.parametrize("bad", [{"doi": "nope"}, {"metric": None}, {"published": {}}, {"identity": "5"},
                                 {"published": {"A": "abc"}}])
def test_bad_answers_give_plain_errors(sg, bad):
    with pytest.raises(ValueError):
        sg.build_problem({**ANSWERS, **bad})


def test_merge_env_keeps_comments_and_ignores_blank_and_unknown(sg):
    out = sg.merge_env("# keep me\nUNPAYWALL_EMAIL=old@x.org\nNCBI_API_KEY=secret\n",
                       {"UNPAYWALL_EMAIL": "new@x.org", "NCBI_API_KEY": "  ", "EVIL": "x", "KAGGLE_KEY": "k\nINJECT=1"})
    assert "# keep me" in out and "UNPAYWALL_EMAIL=new@x.org" in out and "NCBI_API_KEY=secret" in out
    assert "EVIL" not in out and "INJECT" not in out


def test_save_writes_three_files_and_backs_up(sg):
    (sg.ROOT / "config" / "problem.json").write_text('{"old": true}')
    assert sg.save_all(ANSWERS) == [".env", "config/problem.json", "inputs/STEER.md"]
    assert json.loads((sg.ROOT / "config" / "problem.json").read_text())["target_paper_doi"].startswith("10.48550")
    assert list((sg.ROOT / "config").glob("problem.json.bak-*"))
    assert "UNPAYWALL_EMAIL=a@b.edu" in (sg.ROOT / ".env").read_text()


def test_refuses_when_locked_and_writes_nothing(sg):
    (sg.ROOT / "state" / "protocol_lock.json").write_text("{}")
    with pytest.raises(ValueError, match="locked"):
        sg.save_all(ANSWERS)
    assert not (sg.ROOT / "config" / "problem.json").exists() and not (sg.ROOT / ".env").exists()


def test_invalid_answers_write_nothing(sg):
    with pytest.raises(ValueError):
        sg.save_all({**ANSWERS, "goal": ""})
    assert not (sg.ROOT / ".env").exists()


def test_probe_never_returns_secret_values(sg):
    (sg.ROOT / ".env").write_text("KAGGLE_KEY=topsecret\nUNPAYWALL_EMAIL=a@b.edu\n")
    blob = json.dumps(sg.probe())
    assert "topsecret" not in blob and "a@b.edu" in blob
