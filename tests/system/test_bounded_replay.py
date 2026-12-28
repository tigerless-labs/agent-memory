import subprocess
import sys
from pathlib import Path


def test_recompute_paired_table_from_an_unrelated_directory(tmp_path):
    cli = Path(__file__).resolve().parents[2] / "tools" / "bounded_evidence" / "replay.py"
    result = subprocess.run(
        [sys.executable, "-I", "-S", str(cli)], cwd=tmp_path, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert "spare" in result.stdout and "archive" in result.stdout
    assert "gained" in result.stdout and "lost" in result.stdout
    assert "absence" in result.stdout and "multiple" in result.stdout
    assert "dropped" in result.stdout
    assert not list(tmp_path.iterdir())
