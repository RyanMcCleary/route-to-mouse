# Route to Mouse: map a screen point to a position in a browse mode document.
# Copyright (C) 2026 Ryan McCleary
# This file is covered by the GNU General Public License, version 2 or later.
# See the file COPYING.txt for more details.

# comInterfaces only exists once NVDA is built, so a plain NVDA source checkout (as in CI) has
# only the stub in .vscode/typings. Missing source is expected there; this file is the only user.
# pyright: reportMissingModuleSource=false

"""Map a screen point to a position in a browse mode document.

Nothing here speaks or moves anything; the caller acts on the result.
When routing falls back or fails, the reason is logged at debug level.

Kept free of GlobalPlugin state so it can later move into NVDA core
(BrowseModeDocumentTreeInterceptor and the gecko_ia2 virtual buffer).
"""

from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass
from typing import Any, cast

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
from textUtils import WideStringOffsetConverter

from .textOffsets import Chunk, chunkFromFormat, findAll, matchChunk, sentenceBounds

addonHandler.initTranslation()

MAX_ANCESTORS = 15
"""How far up the object tree to look before giving up."""

HIT_TEST_RETRIES = 6
"""How many times to ask for the object under the mouse before giving up."""

HIT_TEST_RETRY_DELAY = 0.03
"""Seconds to wait between hit test attempts."""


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


def _bufferOffsets(info: textInfos.TextInfo) -> textInfos.offsets.Offsets | None:
	"""The start and end offsets of a browse mode TextInfo, or None for other kinds of TextInfo.

	Uses getattr because TextInfo defines ``bookmark`` as a property without declaring its type.
	"""
	bookmark: object = getattr(info, "bookmark", None)
	return bookmark if isinstance(bookmark, textInfos.offsets.Offsets) else None


def _utf16Offset(converter: WideStringOffsetConverter, index: int) -> int:
	"""The UTF-16 offset of Python string index ``index`` in the converter's text.

	``strToEncodedOffsets`` is declared as returning ``int | tuple[int, int]``,
	but always returns an int when given no end.
	"""
	return cast(int, converter.strToEncodedOffsets(index))


# --- Hit testing ---------------------------------------------------------------------------------


def _hitTest(x: int, y: int) -> NVDAObject | None:
	"""The deepest object at (x, y), or None if there is no reliable answer.

	Chromium sometimes answers from a cache (the document root,
	or the previous hit result even after scrolling),
	so retry until the result actually contains the point.
	"""
	point = locationHelper.Point(x, y)
	for _attempt in range(HIT_TEST_RETRIES):
		try:
			obj = api.getDesktopObject().objectFromPoint(x, y)
		except COMError:
			obj = None
		if obj is not None and obj.role != controlTypes.Role.DOCUMENT:
			loc = location(obj)
			if loc is not None and point in loc:
				return obj
		time.sleep(HIT_TEST_RETRY_DELAY)
	log.debug(f"No object containing ({x},{y}) after {HIT_TEST_RETRIES} hit tests")
	return None


def _treeInterceptorAt(obj: NVDAObject) -> treeInterceptorHandler.TreeInterceptor | None:
	"""The tree interceptor containing obj, or failing that, the focus's."""
	return treeInterceptorHandler.getTreeInterceptor(obj) or api.getFocusObject().treeInterceptor


def _mapToBuffer(
	ti: browseMode.BrowseModeDocumentTreeInterceptor,
	obj: NVDAObject,
) -> tuple[textInfos.TextInfo, NVDAObject] | None:
	"""Find the nearest of obj and its ancestors that the browse mode document contains.

	Static text leaves aren't in the browse mode buffer themselves,
	so this usually finds the paragraph or link containing them.

	:return: The TextInfo covering that object, and the object; or None.
	"""
	cur: NVDAObject | None = obj
	for _level in range(MAX_ANCESTORS):
		if cur is None:
			break
		try:
			return ti.makeTextInfo(cur), cur
		except LookupError:
			if cur == ti.rootNVDAObject:
				break
			cur = cur.parent
	return None


# --- Precise (character level) mapping via IAccessible2 ------------------------------------------


def _offsetAtPoint(obj: NVDAObject, x: int, y: int) -> tuple[int, bool] | None:
	"""Ask the browser which character of obj's IAccessibleText is at (x, y).

	:return: The character's offset, and whether its on-screen box contains the point;
		or None if there is no usable character.
	"""
	textObj = _iAccessibleText(obj)
	if textObj is None:
		return None
	try:
		nChars: int = textObj.nCharacters
		offset: int = textObj.OffsetAtPoint(x, y, IA2.IA2_COORDTYPE_SCREEN_RELATIVE)
	except COMError:
		log.debug("IAccessibleText OffsetAtPoint failed", exc_info=True)
		return None
	if offset < 0 or offset >= nChars:
		return None
	extents = _charExtents(obj, offset)
	contains = extents is not None and locationHelper.Point(x, y) in extents
	# Chromium returns 0 rather than -1 when there is no character at the point.
	if offset == 0 and not contains:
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
	bounds = _bufferOffsets(rangeInfo)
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
		length = WideStringOffsetConverter(field).encodedStringLength
		if currentFormat is not None and (
			chunk := chunkFromFormat(bufferOffset, field, length, currentFormat)
		):
			chunks.append(chunk)
		bufferOffset += length
		currentFormat = None
	return chunks


