# Route to Mouse: diagnostic descriptions and report.
# Copyright (C) 2026 Ryan McCleary
# This file is covered by the GNU General Public License, version 2 or later.
# See the file COPYING.txt for more details.

"""The diagnostic report: NVDA settings and state relevant to routing.

Like the trace (see tracing.py), nothing here may fail:
an error reading a property is written into the report instead,
which is why the functions here catch Exception.
"""

from __future__ import annotations

import api
import browseMode
import buildVersion
import config
import textInfos
import winUser
import winVersion

from .mapping import hitTest, mapToBuffer, treeInterceptorAt
from .tracing import describe, offsets, textPreview


def environmentReport(trace: list[str]) -> None:
	"""Append NVDA settings and state relevant to routing. Changes nothing."""
	trace.append(f"NVDA version: {buildVersion.version}")
	trace.append(f"Windows version: {winVersion.getWinVer()}")
	trace.append(f"enableMouseTracking={config.conf['mouse']['enableMouseTracking']}")
	x, y = winUser.getCursorPos()
	trace.append(f"mouse position: ({x},{y})")
	trace.append(f"focus: {describe(api.getFocusObject())}")
	hit = hitTest(x, y, trace)
	ti = treeInterceptorAt(hit, trace)
	if isinstance(ti, browseMode.BrowseModeDocumentTreeInterceptor) and hit is not None:
		trace.append(f"mapping hit object into {type(ti).__name__}:")
		_ = mapToBuffer(ti, hit, trace)  # Only its trace is wanted here.
		_reportCaret(ti, trace)
	else:
		trace.append("no browse mode tree interceptor to map into")


def _reportCaret(ti: browseMode.BrowseModeDocumentTreeInterceptor, trace: list[str]) -> None:
	try:
		caret = ti.makeTextInfo(textInfos.POSITION_CARET)
		caret.expand(textInfos.UNIT_LINE)
		trace.append(f"current browse caret line: {offsets(caret)} {textPreview(caret)}")
	except Exception as e:  # noqa: BLE001 - see the module docstring
		trace.append(f"current caret: error {e!r}")
