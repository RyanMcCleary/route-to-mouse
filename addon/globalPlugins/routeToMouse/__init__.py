# Route to Mouse: move the browse mode cursor to the mouse pointer.
# Copyright (C) 2026 Ryan McCleary
# This file is covered by the GNU General Public License, version 2 or later.
# See the file COPYING.txt for more details.

from __future__ import annotations

import contextlib
from typing import Any, override

import addonHandler
import browseMode
import config
import controlTypes
import globalPluginHandler
import globalVars
import inputCore
import speech
import textInfos
import ui
import winUser
from gui.settingsDialogs import NVDASettingsDialog
from logHandler import log
from scriptHandler import script

from . import mapping, settings

addonHandler.initTranslation()


def _disableInSecureMode(cls: type) -> type:
	# Routing to the mouse isn't needed on secure screens (sign-in, UAC),
	# so the add-on does nothing there.
	if globalVars.appArgs.secure:
		return globalPluginHandler.GlobalPlugin
	return cls


@_disableInSecureMode
class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	scriptCategory = inputCore.SCRCAT_BROWSEMODE

	def __init__(self) -> None:
		super().__init__()
		config.conf.spec[settings.CONF_SECTION] = settings.confspec
		NVDASettingsDialog.categoryClasses.append(settings.RouteToMouseSettingsPanel)

	@override
	def terminate(self) -> None:
		with contextlib.suppress(ValueError):
			NVDASettingsDialog.categoryClasses.remove(settings.RouteToMouseSettingsPanel)
		super().terminate()

	@script(
		# Translators: describes a command in the Input Gestures dialog.
		description=_("Moves the browse mode cursor to the text under the mouse and reads from there"),
		# NVDA's script decorator declares gestures as an Iterator, and turns it into a list.
		gestures=iter(("kb:NVDA+numpadPlus", "kb(laptop):NVDA+control+shift+m")),
	)
	def script_routeToMouse(self, gesture: inputCore.InputGesture) -> None:
		conf = settings.conf()
		try:
			x, y = winUser.getCursorPos()
			result = mapping.resolve(x, y, conf["readMode"], conf["snapToWord"])
			self._moveCaret(result, conf["readMode"])
		except mapping.RoutingError as e:
			log.debug(f"Routing refused: {e}")
			ui.message(str(e))
		except Exception:
			log.exception("Routing to the mouse failed")
			# Translators: reported when routing to the mouse fails unexpectedly.
			ui.message(_("Could not route to the mouse"))

	def _moveCaret(self, result: mapping.RouteResult, readMode: str) -> None:
		ti: Any = result.treeInterceptor
		if ti.passThrough:
			ti.passThrough = False
			browseMode.reportPassThrough(ti)
		ti.selection = result.caret
		after = ti.makeTextInfo(textInfos.POSITION_CARET)
		if readMode == "sentence" and result.sentence is not None:
			_ = speech.speakTextInfo(result.sentence, reason=controlTypes.OutputReason.CARET)
			return
		line = after.copy()
		line.expand(textInfos.UNIT_LINE)
		if readMode != "line":
			# Read from the routed position to the end of the line.
			line.setEndPoint(after, "startToStart")
		_ = speech.speakTextInfo(line, unit=textInfos.UNIT_LINE, reason=controlTypes.OutputReason.CARET)

	@script(
		# Translators: describes a command in the Input Gestures dialog.
		description=_("Cycles what is read after routing to the mouse: word, line or sentence"),
		gesture="kb:NVDA+control+numpadPlus",
	)
	def script_cycleReadMode(self, gesture: inputCore.InputGesture) -> None:
		conf = settings.conf()
		modes = settings.READ_MODES
		conf["readMode"] = modes[(modes.index(conf["readMode"]) + 1) % len(modes)]
		ui.message(
			{
				# Translators: reported when cycling what is read after routing to the mouse.
				"word": _("Read from word"),
				# Translators: reported when cycling what is read after routing to the mouse.
				"line": _("Read line"),
				# Translators: reported when cycling what is read after routing to the mouse.
				"sentence": _("Read sentence"),
			}[conf["readMode"]],
		)
