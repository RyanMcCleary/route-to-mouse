# Route to Mouse: unit tests.
# Copyright (C) 2026 Ryan McCleary
# This file is covered by the GNU General Public License, version 2 or later.
# See the file COPYING.txt for more details.

"""Unit tests for the parts of the add-on that don't need NVDA running.

Tests import the plugin package as ``routeToMouse``, not ``globalPlugins.routeToMouse``:
NVDA's source has its own ``globalPlugins`` package, which would hide the add-on's from pyright.
Importing the package normally runs its ``__init__``, which imports NVDA and fails outside it,
so it is registered here as a plain namespace, letting the tests import NVDA-free modules alone.
"""

import sys
import types
from pathlib import Path

_PACKAGE_DIR = Path(__file__).resolve().parents[2] / "addon" / "globalPlugins" / "routeToMouse"

_package = types.ModuleType("routeToMouse")
_package.__path__ = [str(_PACKAGE_DIR)]
_ = sys.modules.setdefault("routeToMouse", _package)
