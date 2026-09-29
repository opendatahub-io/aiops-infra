from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent))

from conforma_setup_env_test_support import exercise_setup_module


def test_analyze_setup_env(monkeypatch, tmp_path):
    exercise_setup_module(Path("skills/conforma-analyze/scripts/_setup_env.py").resolve(), monkeypatch, tmp_path)
