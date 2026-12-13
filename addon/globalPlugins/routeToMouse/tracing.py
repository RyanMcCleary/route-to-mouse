# Route to Mouse: text descriptions for the routing trace.
# Copyright (C) 2026 Ryan McCleary
# This file is covered by the GNU General Public License, version 2 or later.
# See the file COPYING.txt for more details.

"""Describe NVDA objects and text positions for the routing trace.

The trace exists so testers can say exactly what went wrong,
so nothing here may fail: an error reading a property is written into the trace instead.
Reading a property of an object in another process can raise many kinds of exception
(COMError, RuntimeError, LookupError and others, depending on the API behind it),
which is why the functions here catch Exception.
"""

from __future__ import annotations

import browseMode
import textInfos
import textInfos.offsets
import treeInterceptorHandler


def describe(obj: object) -> str:
	"""One line describing an NVDA object: role, name, window class, IA2 ID, location and class."""
	if obj is None:
		return "None"
	parts: list[str] = []
	for attr in ("role", "name", "windowClassName", "IA2UniqueID", "location"):
		try:
			val: object = getattr(obj, attr)
		except Exception as e:  # noqa: BLE001 - see the module docstring
			val = f"<{type(e).__name__}>"
		if attr == "role":
			val = getattr(val, "name", val)
		if attr == "name" and isinstance(val, str) and len(val) > 50:
			val = val[:50] + "…"
		parts.append(f"{attr}={val!r}")
	parts.append(f"class={type(obj).__module__}.{type(obj).__name__}")
	try:
		parts.append(f"app={getattr(getattr(obj, 'appModule', None), 'appName', None)}")
	except Exception as e:  # noqa: BLE001 - see the module docstring
		parts.append(f"app=<{type(e).__name__}>")
	return ", ".join(parts)


def describeTreeInterceptor(ti: treeInterceptorHandler.TreeInterceptor | None) -> str:
	"""One line describing a tree interceptor and whether it is a ready browse mode document."""
	if ti is None:
		return "None"
	try:
		return (
			f"{type(ti).__module__}.{type(ti).__name__} "
			f"isReady={ti.isReady} passThrough={ti.passThrough} "
			f"isBrowseMode={isinstance(ti, browseMode.BrowseModeDocumentTreeInterceptor)}"
		)
	except Exception as e:  # noqa: BLE001 - see the module docstring
		return f"{type(ti).__name__} <error {e!r}>"


def textPreview(info: textInfos.TextInfo, maxLength: int = 80) -> str:
	"""The start of a TextInfo's text, quoted, with newlines shown as \\n."""
	try:
		text = info.text
	except Exception as e:  # noqa: BLE001 - see the module docstring
		return f"<text error {e!r}>"
	text = text.replace("\n", "\\n")
	return repr(text[:maxLength] + ("…" if len(text) > maxLength else ""))


def bufferOffsets(info: textInfos.TextInfo) -> textInfos.offsets.Offsets | None:
	"""The start and end offsets of a browse mode TextInfo, or None for other kinds of TextInfo.

	Uses getattr because TextInfo defines ``bookmark`` as a property without declaring its type.
	"""
	bookmark: object = getattr(info, "bookmark", None)
	return bookmark if isinstance(bookmark, textInfos.offsets.Offsets) else None


def offsets(info: textInfos.TextInfo) -> str:
	"""A TextInfo's position for the trace: its offsets if it has them, otherwise its bookmark."""
	bounds = bufferOffsets(info)
	if bounds is not None:
		return f"offsets=({bounds.startOffset},{bounds.endOffset})"
	return f"bookmark={getattr(info, 'bookmark', None)!r}"
