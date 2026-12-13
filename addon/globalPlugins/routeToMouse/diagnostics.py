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
import mouseHandler
import review
import textInfos
import treeInterceptorHandler
import winUser
import winVersion
from NVDAObjects import NVDAObject

from .mapping import MAX_ANCESTORS, hitTest, mapToBuffer, treeInterceptorAt
from .tracing import describe, offsets, textPreview


def environmentReport(trace: list[str]) -> None:
	"""Append NVDA settings and state relevant to routing. Changes nothing."""
	trace.append(f"NVDA version: {buildVersion.version}")
	trace.append(f"Windows version: {winVersion.getWinVer()}")
	trace.append(f"enableMouseTracking={config.conf['mouse']['enableMouseTracking']}")
	trace.append(f"reviewCursor.followMouse={config.conf['reviewCursor']['followMouse']}")
	trace.append(f"reviewCursor.followCaret={config.conf['reviewCursor']['followCaret']}")
	trace.append(f"review mode={review.getCurrentMode()!r}")
	x, y = winUser.getCursorPos()
	trace.append(f"real cursor pos=({x},{y}); mouseHandler.curMousePos={mouseHandler.curMousePos}")
	trace.append(f"api.getMouseObject() [used by NVDA+numpadMultiply]: {describe(api.getMouseObject())}")
	focus = api.getFocusObject()
	trace.append(f"focus: {describe(focus)}")
	hit = hitTest(x, y, trace)
	_reportAncestors(hit, focus, trace)
	ti = treeInterceptorAt(hit, trace)
	if isinstance(ti, browseMode.BrowseModeDocumentTreeInterceptor) and hit is not None:
		trace.append(f"mapping hit object into {type(ti).__name__}:")
		_ = mapToBuffer(ti, hit, trace)  # Only its trace is wanted here.
		_reportCaret(ti, trace)
	else:
		trace.append("no browse mode tree interceptor to map into")
	trace.append(f"navigator: {describe(api.getNavigatorObject())}")
	_reportReviewPosition(trace)


def _reportAncestors(hit: NVDAObject | None, focus: NVDAObject, trace: list[str]) -> None:
	trace.append("ancestors of hit object:")
	focusTI = focus.treeInterceptor
	cur = hit
	for i in range(MAX_ANCESTORS):
		if cur is None:
			break
		trace.append(f"  [{i}] {describe(cur)}")
		if focusTI is not None and cur == focusTI.rootNVDAObject:
			trace.append("  ^ this is the focus document root")
			break
		cur = cur.parent


def _reportCaret(ti: browseMode.BrowseModeDocumentTreeInterceptor, trace: list[str]) -> None:
	try:
		caret = ti.makeTextInfo(textInfos.POSITION_CARET)
		caret.expand(textInfos.UNIT_LINE)
		trace.append(f"current browse caret line: {offsets(caret)} {textPreview(caret)}")
	except Exception as e:  # noqa: BLE001 - see the module docstring
		trace.append(f"current caret: error {e!r}")


def _reportReviewPosition(trace: list[str]) -> None:
	try:
		pos = api.getReviewPosition()
		trace.append(
			f"review position: {type(pos).__module__}.{type(pos).__name__} on {type(pos.obj).__name__} "
			+ f"(isTreeInterceptor={isinstance(pos.obj, treeInterceptorHandler.TreeInterceptor)}) "
			+ textPreview(pos),
		)
	except Exception as e:  # noqa: BLE001 - see the module docstring
		trace.append(f"review position: error {e!r}")
