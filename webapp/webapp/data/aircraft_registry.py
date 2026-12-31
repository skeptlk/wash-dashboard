"""Aircraft tail-number registry shared with the ECM server."""

import json
from pathlib import Path

AIRCRAFT_REG: dict[str, str] = json.loads(
    Path(__file__).with_suffix(".json").read_text(encoding="utf-8")
)
