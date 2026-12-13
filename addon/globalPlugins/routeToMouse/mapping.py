# Route to Mouse: map a screen point to a position in a browse mode document.
# Copyright (C) 2026 Ryan McCleary
# This file is covered by the GNU General Public License, version 2 or later.
# See the file COPYING.txt for more details.

# comInterfaces only exists once NVDA is built, so a plain NVDA source checkout (as in CI) has
# only the stub in .vscode/typings. Missing source is expected there; this file is the only user.
# pyright: reportMissingModuleSource=false

"""Map a screen point to a position in a browse mode document.

Every function takes a ``trace`` list and appends a line per decision it makes.
Routing keeps the trace for the diagnostic report (NVDA+shift+numpadPlus),
so a tester can say exactly what went wrong.
Nothing here speaks or moves anything; the caller acts on the result.

Kept free of GlobalPlugin state so it can later move into NVDA core
(BrowseModeDocumentTreeInterceptor and the gecko_ia2 virtual buffer).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import addonHandler
import api
import browseMode
import controlTypes
import locationHelper
import textInfos
import textInfos.offsets
import treeInterceptorHandler
from comInterfaces import IAccessible2Lib as IA2
from comtypes import COMError
from logHandler import log
from NVDAObjects import NVDAObject

from .textOffsets import (
	Chunk,
	chunkFromFormat,
	matchChunk,
	sentenceBounds,
	utf16Find,
	utf16Len,
	utf16ToIndex,
)
from .tracing import bufferOffsets, describe, describeTreeInterceptor, offsets, textPreview

addonHandler.initTranslation()

MAX_ANCESTORS = 15
"""How far up the object tree to look before giving up."""

HIT_TEST_RETRIES = 6
"""How many times to ask for the object under the mouse before giving up."""

HIT_TEST_RETRY_DELAY = 0.03
"""Seconds to wait between hit test attempts."""

READ_MODES = ("word", "line", "sentence")
"""What can be read after routing, in the order the cycle command steps through them."""


class RoutingError(Exception):
	"""Routing was refused. The message is translated and meant to be spoken."""


@dataclass
class RouteResult:
	"""Where routing should put the caret, and what to read."""

	treeInterceptor: browseMode.BrowseModeDocumentTreeInterceptor
	caret: textInfos.TextInfo
	"""Collapsed position where the caret should go."""
	sentence: textInfos.TextInfo | None = None
	"""The sentence to read, or None to read from the caret to the end of the line."""


# --- Typed access to properties NVDA doesn't declare ---------------------------------------------


def location(obj: NVDAObject) -> locationHelper.RectLTWH | None:
	"""``obj.location``, which NVDAObject defines as a property without declaring its type."""
	loc: locationHelper.RectLTWH | None = getattr(obj, "location", None)
	return loc


def _ia2UniqueID(obj: NVDAObject) -> int | None:
	"""``obj.IA2UniqueID``, which only IAccessible objects have."""
	uniqueID = getattr(obj, "IA2UniqueID", None)
	return uniqueID if isinstance(uniqueID, int) else None


def _iAccessibleText(obj: NVDAObject) -> Any:
	"""obj's IAccessibleText COM pointer, or None if it has none.

	Typed Any because comtypes COM pointers are untyped.
	"""
	return getattr(obj, "IAccessibleTextObject", None)


# --- Hit testing ---------------------------------------------------------------------------------


def hitTest(x: int, y: int, trace: list[str]) -> NVDAObject | None:
	"""The deepest object at (x, y), or None if there is no reliable answer.

	Chromium sometimes answers from a cache (the document root,
	or the previous hit result even after scrolling),
	so retry until the result actually contains the point.
	"""
	point = locationHelper.Point(x, y)
	start = time.perf_counter()
	for attempt in range(HIT_TEST_RETRIES):
		try:
			obj = api.getDesktopObject().objectFromPoint(x, y)
		except COMError as e:
			obj = None
			trace.append(f"objectFromPoint attempt {attempt} failed: {e!r}")
		loc = location(obj) if obj is not None else None
		containsPoint = loc is not None and point in loc
		role = obj.role if obj is not None else None
		trace.append(
			f"hit test attempt {attempt} (+{(time.perf_counter() - start) * 1000:.0f}ms): "
			+ f"role={getattr(role, 'name', role)} location={loc} containsPoint={containsPoint}",
		)
		if obj is not None and role != controlTypes.Role.DOCUMENT and containsPoint:
			trace.append(f"hit: {describe(obj)}")
			return obj
		time.sleep(HIT_TEST_RETRY_DELAY)
	trace.append("hit test never returned an object containing the point")
	return None


def treeInterceptorAt(
	obj: NVDAObject | None,
	trace: list[str],
) -> treeInterceptorHandler.TreeInterceptor | None:
	"""The tree interceptor containing obj, or failing that, the focus's."""
	focusTI = api.getFocusObject().treeInterceptor
	objTI = treeInterceptorHandler.getTreeInterceptor(obj) if obj is not None else None
	trace.append(f"focus.treeInterceptor: {describeTreeInterceptor(focusTI)}")
	trace.append(
		f"treeInterceptor containing hit: {describeTreeInterceptor(objTI)} sameAsFocusTI={objTI is focusTI}",
	)
	return objTI or focusTI


