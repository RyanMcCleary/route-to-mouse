# Route to Mouse: text offset helpers.
# Copyright (C) 2026 Ryan McCleary
# This file is covered by the GNU General Public License, version 2 or later.
# See the file COPYING.txt for more details.

"""Pure text and offset calculations used by routing.

This module imports nothing from NVDA, so it can be unit tested without NVDA running.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import NamedTuple

_SENTENCE_END = re.compile(r"[.!?…]+[\"'”’)\]]*(?:\[[^\]\s]{1,12}\])*(?=\s|$)")
"""Where a sentence ends, for NVDA versions without sentence segmentation.

A sentence ends at ``.``, ``!``, ``?`` or ``…``,
followed by optional closing quotes or brackets and optional citation markers like ``[7]``,
then whitespace or the end of the paragraph.
"""


class Chunk(NamedTuple):
	"""A run of browse mode text that came from one IAccessible2 text object."""

	bufferOffset: int
	"""Where the run starts in the browse mode buffer, in UTF-16 code units."""
	length: int
	"""Length of the run in UTF-16 code units."""
	uniqueID: int
	"""IAccessible2 unique ID of the object the text came from."""
	ia2Offset: int
	"""Where the run starts in that object's IAccessibleText, in UTF-16 code units."""
	text: str


def utf16Len(text: str) -> int:
	"""Length of text in UTF-16 code units, which is how both browse mode and IAccessible2 count."""
	return len(text.encode("utf_16_le")) // 2


def utf16ToIndex(text: str, utf16Offset: int) -> int:
	"""The Python string index of the character at UTF-16 offset utf16Offset in text."""
	return len(text.encode("utf_16_le")[: utf16Offset * 2].decode("utf_16_le", "ignore"))


def utf16Find(haystack: str, needle: str) -> list[int]:
	"""All UTF-16 offsets at which needle occurs in haystack, including overlapping ones."""
	result: list[int] = []
	i = haystack.find(needle)
	while i >= 0:
		result.append(utf16Len(haystack[:i]))
		i = haystack.find(needle, i + 1)
	return result


def chunkFromFormat(bufferOffset: int, text: str, formatField: Mapping[str, object]) -> Chunk | None:
	"""Build a Chunk from the format field browse mode attaches to a run of text.

	:return: The chunk, or None if the run isn't tagged with its IAccessible2 origin.
	"""
	uniqueID = formatField.get("ia2TextUniqueID")
	startOffset = formatField.get("ia2TextStartOffset")
	if uniqueID is None or startOffset is None:
		return None
	try:
		ia2Offset = (
			int(str(startOffset))
			+ int(str(formatField.get("strippedCharsFromStart", 0)))
			+ int(str(formatField.get("_offsetFromStartOfNode", 0)))
		)
		return Chunk(bufferOffset, utf16Len(text), int(str(uniqueID)), ia2Offset, text)
	except ValueError:
		return None


def matchChunk(chunks: Iterable[Chunk], uniqueID: int, ia2Offset: int) -> tuple[Chunk, int] | None:
	"""Find the browse mode offset of a character given by its IAccessible2 object and offset.

	:return: The chunk containing the character and the character's buffer offset, or None.
	"""
	for chunk in chunks:
		if chunk.uniqueID == uniqueID and chunk.ia2Offset <= ia2Offset < chunk.ia2Offset + chunk.length:
			return chunk, chunk.bufferOffset + (ia2Offset - chunk.ia2Offset)
	return None


def sentenceBounds(text: str, index: int) -> tuple[int, int] | None:
	"""Find the sentence containing text[index], using a simple punctuation rule.

	Used only on NVDA versions that can't segment sentences themselves.
	Abbreviations such as "e.g. " are treated as sentence ends.

	:return: Python string indices (start, end) of the sentence without leading whitespace,
		or None if there is no text there.
	"""
	start, end = 0, len(text)
	for match in _SENTENCE_END.finditer(text):
		if match.end() <= index:
			start = match.end()
		else:
			end = match.end()
			break
	while start < end and text[start].isspace():
		start += 1
	if start >= end:
		return None
	return start, end
