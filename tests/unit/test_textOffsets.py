# Route to Mouse: tests for text offset helpers.
# Copyright (C) 2026 Ryan McCleary
# This file is covered by the GNU General Public License, version 2 or later.
# See the file COPYING.txt for more details.

"""Tests for the textOffsets module."""

import unittest

from routeToMouse.textOffsets import (
	Chunk,
	chunkFromFormat,
	matchChunk,
	sentenceBounds,
	utf16Find,
	utf16Len,
	utf16ToIndex,
)

_EMOJI = "\U0001f600"
"""A character outside the Basic Multilingual Plane, which takes two UTF-16 code units."""


class TestUtf16(unittest.TestCase):
	def test_lenCountsSurrogatePairsAsTwo(self) -> None:
		self.assertEqual(utf16Len("abc"), 3)
		self.assertEqual(utf16Len(f"a{_EMOJI}b"), 4)
		self.assertEqual(utf16Len(""), 0)

	def test_toIndexSkipsSurrogatePairs(self) -> None:
		text = f"a{_EMOJI}bc"
		self.assertEqual(utf16ToIndex(text, 0), 0)
		self.assertEqual(utf16ToIndex(text, 1), 1)
		# UTF-16 offset 3 is "b", which is Python index 2.
		self.assertEqual(utf16ToIndex(text, 3), 2)
		self.assertEqual(utf16ToIndex(text, 4), 3)

	def test_findReturnsUtf16OffsetsIncludingOverlaps(self) -> None:
		self.assertEqual(utf16Find("aaa", "aa"), [0, 1])
		self.assertEqual(utf16Find(f"{_EMOJI} the the", "the"), [3, 7])
		self.assertEqual(utf16Find("abc", "x"), [])


class TestChunkFromFormat(unittest.TestCase):
	def test_untaggedTextIsNotAChunk(self) -> None:
		self.assertIsNone(chunkFromFormat(0, "text", {}))
		self.assertIsNone(chunkFromFormat(0, "text", {"ia2TextUniqueID": "-5"}))

	def test_ia2OffsetIncludesStrippedAndNodeOffsets(self) -> None:
		chunk = chunkFromFormat(
			100,
			"text",
			{
				"ia2TextUniqueID": "-5",
				"ia2TextStartOffset": "10",
				"strippedCharsFromStart": "2",
				"_offsetFromStartOfNode": "3",
			},
		)
		self.assertEqual(chunk, Chunk(100, 4, -5, 15, "text"))

	def test_lengthIsInUtf16CodeUnits(self) -> None:
		chunk = chunkFromFormat(0, _EMOJI, {"ia2TextUniqueID": 1, "ia2TextStartOffset": 0})
		self.assertIsNotNone(chunk)
		assert chunk is not None
		self.assertEqual(chunk.length, 2)

	def test_malformedNumbersAreNotAChunk(self) -> None:
		self.assertIsNone(chunkFromFormat(0, "text", {"ia2TextUniqueID": "x", "ia2TextStartOffset": "0"}))


class TestMatchChunk(unittest.TestCase):
	# A paragraph (ID 1) whose text is interrupted by a link (ID 2) after 10 characters.
	# The link takes one object replacement character in the paragraph's IAccessible2 text.
	_CHUNKS = (
		Chunk(bufferOffset=100, length=10, uniqueID=1, ia2Offset=0, text="Paragraph "),
		Chunk(bufferOffset=110, length=4, uniqueID=2, ia2Offset=0, text="link"),
		Chunk(bufferOffset=114, length=6, uniqueID=1, ia2Offset=11, text=" after"),
	)

	def test_matchesWithinTheRightRun(self) -> None:
		self.assertEqual(matchChunk(self._CHUNKS, 1, 3), (self._CHUNKS[0], 103))
		self.assertEqual(matchChunk(self._CHUNKS, 2, 2), (self._CHUNKS[1], 112))
		self.assertEqual(matchChunk(self._CHUNKS, 1, 12), (self._CHUNKS[2], 115))

	def test_runEndIsExclusive(self) -> None:
		# Offset 10 is the link's object replacement character, which no run of ID 1 covers.
		self.assertIsNone(matchChunk(self._CHUNKS, 1, 10))

	def test_unknownObjectDoesNotMatch(self) -> None:
		self.assertIsNone(matchChunk(self._CHUNKS, 3, 0))


class TestSentenceBounds(unittest.TestCase):
	def _sentenceAt(self, text: str, word: str) -> str | None:
		bounds = sentenceBounds(text, text.index(word))
		return None if bounds is None else text[bounds[0] : bounds[1]]

	def test_citationMarkersStayWithTheirSentence(self) -> None:
		text = "Popularity continued to grow.[7] 2009 saw support for 64-bit Windows. Done"
		self.assertEqual(self._sentenceAt(text, "Popularity"), "Popularity continued to grow.[7]")
		self.assertEqual(self._sentenceAt(text, "64-bit"), "2009 saw support for 64-bit Windows.")
		self.assertEqual(self._sentenceAt(text, "Done"), "Done")

	def test_dotWithoutFollowingSpaceIsNotAnEnd(self) -> None:
		text = "Supported from Version 0.6p3 onward.[18] Next."
		self.assertEqual(self._sentenceAt(text, "Version"), "Supported from Version 0.6p3 onward.[18]")

	def test_exclamationAndClosingQuote(self) -> None:
		text = 'It starts at 1:00 PM! She said "go." Then left.'
		self.assertEqual(self._sentenceAt(text, "starts"), "It starts at 1:00 PM!")
		self.assertEqual(self._sentenceAt(text, "said"), 'She said "go."')

	def test_abbreviationsAreTreatedAsEnds(self) -> None:
		# A known limitation of the punctuation rule, documented in sentenceBounds.
		self.assertEqual(self._sentenceAt("See e.g. this.", "this"), "this.")

	def test_whitespaceOnlyHasNoSentence(self) -> None:
		self.assertIsNone(sentenceBounds("   ", 1))
		self.assertIsNone(sentenceBounds("", 0))
