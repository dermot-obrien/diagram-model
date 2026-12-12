# SPDX-License-Identifier: Apache-2.0
"""The browser engine's selection, and a region's title drawn above its outline.

    python -m unittest discover -s tests
"""
from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from model import animate, render  # noqa: E402


class Engine(unittest.TestCase):
    def setUp(self):
        render._BROWSER.clear()

    def tearDown(self):
        render._BROWSER.clear()

    def test_desktop_wins_then_the_browser_engine_then_nothing(self):
        with mock.patch.object(render, "desktop", return_value="/opt/drawio"):
            self.assertEqual(render.available(), "/opt/drawio")
        with mock.patch.object(render, "desktop", return_value=None), \
                mock.patch.object(render, "browser_engine", return_value="/usr/bin/node"):
            self.assertEqual(render.available(), render.BROWSER)
        with mock.patch.object(render, "desktop", return_value=None), \
                mock.patch.object(render, "browser_engine", return_value=None):
            self.assertIsNone(render.available())

    def test_the_engine_can_be_turned_off(self):
        with mock.patch.dict(os.environ, {"MODEL_RENDER_ENGINE": "desktop"}):
            self.assertIsNone(render.browser_engine())

    def test_the_browser_engine_renders_svg_and_png_only(self):
        with self.assertRaises(SystemExit):
            render._export_browser("x.drawio", "x.pdf", "pdf", None, 10)


class RegionTitle(unittest.TestCase):
    def test_a_title_inside_the_region_adds_nothing(self):
        self.assertEqual(animate._title_above("verticalAlign=top;fontSize=12;"), 0)

    def test_a_title_above_the_region_reaches_one_line_higher(self):
        style = "verticalLabelPosition=top;verticalAlign=bottom;fontSize=12;spacingBottom=2;"
        self.assertEqual(animate._title_above(style), 18)


if __name__ == "__main__":
    unittest.main()
