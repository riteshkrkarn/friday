"""Compatibility imports for clients written before the Friday package rename."""

from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import sys

import friday


def _canonical(fullname: str) -> str:
    name = "friday" + fullname[len("openjarvis") :]
    return name.replace(".evals.backends.jarvis_", ".evals.backends.friday_")


class _LegacyImports(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Map old dotted names to the same objects, including registries and state."""

    def find_spec(self, fullname, path, target=None):
        if not fullname.startswith("openjarvis."):
            return None
        canonical = _canonical(fullname)
        spec = importlib.util.find_spec(canonical)
        if spec is None:
            return None
        return importlib.util.spec_from_loader(
            fullname, self, is_package=spec.submodule_search_locations is not None
        )

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        name = module.__name__
        sys.modules[name] = importlib.import_module(_canonical(name))

    def get_code(self, fullname):
        # Support existing python -m openjarvis.<entrypoint> invocations.
        spec = importlib.util.find_spec(_canonical(fullname))
        return spec.loader.get_code(spec.name)


sys.meta_path.insert(0, _LegacyImports())
sys.modules[__name__] = friday
