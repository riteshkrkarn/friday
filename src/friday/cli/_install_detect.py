"""Detect the installation type and update from the Friday checkout or repository."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional


_SOURCE = "git+https://github.com/riteshkrkarn/friday.git"


@dataclass(frozen=True)
class InstallInfo:
    """How Friday was installed."""

    kind: str  # "pypi" | "uv-tool" | "editable-git" | "unknown"
    upgrade_command: str
    repo_root: Optional[Path] = None  # only set for editable-git


def detect_install() -> InstallInfo:
    """Return an :class:`InstallInfo` for the running interpreter.

    Cheap: just walks the parent directories of ``friday.__file__``
    once and checks for marker directories. No subprocess calls.
    """
    try:
        import friday

        pkg_file = Path(friday.__file__).resolve()
    except Exception:
        return InstallInfo(
            kind="unknown",
            upgrade_command=f"pip install --upgrade {_SOURCE}",
        )

    parts = [p.lower() for p in pkg_file.parts]

    if "uv" in parts and "tools" in parts:
        return InstallInfo(
            kind="uv-tool",
            upgrade_command=f"uv tool install --force {_SOURCE}",
        )

    # Editable install: a ``.git`` dir within a few parents of the
    # package source. Walk up at most ~8 levels — enough for typical
    # ``<repo>/src/friday/__init__.py`` layouts plus headroom, but
    # not so deep we wander into home or root.
    candidate = pkg_file.parent
    for _ in range(8):
        if (candidate / ".git").exists() and (candidate / "pyproject.toml").exists():
            return InstallInfo(
                kind="editable-git",
                upgrade_command="friday self-update",
                repo_root=candidate,
            )
        if candidate.parent == candidate:
            break
        candidate = candidate.parent

    if "site-packages" in parts:
        return InstallInfo(
            kind="pypi",
            upgrade_command=f"pip install --upgrade {_SOURCE}",
        )

    return InstallInfo(
        kind="unknown",
        upgrade_command=f"pip install --upgrade {_SOURCE}",
    )
