# SPDX-License-Identifier: Apache-2.0
"""Delivery: the increments table, the Delivery overlay and the delivery view by period.

Standard library only:

    python -m unittest discover -s tests
"""
from __future__ import annotations

import os
import sys
import unittest
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from model import animate, config, contract, controls, drawio, markdown, scan, validate  # noqa: E402
from test_controls import Base, doc_text, png  # noqa: E402

DELIVERY = """
## Delivery

| Increment | Capability | What it moves | Moves | Period |
|---|---|---|---|---|
| CI-001 | Summarise a document | First release of the gateway | ABB-901 | 2027-Q1 |
| CI-002 | Summarise a document | Signed records | 02 Store; IF-01 | 2027-Q2 |
| LD-01 | Summarise an email | Runbook for the whole service | | 2027-Q3 |
"""

NONE_YET = """
## Delivery

| Increment | Capability | What it moves |
|---|---|---|
| none yet | | |
"""


def with_delivery(table=DELIVERY):
    return doc_text().replace("## Controls and Guardrails", table.strip() + "\n\n## Controls and Guardrails")


class Delivery(Base):
    def setUp(self):
        super().setUp()
        self.doc = self.write("index.md", with_delivery())
        self.cfg = config.load(None, near=self.doc)

    def marks(self):
        root = ET.parse(self.dia).getroot().find("diagram/mxGraphModel/root")
        return {(o.get("increment_id") or o.get("local_increment_id"), o.get("applies_to")): o
                for o in root.iter("object")
                if o.get("increment_id") or o.get("local_increment_id")}

    def rule_count(self, rule):
        return sum(1 for f in self.findings() if f.rule == rule)

    def view_image(self):
        img = os.path.join(self.dir, "view.png")
        with open(img, "wb") as fh:
            fh.write(png(1000, 500))
        return img

    def test_the_table_is_read_with_its_capability_and_period(self):
        d = markdown.read(self.doc, self.cfg)
        by_id = {c.id: c for c in d.delivery}
        self.assertEqual(list(by_id), ["CI-001", "CI-002", "LD-01"])
        self.assertEqual(by_id["CI-002"].applies, ["02", "IF-01"])
        self.assertEqual(by_id["LD-01"].applies, [])
        self.assertEqual(by_id["CI-001"].attrs["period"], "2027-Q1")
        self.assertEqual(by_id["CI-001"].attrs["capability"], "Summarise a document")
        self.assertEqual(by_id["CI-001"].name, "First release of the gateway")
        self.assertIn("3 increments", d.summary())

    def test_none_yet_draws_no_layer(self):
        self.doc = self.write("index.md", with_delivery(NONE_YET))
        self.assertEqual(markdown.read(self.doc, self.cfg).delivery, [])
        self.sync()
        root = ET.parse(self.dia).getroot().find("diagram/mxGraphModel/root")
        self.assertFalse(any(el.get("id") == "delivery-layer" for el in root))
        self.assertEqual(self.rule_count("delivery_unmatched"), 0)

    def test_a_block_table_without_moves_puts_every_mark_in_the_tray(self):
        table = ("\n## Delivery\n\n| Increment | Capability | What it moves |\n|---|---|---|\n"
                 "| CI-007 | Summarise a document | Adds the streaming integration point |\n")
        self.doc = self.write("index.md", with_delivery(table))
        self.assertEqual([f for f in contract.check(self.doc, self.cfg)
                          if "Delivery" in getattr(f, "message", str(f))], [])
        self.sync()
        self.assertEqual(set(self.marks()), {("CI-007", "")})

    def test_sync_draws_marks_on_their_own_layer_with_period_and_validates(self):
        self.sync()
        marks = self.marks()
        self.assertEqual(set(marks), {("CI-001", "ABB-901"), ("CI-002", "02"),
                                      ("CI-002", "IF-01"), ("LD-01", "")})
        m = marks[("CI-001", "ABB-901")]
        self.assertEqual(m.get("period"), "2027-Q1")
        self.assertIn("2027-Q1", m.get("tooltip"))
        self.assertIn(controls.DELIVERY_INDIGO, m.find("mxCell").get("style"))
        self.assertEqual(m.find("mxCell").get("parent"), "delivery-layer")
        root = ET.parse(self.dia).getroot().find("diagram/mxGraphModel/root")
        layer = next(el for el in root if el.get("id") == "delivery-layer")
        self.assertEqual(layer.get("value"), "Delivery")
        self.assertEqual([f for f in self.findings() if f.rule.startswith("delivery")], [])
        # The mark sits on the box's left side, clear of the controls along its foot.
        x = float(m.find("mxCell/mxGeometry").get("x"))
        self.assertLess(x, 100)
        # A moved period is carried onto the mark without moving it.
        self.doc = self.write("index.md", with_delivery(DELIVERY.replace("| ABB-901 | 2027-Q1 |",
                                                                         "| ABB-901 | 2027-Q2 |")))
        self.sync()
        m2 = self.marks()[("CI-001", "ABB-901")]
        self.assertEqual(m2.get("period"), "2027-Q2")
        self.assertEqual(m2.find("mxCell/mxGeometry").get("x"), m.find("mxCell/mxGeometry").get("x"))
        # An increment dropped from the document loses its mark.
        self.doc = self.write("index.md", with_delivery(DELIVERY.replace(
            "| LD-01 | Summarise an email | Runbook for the whole service | | 2027-Q3 |\n", "")))
        self.assertEqual(self.rule_count("delivery_not_in_doc"), 1)
        self.sync()
        self.assertNotIn(("LD-01", ""), self.marks())

    def test_a_catalogue_vouches_for_increments(self):
        self.write("increments.csv", "id\nCI-001\n")
        with open(os.path.join(self.dir, "skill-bindings.toml"), "a", encoding="utf-8") as fh:
            fh.write('\n[[catalogues]]\npath = "increments.csv"\ncolumn = "id"\nentity = "delivery"\n')
        self.cfg = config.load(None, near=self.doc)
        f = validate.check(markdown.read(self.doc, self.cfg), self.cfg)
        self.assertEqual({x.where for x in f if x.rule == "delivery_not_in_catalogue"}, {"CI-002"})

    def test_emit_writes_the_table_and_the_layer(self):
        d = markdown.read(self.doc, self.cfg)
        out = os.path.join(self.dir, "out.md")
        markdown.write(d, out, self.cfg)
        again = markdown.read(out, self.cfg)
        self.assertEqual([(c.id, c.attrs.get("capability"), c.attrs.get("period")) for c in again.delivery],
                         [(c.id, c.attrs.get("capability"), c.attrs.get("period")) for c in d.delivery])
        with open(out, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("| Increment | Capability | What it moves | Moves | Period |", text)
        self.assertIn("| CI-002 | Summarise a document | Signed records | 02, IF-01 | 2027-Q2 |", text)
        dia = os.path.join(self.dir, "emitted.drawio")
        drawio.write(d, dia, self.cfg)
        g = drawio.read(dia, self.cfg)
        self.assertEqual({c.id: c.attrs.get("period") for c in g.delivery},
                         {"CI-001": "2027-Q1", "CI-002": "2027-Q2", "LD-01": "2027-Q3"})

    def test_the_delivery_view_by_period_and_the_plateau(self):
        self.sync()
        views = scan.view_names(self.dia, self.cfg.controls.layer, self.cfg.risks.layer,
                                self.cfg.delivery.layer)
        self.assertIn({"file": "components-delivery.svg", "layers": ["Structure", "Delivery"],
                       "delivery": True, "composed": True}, views)
        img = self.view_image()
        r = animate.delivery_view(self.doc, self.cfg, image=img)
        self.assertEqual(os.path.basename(r["path"]), "components-delivery.svg")
        self.assertEqual((r["controls"], r["tray"]), (3, 1))
        one = animate.delivery_view(self.doc, self.cfg, image=img, period="2027-Q2")
        self.assertEqual(os.path.basename(one["path"]), "components-delivery-2027-q2.svg")
        self.assertEqual(one["controls"], 1)
        plateau = animate.delivery_view(self.doc, self.cfg, image=img, by="2027-Q2", panel=True)
        self.assertEqual(os.path.basename(plateau["path"]), "components-delivery-plateau-2027-q2.svg")
        self.assertEqual(plateau["controls"], 2)
        with open(plateau["path"], encoding="utf-8") as fh:
            svg = fh.read()
        self.assertIn("plateau at the end of 2027-Q2", svg)
        self.assertIn("Period: 2027-Q1.", svg)
        self.assertNotIn("LD-01", svg)
        with self.assertRaises(animate.AnimateError):
            animate.delivery_view(self.doc, self.cfg, image=img, period="2026-Q4")

    def test_in_period(self):
        self.assertTrue(animate.in_period({"period": "2027-Q1"}, by="2027-Q2"))
        self.assertFalse(animate.in_period({"period": "2027-Q3"}, by="2027-Q2"))
        self.assertFalse(animate.in_period({}, by="2027-Q2"))
        self.assertTrue(animate.in_period({}))


class Placement(unittest.TestCase):
    def test_three_overlays_never_share_a_spot(self):
        boxes = {"A": (100, 100, 200, 80)}
        spots = [controls.placements([("X-1", "A"), ("X-1", "")], boxes, {}, lane=n)
                 for n in (0, 1, 2)]
        on_box = [(p[0]["x"], p[0]["y"]) for p in spots]
        tray = [p[1]["y"] for p in spots]
        self.assertEqual(len(set(on_box)), 3)
        self.assertEqual(len(set(tray)), 3)
        self.assertLess(spots[2][0]["x"] + spots[2][0]["w"], 100)


if __name__ == "__main__":
    unittest.main()
