"""Write the contract of the local API, from which the types of the dashboard are generated."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from change_blindspot.api.server import create_app

TARGET = Path(__file__).resolve().parents[1] / "dashboard" / "openapi.json"

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
    schema = create_app(Path(directory), dashboard=None).openapi()
TARGET.parent.mkdir(exist_ok=True)
TARGET.write_text(json.dumps(schema, indent=1) + "\n", "utf-8", newline="\n")
print(f"{TARGET.name}: {len(schema['paths'])} addresses")