def mapToBuffer(
	ti: browseMode.BrowseModeDocumentTreeInterceptor,
	obj: NVDAObject,
	trace: list[str],
) -> tuple[textInfos.TextInfo, NVDAObject] | None:
	"""Find the nearest of obj and its ancestors that the browse mode document contains.

	Static text leaves aren't in the browse mode buffer themselves,
	so this usually finds the paragraph or link containing them.

	:return: The TextInfo covering that object, and the object; or None.
	"""
	cur: NVDAObject | None = obj
	for level in range(MAX_ANCESTORS):
		if cur is None:
			trace.append(f"  level {level}: reached None")
			break
		try:
			info = ti.makeTextInfo(cur)
		except LookupError:
			trace.append(f"  level {level}: not in the document :: {describe(cur)}")
			if cur == ti.rootNVDAObject:
				trace.append("  reached document root without success")
				break
			cur = cur.parent
			continue
		trace.append(f"  level {level}: OK {offsets(info)} text={textPreview(info)} :: {describe(cur)}")
		return info, cur
	return None


# --- Precise (character level) mapping via IAccessible2 ------------------------------------------


def _offsetAtPoint(obj: NVDAObject, x: int, y: int, trace: list[str]) -> tuple[int, bool] | None:
	"""Ask the browser which character of obj's IAccessibleText is at (x, y).

	:return: The character's offset, and whether its on-screen box contains the point;
		or None if there is no usable character.
	"""
	textObj = _iAccessibleText(obj)
	if textObj is None:
		trace.append(f"    {describe(obj)}: no IAccessibleText")
		return None
	try:
		nChars: int = textObj.nCharacters
		offset: int = textObj.OffsetAtPoint(x, y, IA2.IA2_COORDTYPE_SCREEN_RELATIVE)
	except COMError as e:
		trace.append(f"    OffsetAtPoint failed: {e!r}")
		return None
	if offset < 0 or offset >= nChars:
		trace.append(f"    OffsetAtPoint={offset} (nCharacters={nChars}): no character")
		return None
	extents = _charExtents(obj, offset)
	contains = extents is not None and locationHelper.Point(x, y) in extents
	trace.append(
		f"    OffsetAtPoint={offset} char={_ia2Text(obj, offset, offset + 1)!r} nCharacters={nChars} "
		+ f"extents={extents} containsPoint={contains}",
	)
	# Chromium returns 0 rather than -1 when there is no character at the point.
	if offset == 0 and not contains:
		trace.append("    rejecting offset 0: its extents don't contain the point (Chromium 'no character')")
		return None
	return offset, contains


def _ia2Text(obj: NVDAObject, start: int = 0, end: int | None = None) -> str | None:
	"""Text of obj's IAccessibleText from start to end (default: the end), or None if unavailable."""
	textObj = _iAccessibleText(obj)
	if textObj is None:
		return None
	try:
		stop: int = textObj.nCharacters if end is None else end
		text: str = textObj.text(start, stop) if stop > start else ""
	except COMError:
		return None
	return text


def _charExtents(obj: NVDAObject, offset: int) -> locationHelper.RectLTWH | None:
	"""Screen rectangle of the character at offset in obj's IAccessibleText, or None."""
	textObj = _iAccessibleText(obj)
	if textObj is None:
		return None
	try:
		return locationHelper.RectLTWH(*textObj.characterExtents(offset, IA2.IA2_COORDTYPE_SCREEN_RELATIVE))
	except COMError:
		return None


