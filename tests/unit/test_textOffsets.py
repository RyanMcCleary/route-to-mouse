# Route to Mouse: tests for text offset helpers.
# Copyright (C) 2026 Ryan McCleary
# This file is covered by the GNU General Public License, version 2 or later.
# See the file COPYING.txt for more details.

"""Tests for the textOffsets module."""

import unittest

from routeToMouse.textOffsets import Chunk, chunkFromFormat, findAll, matchChunk, sentenceBounds


class TestFindAll(unittest.TestCase):
	def test_includesOverlappingMatches(self) -> None:
		self.assertEqual(findAll("aaa", "aa"), [0, 1])
		self.assertEqual(findAll("the the", "the"), [0, 4])

	def test_noMatch(self) -> None:
		self.assertEqual(findAll("abc", "x"), [])


class TestChunkFromFormat(unittest.TestCase):
	def test_untaggedTextIsNotAChunk(self) -> None:
		self.assertIsNone(chunkFromFormat(0, "text", 4, {}))
		self.assertIsNone(chunkFromFormat(0, "text", 4, {"ia2TextUniqueID": "-5"}))

	def test_ia2OffsetIncludesStrippedAndNodeOffsets(self) -> None:
		chunk = chunkFromFormat(
			100,
			"text",
			4,
			{
				"ia2TextUniqueID": "-5",
				"ia2TextStartOffset": "10",
				"strippedCharsFromStart": "2",
				"_offsetFromStartOfNode": "3",
			},
		)
		self.assertEqual(chunk, Chunk(100, 4, -5, 15, "text"))

	def test_malformedNumbersAreNotAChunk(self) -> None:
		self.assertIsNone(
			chunkFromFormat(0, "text", 4, {"ia2TextUniqueID": "x", "ia2TextStartOffset": "0"}),
		)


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