def _textChildStartInParent(child: NVDAObject, parent: NVDAObject, childOffset: int) -> int | None:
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
		return None
	converter = WideStringOffsetConverter(parentText)
	candidates = [_utf16Offset(converter, i) for i in findAll(parentText, childText)]
	if not candidates:
		log.debug("Static text not found in its parent's text")
		return None
	if len(candidates) == 1:
		return candidates[0]
	want = _charExtents(child, childOffset)
	if want is not None:
		for c in candidates:
			if _charExtents(parent, c + childOffset) == want:
				return c
	log.debug(f"Static text occurs {len(candidates)} times in its parent, and none matched on screen")
	return None


def _embeddedChildStartInParent(child: NVDAObject) -> int | None:
	"""Offset of the object replacement character that stands for a non-text child in its parent's text."""
	iAccessible: Any = getattr(child, "IAccessibleObject", None)  # comtypes COM pointer
	if iAccessible is None:
		return None
	try:
		startIndex: int = iAccessible.QueryInterface(IA2.IAccessibleHyperlink).startIndex
	except COMError:
		log.debug("Embedded child has no IAccessibleHyperlink")
		return None
	return startIndex


def _textLeafAtPoint(hit: NVDAObject, x: int, y: int) -> tuple[NVDAObject, int] | None:
	"""The text leaf and character offset under (x, y).

	Chromium hit tests a static text by its bounding box, which for wrapped text spans lines it
	doesn't occupy (for example, text starting mid-line after a link).
	If the character Chromium reports isn't actually under the point,
	try the leaf's static text siblings instead.
	"""
	found = _offsetAtPoint(hit, x, y)
	if found is not None and found[1]:
		return hit, found[0]
	parent = hit.parent
	if parent is None or hit.role != controlTypes.Role.STATICTEXT:
		return None
	point = locationHelper.Point(x, y)
	for sibling in parent.children:
		if sibling == hit or sibling.role != controlTypes.Role.STATICTEXT:
			continue
		loc = location(sibling)
		if loc is None or point not in loc:
			continue
		found = _offsetAtPoint(sibling, x, y)
		if found is not None and found[1]:
			return sibling, found[0]
	return None


def preciseCaret(
	ti: browseMode.BrowseModeDocumentTreeInterceptor,
	hit: NVDAObject,
	mapped: NVDAObject,
	rangeInfo: textInfos.TextInfo,
	point: tuple[int, int],
) -> textInfos.TextInfo | None:
	"""Map the point to a character in the browse mode buffer.

	Only a text leaf is asked for its offset at the point:
	Chromium answers OffsetAtPoint on an ancestor with the leaf-relative offset,
	so ancestors' answers are wrong.
	The leaf offset is translated up the tree one parent at a time,
	and matched against the buffer's tagged chunks at each level.

	:param mapped: The ancestor of hit that _mapToBuffer found; the search stops there.
	:param rangeInfo: The TextInfo covering mapped.
	:return: A collapsed TextInfo at the character, or None.
	"""
	leaf = _textLeafAtPoint(hit, *point)
	if leaf is None:
		log.debug("No character under the mouse")
		return None
	obj, offset = leaf
	chunks = _collectChunks(rangeInfo)
	for _level in range(MAX_ANCESTORS):
		uniqueID = _ia2UniqueID(obj)
		match = matchChunk(chunks, uniqueID, offset) if uniqueID is not None else None
		if match is not None:
			_, bufferOffset = match
			return ti.makeTextInfo(textInfos.offsets.Offsets(bufferOffset, bufferOffset))
		parent = obj.parent
		if obj == mapped or parent is None:
			break
		if obj.role == controlTypes.Role.STATICTEXT:
			childStart = _textChildStartInParent(obj, parent, offset)
			parentOffset = None if childStart is None else childStart + offset
		else:
			parentOffset = _embeddedChildStartInParent(obj)
		if parentOffset is None:
			break
		obj, offset = parent, parentOffset
	log.debug(f"No browse mode text matched the character under the mouse ({len(chunks)} text runs)")
	return None