def _collectChunks(rangeInfo: textInfos.TextInfo) -> list[Chunk]:
	"""The runs of text in rangeInfo, with the IAccessible2 object and offset each came from."""
	bounds = bufferOffsets(rangeInfo)
	if bounds is None:
		return []
	bufferOffset = bounds.startOffset
	currentFormat: textInfos.FormatField | None = None
	chunks: list[Chunk] = []
	for field in rangeInfo.getTextWithFields():
		if isinstance(field, textInfos.FieldCommand):
			if field.command == "formatChange" and isinstance(field.field, textInfos.FormatField):
				currentFormat = field.field
			continue
		if currentFormat is not None and (chunk := chunkFromFormat(bufferOffset, field, currentFormat)):
			chunks.append(chunk)
		bufferOffset += utf16Len(field)
		currentFormat = None
	return chunks


def _logChunks(chunks: list[Chunk], trace: list[str]) -> None:
	trace.append("    chunks in range:")
	for c in chunks[:15]:
		trace.append(
			f"      buf={c.bufferOffset} len={c.length} id={c.uniqueID} ia2Start={c.ia2Offset} text={c.text[:30]!r}",
		)
	if len(chunks) > 15:
		trace.append(f"      … {len(chunks) - 15} more")


def _textChildStartInParent(
	child: NVDAObject,
	parent: NVDAObject,
	childOffset: int,
	trace: list[str],
) -> int | None:
	"""Offset in parent's IAccessibleText where a static text child's text starts.

	Chromium's hypertext includes static text children's text inline.
	Find the child's text in the parent's text;
	if it occurs more than once, pick the occurrence whose character at childOffset
	has the same on-screen box as the child's character.
	Two or three cross-process calls, rather than walking the children.
	"""
	parentText = _ia2Text(parent)
	childText = _ia2Text(child)
	if parentText is None or not childText:
		trace.append("    parent or child has no IA2 text")
		return None
	candidates = utf16Find(parentText, childText)
	if not candidates:
		trace.append(f"    child text {childText[:30]!r} not found in parent text")
		return None
	if len(candidates) == 1:
		trace.append(f"    child text found once in parent, at {candidates[0]}")
		return candidates[0]
	want = _charExtents(child, childOffset)
	for c in candidates:
		if want is not None and _charExtents(parent, c + childOffset) == want:
			trace.append(f"    child text occurs {len(candidates)}x; picked {c} by matching extents")
			return c
	trace.append(f"    child text occurs {len(candidates)}x and no extents matched")
	return None


def _embeddedChildStartInParent(child: NVDAObject, trace: list[str]) -> int | None:
	"""Offset of the object replacement character that stands for a non-text child in its parent's text."""
	iAccessible: Any = getattr(child, "IAccessibleObject", None)  # comtypes COM pointer
	if iAccessible is None:
		trace.append("    child is not an IAccessible object")
		return None
	try:
		startIndex: int = iAccessible.QueryInterface(IA2.IAccessibleHyperlink).startIndex
	except COMError as e:
		trace.append(f"    no IAccessibleHyperlink on child: {e!r}")
		return None
	trace.append(f"    embedded child at parent offset {startIndex} (IAccessibleHyperlink)")
	return startIndex


def _textLeafAtPoint(hit: NVDAObject, x: int, y: int, trace: list[str]) -> tuple[NVDAObject, int] | None:
	"""The text leaf and character offset under (x, y).

	Chromium hit tests a static text by its bounding box, which for wrapped text spans lines it
	doesn't occupy (for example, text starting mid-line after a link).
	If the character Chromium reports isn't actually under the point,
	try the leaf's static text siblings instead.
	"""
	found = _offsetAtPoint(hit, x, y, trace)
	if found is not None and found[1]:
		return hit, found[0]
	parent = hit.parent
	if parent is None or hit.role != controlTypes.Role.STATICTEXT:
		return None
	trace.append("    hit character isn't under the point; trying sibling text runs")
	point = locationHelper.Point(x, y)
	for sibling in parent.children:
		if sibling == hit or sibling.role != controlTypes.Role.STATICTEXT:
			continue
		loc = location(sibling)
		if loc is None or point not in loc:
			continue
		trace.append(f"    sibling {describe(sibling)}")
		found = _offsetAtPoint(sibling, x, y, trace)
		if found is not None and found[1]:
			return sibling, found[0]
	trace.append("    no sibling has a character under the point")
	return None


