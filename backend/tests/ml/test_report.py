import json
import shutil
from pathlib import Path

from tacticlens_ml.xg import report

REPORT = Path(__file__).parents[2] / "reports" / "xg_report.json"


def test_report_matches_the_training_run(tmp_path):
    shutil.copy(REPORT, tmp_path)
    report.write(tmp_path)
    text = (tmp_path / "xg_report.md").read_text()
    results = json.loads(REPORT.read_text())
    assert (tmp_path / "xg_calibration.png").stat().st_size > 10_000
    assert "Data provided by StatsBomb" in text
    for test in results["tests"].values():
        assert f"{test['model']['brier']:.4f}" in text
    # The committed report belongs to the committed results.
    assert text == REPORT.with_suffix(".md").read_text()
