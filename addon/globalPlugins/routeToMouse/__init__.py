# Route to Mouse: move the browse mode cursor to the mouse pointer.
# Copyright (C) 2026 Ryan McCleary
# This file is covered by the GNU General Public License, version 2 or later.
# See the file COPYING.txt for more details.

from __future__ import annotations

import contextlib
from typing import Any, override

import addonHandler
import api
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
import wx
from gui import guiHelper
from gui.settingsDialogs import NVDASettingsDialog, SettingsPanel
from logHandler import log
from scriptHandler import script

from . import diagnostics, mapping
from .tracing import offsets

addonHandler.initTranslation()

CONF_SECTION = "routeToMouse"
"""This add-on's section of NVDA's configuration."""

confspec = {
	"readMode": f"option({', '.join(repr(m) for m in mapping.READ_MODES)}, default='word')",
	"snapToWord": "boolean(default=True)",
}
"""Validation rules for this add-on's configuration section."""


def _conf() -> Any:
	"""This add-on's configuration section.

	Typed Any because NVDA's configuration types don't survive nested indexing.
	"""
	return config.conf[CONF_SECTION]


def _readModeLabels() -> dict[str, str]:
	return {
		# Translators: a choice for what is read after routing to the mouse.
		"word": _("From the word under the mouse to the end of the line"),
		# Translators: a choice for what is read after routing to the mouse.
		"line": _("The whole line"),
		# Translators: a choice for what is read after routing to the mouse.
		"sentence": _("The sentence under the mouse"),
	}


class RouteToMouseSettingsPanel(SettingsPanel):
	# Translators: title of the settings panel for this add-on in NVDA's settings dialog.
	title = _("Route to Mouse")

	@override
	def makeSettings(self, sizer: wx.BoxSizer) -> None:
		# NVDA annotates the parent as wx.Dialog, but takes any window,
		# and NVDA's own settings panels pass themselves in the same way.
		helper = guiHelper.BoxSizerHelper(self, sizer=sizer)  # pyright: ignore[reportArgumentType]
		labels = _readModeLabels()
		self.readModeChoice = helper.addLabeledControl(
			# Translators: label of the setting for what is read after routing to the mouse.
			_("After routing to the mouse, &read:"),
			wx.Choice,
			choices=[labels[m] for m in mapping.READ_MODES],
		)
		self.readModeChoice.SetSelection(mapping.READ_MODES.index(_conf()["readMode"]))
		self.snapToWordCheckbox = helper.addItem(
			# Translators: label of a checkbox in this add-on's settings.
			wx.CheckBox(self, label=_("Move to the &start of the word under the mouse")),
		)
		self.snapToWordCheckbox.SetValue(_conf()["snapToWord"])

	@override
	def onSave(self) -> None:
		_conf()["readMode"] = mapping.READ_MODES[self.readModeChoice.GetSelection()]
		_conf()["snapToWord"] = self.snapToWordCheckbox.GetValue()


def _disableInSecureMode(cls: type) -> type:
	# On secure screens (sign-in, UAC) the add-on does nothing: the diagnostic report
	# writes to the clipboard and the log.
	if globalVars.appArgs.secure:
		return globalPluginHandler.GlobalPlugin
	return cls


@_disableInSecureMode
class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	scriptCategory = inputCore.SCRCAT_BROWSEMODE

	def __init__(self) -> None:
		super().__init__()
		config.conf.spec[CONF_SECTION] = confspec
		NVDASettingsDialog.categoryClasses.append(RouteToMouseSettingsPanel)
		# The trace of the most recent routing attempt, included in the diagnostic report.
		self._lastRouteTrace: list[str] = []

	@override
	def terminate(self) -> None:
		with contextlib.suppress(ValueError):
			NVDASettingsDialog.categoryClasses.remove(RouteToMouseSettingsPanel)
		super().terminate()

	@script(
		# Translators: describes a command in the Input Gestures dialog.
		description=_("Moves the browse mode cursor to the text under the mouse and reads from there"),
		# NVDA's script decorator declares gestures as an Iterator, and turns it into a list.
		gestures=iter(("kb:NVDA+numpadPlus", "kb(laptop):NVDA+control+shift+m")),
	)
	def script_routeToMouse(self, gesture: inputCore.InputGesture) -> None:
		trace: list[str] = []
		self._lastRouteTrace = trace
		conf = _conf()
		try:
			x, y = winUser.getCursorPos()
			result = mapping.resolve(x, y, conf["readMode"], conf["snapToWord"], trace)
			self._moveCaret(result, conf["readMode"], trace)
		except mapping.RoutingError as e:
			trace.append(f"refused: {e}")
			ui.message(str(e))
		except Exception:
			log.exception("Routing to the mouse failed")
			trace.append("failed with an exception; see the NVDA log")
			# Translators: reported when routing to the mouse fails unexpectedly.
			ui.message(_("Could not route to the mouse. See the NVDA log for details."))
		finally:
			log.debug("\n".join(trace))

	def _moveCaret(self, result: mapping.RouteResult, readMode: str, trace: list[str]) -> None:
		ti: Any = result.treeInterceptor
		if ti.passThrough:
			trace.append("was in focus mode; switching to browse mode")
			ti.passThrough = False
			browseMode.reportPassThrough(ti)
		ti.selection = result.caret
		after = ti.makeTextInfo(textInfos.POSITION_CARET)
		trace.append(f"caret after set: {offsets(after)} (wanted {offsets(result.caret)})")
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
		conf = _conf()
		modes = mapping.READ_MODES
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

	@script(
		# Translators: describes a command in the Input Gestures dialog.
		description=_("Copies a report about the mouse and the last routing attempt, for bug reports"),
		gesture="kb:NVDA+shift+numpadPlus",
	)
	def script_diagnose(self, gesture: inputCore.InputGesture) -> None:
		trace: list[str] = ["=== Route to Mouse diagnostic report ==="]
		try:
			trace.append(f"add-on version: {addonHandler.getCodeAddon().version}")
			diagnostics.environmentReport(trace)
		except Exception:
			log.exception("Route to Mouse diagnostics failed")
			trace.append("diagnostics failed with an exception; see the NVDA log")
		trace.append("")
		trace.extend(self._lastRouteTrace or ["(no routing attempt since NVDA started)"])
		report = "\n".join(trace)
		log.info(report)
		if api.copyToClip(report):
			# Translators: reported after the diagnostic report is copied.
			ui.message(_("Diagnostic report copied to the clipboard"))
		else:
			# Translators: reported when the diagnostic report could not be copied.
			ui.message(_("Could not copy the report. It is in the NVDA log."))
