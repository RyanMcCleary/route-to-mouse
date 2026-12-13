# Route to Mouse: configuration and settings panel.
# Copyright (C) 2026 Ryan McCleary
# This file is covered by the GNU General Public License, version 2 or later.
# See the file COPYING.txt for more details.

"""This add-on's configuration, and its panel in NVDA's settings dialog."""

from __future__ import annotations

from typing import Any, override

import addonHandler
import config
import wx
from gui import guiHelper
from gui.settingsDialogs import SettingsPanel

addonHandler.initTranslation()

CONF_SECTION = "routeToMouse"
"""This add-on's section of NVDA's configuration."""

READ_MODES = ("word", "line", "sentence")
"""What can be read after routing, in the order the cycle command steps through them."""

confspec = {
	"readMode": f"option({', '.join(repr(m) for m in READ_MODES)}, default='word')",
	"snapToWord": "boolean(default=True)",
}
"""Validation rules for this add-on's configuration section."""


def conf() -> Any:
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
			choices=[labels[m] for m in READ_MODES],
		)
		self.readModeChoice.SetSelection(READ_MODES.index(conf()["readMode"]))
		self.snapToWordCheckbox = helper.addItem(
			# Translators: label of a checkbox in this add-on's settings.
			wx.CheckBox(self, label=_("Move to the &start of the word under the mouse")),
		)
		self.snapToWordCheckbox.SetValue(conf()["snapToWord"])

	@override
	def onSave(self) -> None:
		conf()["readMode"] = READ_MODES[self.readModeChoice.GetSelection()]
		conf()["snapToWord"] = self.snapToWordCheckbox.GetValue()
