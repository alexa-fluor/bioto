"""Licence gate for dynamically discovered tools (offline)."""
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import pytest
from tool_catcher import license_status


@pytest.mark.parametrize("lic,want", [
    ("MIT", "open"), ("Apache-2.0", "open"), ("BSD-3-Clause", "open"), ("GPL-3.0", "open"),
    ("CC-BY-4.0", "open"), ("CC-BY-NC-4.0", "restricted"), ("Proprietary", "restricted"),
    ("Academic use only", "restricted"), (None, "unknown"), ("NOASSERTION", "unknown"),
    ("some weird license", "unknown")])
def test_license_status(lic, want):
    assert license_status(lic) == want
