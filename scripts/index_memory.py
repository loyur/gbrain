"""Compatibility import wrapper for the Rainevo wiki memory indexer."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

_TARGET = Path(__file__).resolve().parents[1] / "skills" / "rainevo" / "scripts" / "index_memory.py"
_SPEC = importlib.util.spec_from_file_location("_rainevo_index_memory", _TARGET)
if _SPEC is None or _SPEC.loader is None:
    raise ImportError(f"Cannot load wiki memory indexer from {_TARGET}")
_MODULE = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MODULE
_SPEC.loader.exec_module(_MODULE)

parser = _MODULE.parser
parse_args = _MODULE.parse_args
main = _MODULE.main
index_wiki_domain = _MODULE.index_wiki_domain
index_wiki_domains = _MODULE.index_wiki_domains

if __name__ == "__main__":
    raise SystemExit(main())
