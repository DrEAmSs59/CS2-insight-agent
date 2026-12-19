from pathlib import Path
import os
import pytest


def workshop_assets() -> Path:
    """Real-resource tests explicitly opt into an extracted Workshop pack."""
    root = os.environ.get("CS2_INSIGHT_MAPFX_TEST_ROOT")
    if not root:
        pytest.skip("set CS2_INSIGHT_MAPFX_TEST_ROOT to run Workshop asset integration tests")
    path = Path(root)
    if not (path / "index.json").is_file():
        pytest.fail("CS2_INSIGHT_MAPFX_TEST_ROOT must contain the extracted Workshop index")
    return path


def authoring_assets() -> Path:
    """The distributed pack omits source and layout metadata used by authoring tests."""
    root = os.environ.get("CS2_INSIGHT_MAPFX_AUTHORING_ROOT")
    if not root:
        pytest.skip("set CS2_INSIGHT_MAPFX_AUTHORING_ROOT to run source-asset tests")
    return Path(root)
