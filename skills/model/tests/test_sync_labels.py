# SPDX-License-Identifier: Apache-2.0
"""Sync leaves an author's label alone when it already names its row.

    python -m unittest discover -s tests
"""
from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from model.sync import _names_row  # noqa: E402


class NamesRow(unittest.TestCase):
    def test_an_identifier_line_above_a_name_and_captions_is_kept(self):
        self.assertTrue(_names_row("SBB-018.2\nKong MCP Gateway\nNo token pass-through",
                                   "SBB-018.2", "Kong MCP Gateway"))

    def test_an_identifier_line_above_a_short_form_of_the_name_is_kept(self):
        self.assertTrue(_names_row("SBB-003.1<br>Agent Register", "SBB-003.1",
                                   "Agent Register (LeanIX AI Agent Module)"))

    def test_a_name_followed_by_a_caption_is_kept(self):
        self.assertTrue(_names_row("<b>Q&amp;A agent</b> retrieve and synthesise", "01",
                                   "Q&A agent"))
        self.assertTrue(_names_row("ABB-122 Service Facade\nJira + Confluence adapters",
                                   "ABB-122", "Service Facade"))

    def test_a_label_naming_something_else_is_rewritten(self):
        self.assertFalse(_names_row("Old gateway", "SBB-018.2", "Kong MCP Gateway"))
        # A longer name that merely starts with the row's name is not the row's name.
        self.assertFalse(_names_row("Kong MCP Gateways", "SBB-018.2", "Kong MCP Gateway"))


if __name__ == "__main__":
    unittest.main()
