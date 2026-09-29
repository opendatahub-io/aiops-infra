from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent))

from conforma_setup_env_test_support import exercise_setup_module


def test_report_fetch_setup_env(monkeypatch, tmp_path):
    exercise_setup_module(Path("skills/conforma-report-fetch/scripts/_setup_env.py").resolve(), monkeypatch, tmp_path)