def preciseCaret(
	ti: browseMode.BrowseModeDocumentTreeInterceptor,
	hit: NVDAObject,
	mapped: NVDAObject,
	rangeInfo: textInfos.TextInfo,
	point: tuple[int, int],
	trace: list[str],
) -> textInfos.TextInfo | None:
	"""Map the point to a character in the browse mode buffer.

	Only a text leaf is asked for its offset at the point:
	Chromium answers OffsetAtPoint on an ancestor with the leaf-relative offset,
	so ancestors' answers are wrong.
	The leaf offset is translated up the tree one parent at a time,
	and matched against the buffer's tagged chunks at each level.

	:param mapped: The ancestor of hit that mapToBuffer found; the search stops there.
	:param rangeInfo: The TextInfo covering mapped.
	:return: A collapsed TextInfo at the character, or None.
	"""
	trace.append("precise mapping:")
	start = time.perf_counter()

	def elapsed() -> str:
		return f"{(time.perf_counter() - start) * 1000:.0f}ms"

	leaf = _textLeafAtPoint(hit, *point, trace)
	if leaf is None:
		trace.append(f"  precise mapping failed after {elapsed()}")
		return None
	obj, offset = leaf
	tHit = elapsed()
	chunks = _collectChunks(rangeInfo)
	trace.append(f"  OffsetAtPoint done at {tHit}; collected {len(chunks)} chunks at {elapsed()}")
	for _level in range(MAX_ANCESTORS):
		uniqueID = _ia2UniqueID(obj)
		match = matchChunk(chunks, uniqueID, offset) if uniqueID is not None else None
		if match is not None:
			chunk, bufferOffset = match
			trace.append(
				f"    matched chunk buf={chunk.bufferOffset} len={chunk.length} ia2Start={chunk.ia2Offset} "
				+ f"text={chunk.text[:40]!r} -> buffer offset {bufferOffset}",
			)
			trace.append(f"  precise mapping took {elapsed()}")
			return ti.makeTextInfo(textInfos.offsets.Offsets(bufferOffset, bufferOffset))
		parent = obj.parent
		if obj == mapped or parent is None:
			break
		if obj.role == controlTypes.Role.STATICTEXT:
			childStart = _textChildStartInParent(obj, parent, offset, trace)
			parentOffset = None if childStart is None else childStart + offset
		else:
			parentOffset = _embeddedChildStartInParent(obj, trace)
		if parentOffset is None:
			break
		obj, offset = parent, parentOffset
		trace.append(f"  up to {describe(obj)} offset={offset}")
	_logChunks(chunks, trace)
	trace.append(f"  precise mapping failed after {elapsed()}")
	return None


def sentenceAt(
	ti: browseMode.BrowseModeDocumentTreeInterceptor,
	target: textInfos.TextInfo,
	trace: list[str],
) -> textInfos.TextInfo | None:
	"""The sentence containing the collapsed position target, within its paragraph; or None.

	NVDA 2026.3 and later segment sentences themselves (ICU, UAX #29) through UNIT_SENTENCE.
	Older versions raise NotImplementedError, and a simple punctuation rule is used instead.
	"""
	try:
		info = target.copy()
		info.expand(textInfos.UNIT_SENTENCE)
		if not info.isCollapsed:
			trace.append(f"sentence via NVDA UNIT_SENTENCE: {offsets(info)} {textPreview(info)}")
			return info
	except NotImplementedError:
		trace.append("UNIT_SENTENCE not supported by this NVDA; using punctuation rule")
	para = target.copy()
	para.expand(textInfos.UNIT_PARAGRAPH)
	paraBounds = bufferOffsets(para)
	targetBounds = bufferOffsets(target)
	if paraBounds is None or targetBounds is None:
		return None
	text = para.text
	paraStart = paraBounds.startOffset
	bounds = sentenceBounds(
		text,
		utf16ToIndex(text, targetBounds.startOffset - paraStart),
	)
	if bounds is None:
		return None
	start, end = bounds
	info = ti.makeTextInfo(
		textInfos.offsets.Offsets(
			paraStart + utf16Len(text[:start]),
			paraStart + utf16Len(text[:end]),
		),
	)
	trace.append(f"sentence in paragraph {offsets(para)}: {offsets(info)} {textPreview(info)}")
	return info


# --- Entry point ---------------------------------------------------------------------------------


