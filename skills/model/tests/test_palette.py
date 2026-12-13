# SPDX-License-Identifier: Apache-2.0
"""The palette: house colours drawn in a binding's colours, by role."""
import os
import sys
import tempfile
import textwrap
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from model import config, palette  # noqa: E402


def _write(folder, name, text):
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(textwrap.dedent(text))
    return path


class Palette(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_the_default_palette_is_the_skills_own_and_carries_no_house_colour(self):
        pal = palette.default()
        self.assertEqual(set(pal), set(palette.ROLES))
        for role in ("accent", "primary_fill", "primary_stroke", "secondary_fill", "secondary_stroke", "flow"):
            self.assertNotEqual(pal[role], palette.HOUSE[role], role)
        self.assertEqual(palette.collisions(pal), [])

    def test_a_binding_sets_roles_inline_and_through_a_file(self):
        _write(self.tmp, "brand.toml", """
            [palette]
            accent = "#112233"
            primary_fill = "#445566"
            """)
        path = _write(self.tmp, "model.toml", """
            bindingsVersion = "1.0"
            [palette]
            file = "brand.toml"
            primary_fill = "#778899"
            """)
        pal = config.load(path).palette
        self.assertEqual(pal["accent"], "#112233")
        self.assertEqual(pal["primary_fill"], "#778899", "the inline role wins over the file")
        self.assertEqual(pal["flow"], palette.default()["flow"], "an unset role keeps the default")

    def test_an_unknown_role_or_a_bad_colour_stops_the_run(self):
        for body in ('[palette]\nnavy = "#000000"\n', '[palette]\naccent = "navy"\n'):
            path = _write(self.tmp, "model.toml", 'bindingsVersion = "1.0"\n' + body)
            with self.assertRaises(SystemExit):
                config.load(path)

    def test_a_role_in_a_colour_the_skill_already_uses_stops_the_run(self):
        for body in ('[palette]\nsecondary_fill = "#FFFFFF"\n', '[palette]\naccent = "#123456"\nflow = "#123456"\n'):
            path = _write(self.tmp, "model.toml", 'bindingsVersion = "1.0"\n' + body)
            with self.assertRaises(SystemExit):
                config.load(path)

    def test_apply_and_to_house_are_inverse(self):
        pal = palette.default()
        style = "fillColor=#E0EFF2;strokeColor=#0b909f;fontColor=#1F2A3D;"
        drawn = palette.apply(style, pal)
        self.assertIn(pal["primary_fill"], drawn)
        self.assertIn(pal["primary_stroke"], drawn)
        self.assertIn("#1F2A3D", drawn, "a colour no role owns is left alone")
        self.assertEqual(palette.to_house(drawn, pal).upper(), style.upper())

    def test_a_style_names_a_role_and_the_palette_draws_it(self):
        path = _write(self.tmp, "model.toml", """
            bindingsVersion = "1.0"
            [palette]
            primary_fill = "#123456"
            [style]
            node_group_runtime = "rounded=1;fillColor={primary_fill};strokeColor=#ABCDEF;"
            """)
        cfg = config.load(path)
        drawn = palette.apply(cfg.style["node_group_runtime"], cfg.palette)
        self.assertIn("fillColor=#123456", drawn)
        self.assertIn("strokeColor=#ABCDEF", drawn, "a colour written out stays fixed")
        bad = _write(self.tmp, "bad.toml", 'bindingsVersion = "1.0"\n[style]\nnode = "fillColor={navy};"\n')
        with self.assertRaises(SystemExit):
            config.load(bad)

    def test_the_house_palette_changes_nothing(self):
        style = "fillColor=#E0EFF2;strokeColor=#002F6B;"
        self.assertEqual(palette.apply(style, dict(palette.HOUSE)), style)


if __name__ == "__main__":
    unittest.main()
