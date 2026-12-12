# SPDX-License-Identifier: Apache-2.0
"""Risks: the table, the controls' Mitigates column, the Risks overlay and its view.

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

from model import animate, config, drawio, markdown, scan, validate  # noqa: E402
from test_controls import Base, doc_text, png  # noqa: E402

CONTROLS = """\
| Control | Description | Enforcement point | Mitigates |
|---|---|---|---|
| C-001 | Only audience-bound tokens | ABB-901 token validation | LR-01 |
| LC-01 | Records are signed | 02 Store; IF-01 | LR-02, LR-09 |
| LC-02 | Revocable in one step | Vendor admin console | |
"""

RISKS = """
## Risks

| Risk | Description | Arises at | Source |
|---|---|---|---|
| LR-01 | Token replay | ABB-901 | OWASP T3 |
| LR-02 | Tampered records | 02 Store; IF-01 | OWASP T8 |
| LR-03 | Runaway loop | | OWASP T4 |
"""


def with_risks():
    text = doc_text(CONTROLS)
    return text.replace("## Controls and Guardrails", RISKS.strip() + "\n\n## Controls and Guardrails")


class Risks(Base):
    def setUp(self):
        super().setUp()
        self.doc = self.write("index.md", with_risks())
        self.cfg = config.load(None, near=self.doc)

    def risk_badges(self):
        root = ET.parse(self.dia).getroot().find("diagram/mxGraphModel/root")
        return {(o.get("local_risk_id"), o.get("applies_to")): o
                for o in root.iter("object") if o.get("local_risk_id")}

    def rule_count(self, rule):
        return sum(1 for f in self.findings() if f.rule == rule)

    def test_risks_and_mitigates_are_read(self):
        d = markdown.read(self.doc, self.cfg)
        by_id = {r.id: r for r in d.risks}
        self.assertEqual(by_id["LR-02"].applies, ["02", "IF-01"])
        self.assertEqual(by_id["LR-03"].applies, [])
        self.assertEqual(by_id["LR-01"].attrs["source"], "OWASP T3")
        mit = {c.id: c.mitigates for c in d.controls}
        self.assertEqual(mit, {"C-001": ["LR-01"], "LC-01": ["LR-02", "LR-09"], "LC-02": []})

    def test_mitigation_rules(self):
        f = validate.check(markdown.read(self.doc, self.cfg), self.cfg)
        got = {(x.rule, x.where) for x in f if x.rule in
               ("risk_unmitigated", "control_mitigates_unknown", "control_without_risk")}
        self.assertEqual(got, {("risk_unmitigated", "LR-03"),
                               ("control_mitigates_unknown", "LC-01"),
                               ("control_without_risk", "LC-02")})

    def test_a_control_without_risk_is_not_reported_when_there_are_no_risks(self):
        self.doc = self.write("index.md", doc_text(CONTROLS))
        f = validate.check(markdown.read(self.doc, self.cfg), self.cfg)
        self.assertNotIn("control_without_risk", {x.rule for x in f})

    def test_sync_draws_risk_badges_on_their_own_layer_and_validates_both_ways(self):
        self.sync()
        badges = self.risk_badges()
        self.assertEqual(set(badges), {("LR-01", "ABB-901"), ("LR-02", "02"),
                                       ("LR-02", "IF-01"), ("LR-03", "")})
        style = badges[("LR-01", "ABB-901")].find("mxCell").get("style")
        self.assertNotIn("fillColor=#1F2A37", style)
        root = ET.parse(self.dia).getroot().find("diagram/mxGraphModel/root")
        layer = next(el for el in root if el.get("id") == "risks-layer")
        self.assertEqual(layer.get("value"), "Risks")
        self.assertEqual(self.rule_count("risk_not_in_diagram"), 0)
        # Remove one badge: the document still asks for it.
        tree = ET.parse(self.dia)
        r = tree.getroot().find("diagram/mxGraphModel/root")
        r.remove(next(o for o in r if o.get("local_risk_id") == "LR-01"))
        tree.write(self.dia)
        self.assertEqual(self.rule_count("risk_not_in_diagram"), 1)
        self.sync()
        self.assertEqual(self.rule_count("risk_not_in_diagram"), 0)
        # A risk dropped from the document loses its badge on the next sync.
        self.doc = self.write("index.md", with_risks().replace(
            "| LR-03 | Runaway loop | | OWASP T4 |\n", ""))
        self.assertEqual(self.rule_count("risk_not_in_doc"), 1)
        self.sync()
        self.assertNotIn(("LR-03", ""), self.risk_badges())

    def test_scan_lists_the_risks_view_and_it_is_composed(self):
        self.sync()
        views = scan.view_names(self.dia, self.cfg.controls.layer, self.cfg.risks.layer)
        self.assertIn({"file": "components-risks.svg", "layers": ["Structure", "Risks"],
                       "risks": True, "composed": True}, views)
        img = os.path.join(self.dir, "view.png")
        with open(img, "wb") as fh:
            fh.write(png(1000, 500))
        plain = animate.risks_view(self.doc, self.cfg, image=img)
        with open(plain["path"], encoding="utf-8") as fh:
            self.assertNotIn("Mitigated by", fh.read())
        r = animate.risks_view(self.doc, self.cfg, image=img, panel=True)
        self.assertEqual(os.path.basename(r["path"]), "components-risks.svg")
        self.assertEqual((r["controls"], r["badges"], r["tray"]), (3, 3, 1))
        with open(r["path"], encoding="utf-8") as fh:
            svg = fh.read()
        self.assertIn("Mitigated by C-001", svg)
        self.assertIn("mitigating control listed", svg)
        data = animate.build(self.doc, self.cfg, image=img)
        self.assertEqual({x["id"]: x["by"] for x in data["risks"]},
                         {"LR-01": ["C-001"], "LR-02": ["LC-01"], "LR-03": []})


class CompositePorts(unittest.TestCase):
    """A risk on a boundary port is drawn there, and a port the author moved to the top
    side stays there through sync and validates."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.doc = os.path.join(self.tmp.name, "index.md")
        self.dia = os.path.join(self.tmp.name, "components.drawio")
        with open(os.path.join(self.tmp.name, "model.toml"), "w", encoding="utf-8") as f:
            f.write('[model]\nlocal_pattern = \'[0-9]{1,3}\'\n[[markdown.tables]]\n'
                    'section = "Composition"\nentity = "node"\n'
                    'columns = { id = "Part", label = "Part", description = "Description" }\n')
        with open(self.doc, "w", encoding="utf-8") as f:
            f.write('---\ntitle: "Example"\nmodel:\n  diagram: components.drawio\n'
                    '  kind: composite-structure\n---\n\n## Ports\n\n'
                    '| Port | Name | Direction |\n|---|---|---|\n'
                    '| P01 | Invoke | provided |\n| P02 | Tools | required |\n\n'
                    '## Composition\n\n| Part | Description |\n|---|---|\n'
                    '| 01 Tools | Calls tools |\n\n'
                    '## Risks\n\n| Risk | Description | Arises at | Source |\n|---|---|---|---|\n'
                    '| LR-01 | Tool misuse | P02, 01 Tools | OWASP T2 |\n\n'
                    '## Controls\n\n| Control | Description | Applies To | Mitigates |\n'
                    '|---|---|---|---|\n| LC-01 | Gateway only | P02 | LR-01 |\n')
        self.cfg = config.load(None, near=self.doc)

    def test_port_badges_and_a_top_side_port(self):
        from model import sync
        drawio.write(markdown.read(self.doc, self.cfg), self.dia, self.cfg)
        tree = ET.parse(self.dia)
        root = tree.getroot().find("diagram/mxGraphModel/root")
        port = next(o for o in root if o.get("boundary_port") == "P02")
        port.set("side", "top")
        port.find("mxCell/mxGeometry").set("x", "400")
        # Badges placed beside its old position would now be reported as misplaced, so
        # drop them and let sync place them beside the port where it is.
        for o in list(root):
            if o.get("local_risk_id") or o.get("local_control_id"):
                root.remove(o)
        tree.write(self.dia)
        sync.sync(markdown.read(self.doc, self.cfg), self.dia, self.cfg)
        g = drawio.read(self.dia, self.cfg)
        p = next(p for p in g.attrs["boundary_ports"] if p["id"] == "P02")
        self.assertEqual(p["side"], "top")
        geo = ET.parse(self.dia).getroot().find(".//object[@boundary_port='P02']/mxCell/mxGeometry")
        self.assertEqual((geo.get("x"), geo.get("y")), ("400", "-16"))
        drawn = {(b["control"], b["target"]) for b in g.attrs["risk_badges"]}
        self.assertEqual(drawn, {("LR-01", "P02"), ("LR-01", "01")})
        self.assertIn(("LC-01", "P02"), {(b["control"], b["target"]) for b in g.attrs["control_badges"]})
        f = validate.check(markdown.read(self.doc, self.cfg), self.cfg, g)
        self.assertFalse([x for x in f if x.severity == "error"], [str(x) for x in f])
        self.assertFalse([str(x) for x in f if x.rule.endswith("_misplaced")])


if __name__ == "__main__":
    unittest.main()