def resolve(x: int, y: int, readMode: str, snapToWord: bool, trace: list[str]) -> RouteResult:
	"""Work out where the browse mode caret should go for screen point (x, y).

	Changes nothing.

	:raises RoutingError: If routing should be refused. The message is meant to be spoken.
	"""
	trace.append(f"=== route to ({x},{y}) readMode={readMode} snapToWord={snapToWord} ===")
	hit = hitTest(x, y, trace)
	if hit is None:
		# Translators: reported when nothing usable is under the mouse pointer.
		raise RoutingError(_("Nothing under the mouse"))
	ti = _readyDocumentAt(hit, trace)
	trace.append(f"mapping hit object into {type(ti).__name__}:")
	mapped = mapToBuffer(ti, hit, trace)
	if mapped is None:
		# Translators: reported when the object under the mouse can't be found in the document.
		raise RoutingError(_("Could not find mouse position in document"))
	rangeInfo, mappedObj = mapped
	trace.append(f"mapped to: {describe(mappedObj)}")
	if mappedObj == ti.rootNVDAObject:
		trace.append("abort: only the document root is under the mouse; refusing to route to top of page")
		raise RoutingError(_("Nothing under the mouse"))
	caret = _preciseCaretOrNone(ti, hit, mappedObj, rangeInfo, (x, y), trace)
	isPrecise = caret is not None
	if caret is None:
		_refuseHugeFallback(ti, mappedObj, trace)
		trace.append("falling back to start of mapped object")
		caret = rangeInfo.copy()
	elif snapToWord:
		caret.expand(textInfos.UNIT_WORD)
		trace.append(f"snapping to word {offsets(caret)} {caret.text!r}")
	caret.collapse()
	sentence = None
	# Without a precise position there is no particular sentence under the mouse.
	if readMode == "sentence" and isPrecise:
		sentence = sentenceAt(ti, caret, trace)
		if sentence is None:
			trace.append("sentence mode: no sentence found; staying put")
		else:
			caret = sentence.copy()
			caret.collapse()
			trace.append(f"sentence mode: moving caret to sentence start {offsets(caret)}")
	return RouteResult(treeInterceptor=ti, caret=caret, sentence=sentence)


def _readyDocumentAt(hit: NVDAObject, trace: list[str]) -> browseMode.BrowseModeDocumentTreeInterceptor:
	"""The browse mode document containing hit.

	:raises RoutingError: If there is none, or it hasn't finished loading.
	"""
	ti = treeInterceptorAt(hit, trace)
	if not isinstance(ti, browseMode.BrowseModeDocumentTreeInterceptor):
		# Translators: reported when the mouse is not over a document that has browse mode.
		raise RoutingError(_("Not in a browse mode document"))
	if not ti.isReady:
		# Translators: reported when the document under the mouse has not finished loading.
		raise RoutingError(_("Document not ready"))
	return ti


def _preciseCaretOrNone(
	ti: browseMode.BrowseModeDocumentTreeInterceptor,
	hit: NVDAObject,
	mapped: NVDAObject,
	rangeInfo: textInfos.TextInfo,
	point: tuple[int, int],
	trace: list[str],
) -> textInfos.TextInfo | None:
	"""preciseCaret, but returning None if it fails unexpectedly.

	Precise mapping is an improvement on routing to the start of the paragraph,
	and relies on browser behaviour that varies,
	so an unexpected error here falls back to the paragraph rather than refusing to route.
	The error is logged at debug level and recorded in the trace.
	"""
	try:
		caret = preciseCaret(ti, hit, mapped, rangeInfo, point, trace)
	except Exception as e:  # noqa: BLE001 - see the docstring
		log.debugWarning("Precise routing failed; falling back to the paragraph", exc_info=True)
		trace.append(f"precise mapping raised {e!r}")
		return None
	if caret is not None:
		char = caret.copy()
		char.expand(textInfos.UNIT_CHARACTER)
		trace.append(f"precise target: {offsets(caret)} char={char.text!r}")
	return caret


def _refuseHugeFallback(
	ti: browseMode.BrowseModeDocumentTreeInterceptor,
	mapped: NVDAObject,
	trace: list[str],
) -> None:
	"""Refuse to fall back to the start of an object taller than the window.

	When the mouse is over blank space, the object found is a large container,
	such as a whole article section, and its start is somewhere unrelated to the mouse.

	:raises RoutingError: If mapped is taller than the document's window.
	"""
	mappedLoc = location(mapped)
	rootLoc = location(ti.rootNVDAObject)
	if mappedLoc is not None and rootLoc is not None and mappedLoc.height > rootLoc.height:
		trace.append(
			"abort: no text under the mouse and mapped object is taller than the viewport "
			+ f"({mappedLoc.height} > {rootLoc.height}); not jumping to its start",
		)
		# Translators: reported when the mouse is over blank space rather than text.
		raise RoutingError(_("No text under the mouse"))
