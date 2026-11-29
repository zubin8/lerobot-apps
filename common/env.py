"""The repo's uv environment (built by `uv sync`). Stdlib only: also imported by the system-Python GTK windows."""

from pathlib import Path

VENV_BIN = Path(__file__).resolve().parent.parent / ".venv" / "bin"
VENV_PY = str(VENV_BIN / "python")
