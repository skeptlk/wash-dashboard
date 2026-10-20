"""Sync reports, onwing history and active maintenance directly with Python.

No PowerShell execution or PYTHONPATH setup is needed.
"""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "webapp"))

from webapp.data.sync_client import main  # noqa: E402

if __name__ == "__main__":
    main()
