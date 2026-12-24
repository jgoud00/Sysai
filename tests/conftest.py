import json
from pathlib import Path

import pytest

REPORT = Path(__file__).resolve().parents[1] / "data/dataset_report.json"


@pytest.fixture
def dataset():
    """Skip while no validated dataset has been built."""
    if not REPORT.exists() or json.loads(REPORT.read_text())["status"] != "PASS":
        pytest.skip("Build and validate the dataset first")
