"""Friday's environment names take precedence over older installations."""

from __future__ import annotations

import os
from pathlib import Path


def setting(name: str, default=None):
    value = os.environ.get(f"FRIDAY_{name}") or os.environ.get(f"OPENJARVIS_{name}")
    if not value:
        return default
    if name == "CONFIG":
        # An old launcher may point specifically to the former checkout path.
        path = Path(value).expanduser()
        if (
            path.parts[-3:] == ("configs", "openjarvis", "config.toml")
            and not path.exists()
        ):
            current = path.parent.parent / "friday" / path.name
            if current.is_file():
                return str(current)
    return value