def sentenceAt(
	ti: browseMode.BrowseModeDocumentTreeInterceptor,
	target: textInfos.TextInfo,
) -> textInfos.TextInfo | None:
	"""The sentence containing the collapsed position target, within its paragraph; or None.

	NVDA 2026.3 and later segment sentences themselves (ICU, UAX #29) through UNIT_SENTENCE.
	Older versions raise NotImplementedError, and a simple punctuation rule is used instead.
	"""
	with contextlib.suppress(NotImplementedError):
		info = target.copy()
		info.expand(textInfos.UNIT_SENTENCE)
		if not info.isCollapsed:
			return info
	para = target.copy()
	para.expand(textInfos.UNIT_PARAGRAPH)
	paraBounds = _bufferOffsets(para)
	targetBounds = _bufferOffsets(target)
	if paraBounds is None or targetBounds is None:
		return None
	text = para.text
	paraStart = paraBounds.startOffset
	converter = WideStringOffsetConverter(text)
	targetOffset = targetBounds.startOffset - paraStart
	targetIndex, _ = converter.encodedToStrOffsets(targetOffset, targetOffset)
	bounds = sentenceBounds(text, targetIndex)
	if bounds is None:
		return None
	start, end = bounds
	return ti.makeTextInfo(
		textInfos.offsets.Offsets(
			paraStart + _utf16Offset(converter, start),
			paraStart + _utf16Offset(converter, end),
		),
	)


# --- Entry point ---------------------------------------------------------------------------------


def resolve(x: int, y: int, readMode: str, snapToWord: bool) -> RouteResult:
	"""Work out where the browse mode caret should go for screen point (x, y).

	Changes nothing.

	:raises RoutingError: If routing should be refused. The message is meant to be spoken.
	"""
	hit = _hitTest(x, y)
	if hit is None:
		# Translators: reported when nothing usable is under the mouse pointer.
		raise RoutingError(_("Nothing under the mouse"))
	ti = _readyDocumentAt(hit)
	mapped = _mapToBuffer(ti, hit)
	if mapped is None:
		# Translators: reported when the object under the mouse can't be found in the document.
		raise RoutingError(_("Could not find mouse position in document"))
	rangeInfo, mappedObj = mapped
	# Only the document itself is under the mouse; its start is the top of the page.
	if mappedObj == ti.rootNVDAObject:
		raise RoutingError(_("Nothing under the mouse"))
	caret = _preciseCaretOrNone(ti, hit, mappedObj, rangeInfo, (x, y))
	isPrecise = caret is not None
	if caret is None:
		_refuseHugeFallback(ti, mappedObj)
		log.debug(f"Routing to the start of the {mappedObj.role.name} under the mouse")
		caret = rangeInfo.copy()
	elif snapToWord:
		caret.expand(textInfos.UNIT_WORD)
	caret.collapse()
	sentence = None
	# Without a precise position there is no particular sentence under the mouse.
	if readMode == "sentence" and isPrecise:
		sentence = sentenceAt(ti, caret)
		if sentence is not None:
			caret = sentence.copy()
			caret.collapse()
	_logRoute(x, y, hit, caret, isPrecise)
	return RouteResult(treeInterceptor=ti, caret=caret, sentence=sentence)


def _logRoute(x: int, y: int, hit: NVDAObject, caret: textInfos.TextInfo, isPrecise: bool) -> None:
	"""Log one line summarizing a routing attempt, to find it in a tester's log."""
	if not log.isEnabledFor(log.DEBUG):
		return
	appName = getattr(hit.appModule, "appName", None)
	bounds = _bufferOffsets(caret)
	position = bounds.startOffset if bounds is not None else None
	how = "the character under the mouse" if isPrecise else "the start of the element"
	log.debug(
		f"Routing to the mouse at ({x},{y}): hit {hit.role.name} ({type(hit).__name__} in {appName}); "
		+ f"moving to {how}, buffer offset {position}",
	)


def _readyDocumentAt(hit: NVDAObject) -> browseMode.BrowseModeDocumentTreeInterceptor:
	"""The browse mode document containing hit.

	:raises RoutingError: If there is none, or it hasn't finished loading.
	"""
	ti = _treeInterceptorAt(hit)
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
) -> textInfos.TextInfo | None:
	"""preciseCaret, but returning None if it fails unexpectedly.

	Precise mapping is an improvement on routing to the start of the paragraph,
	and relies on browser behaviour that varies,
	so an unexpected error here falls back to the paragraph rather than refusing to route.
	The error is logged at debug level.
	"""
	try:
		return preciseCaret(ti, hit, mapped, rangeInfo, point)
	except Exception:  # noqa: BLE001 - see the docstring
		log.debugWarning("Precise routing failed; falling back to the paragraph", exc_info=True)
		return None


def _refuseHugeFallback(ti: browseMode.BrowseModeDocumentTreeInterceptor, mapped: NVDAObject) -> None:
	"""Refuse to fall back to the start of an object taller than the window.

	When the mouse is over blank space, the object found is a large container,
	such as a whole article section, and its start is somewhere unrelated to the mouse.

	:raises RoutingError: If mapped is taller than the document's window.
	"""
	mappedLoc = location(mapped)
	rootLoc = location(ti.rootNVDAObject)
	if mappedLoc is not None and rootLoc is not None and mappedLoc.height > rootLoc.height:
		# Translators: reported when the mouse is over blank space rather than text.
		raise RoutingError(_("No text under the mouse"))
