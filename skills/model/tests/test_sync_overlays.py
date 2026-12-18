# SPDX-FileCopyrightText: 2026 Dermot O'Brien
# SPDX-License-Identifier: Apache-2.0
"""Sync rebuilds only what it derives from the document, and every other layer survives.

Scenario layers, the Controls, Risks and Delivery layers, the Participating patterns layer
and a layer an author drew, even one whose id starts `lyr-` as the scenario layers' do.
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

from model import config, drawio, markdown, sync  # noqa: E402
import test_composition  # noqa: E402
from test_controls import Base, DIAGRAM, doc_text  # noqa: E402

RISKS = """\
## Risks

| Risk | Description | Arises at | Source |
|---|---|---|---|
| LR-01 | Token replay | ABB-901 | OWASP T3 |
| LR-02 | Tampered records | 02 Store; IF-01 | OWASP T8 |
"""

DELIVERY = """\
## Delivery

| Increment | Capability | What it moves | Moves | Period |
|---|---|---|---|---|
| CI-001 | Summarise a document | First release of the gateway | ABB-901 | 2027-Q1 |
| CI-002 | Summarise a document | Signed records | 02 Store; IF-01 | 2027-Q2 |
"""

S1 = """\
### S1 Read a record

| Step | Actor | Target | Action | Interface |
|---:|---|---|---|---|
| 1 | 02 Store | ABB-901 Gateway | send the record | IF-01 |
| 2 | ABB-901 Gateway | ABB-901 Gateway | check the token | |
"""

S2 = """\
### S2 Revoke

| Step | Actor | Target | Action | Interface |
|---:|---|---|---|---|
| 1 | ABB-901 Gateway | 02 Store | revoke | IF-01 |
"""

# A layer an author drew by hand, hidden, with a box, a cell inside it, a note and a line.
HAND = """\
  <mxCell id="lyr-runtime-handoff" value="Runtime identity hand-off" parent="0" visible="0"/>
  <mxCell id="rh-title" value="Hand-off" style="text" vertex="1" parent="lyr-runtime-handoff"><mxGeometry x="1200" y="0" width="200" height="30" as="geometry"/></mxCell>
  <mxCell id="rh-box" value="Broker" style="container=1" vertex="1" parent="lyr-runtime-handoff"><mxGeometry x="1200" y="60" width="200" height="120" as="geometry"/></mxCell>
  <mxCell id="rh-inner" value="token" style="" vertex="1" parent="rh-box"><mxGeometry x="20" y="40" width="80" height="30" as="geometry"/></mxCell>
  <mxCell id="rh-e1" value="" style="" edge="1" parent="lyr-runtime-handoff" source="rh-title" target="rh-box"><mxGeometry relative="1" as="geometry"/></mxCell>
"""
HAND_CELLS = {"rh-title": "lyr-runtime-handoff", "rh-box": "lyr-runtime-handoff",
              "rh-inner": "rh-box", "rh-e1": "lyr-runtime-handoff"}


def full_doc(scenarios=(S1, S2)):
    text = doc_text()
    extra = RISKS + "\n" + DELIVERY + "\n## Scenarios\n\n" + "\n".join(scenarios)
    return text.replace("## Controls and Guardrails", extra + "\n## Controls and Guardrails")


def root_of(path):
    return ET.parse(path).getroot().find("diagram/mxGraphModel/root")


def layers_of(path) -> dict:
    """{layer id: (name, visible, direct children)}, in document order."""
    root = root_of(path)
    parent = {}
    for el in root:
        mx = el if el.tag == "mxCell" else el.find("mxCell")
        if mx is not None:
            parent[el.get("id")] = mx.get("parent")
    return {el.get("id"): (el.get("value"), el.get("visible", "1"),
                           sum(1 for p in parent.values() if p == el.get("id")))
            for el in root if el.tag == "mxCell" and el.get("parent") == "0"}


def dangling(path) -> list:
    root = root_of(path)
    ids, out = set(), []
    for el in root:
        ids.add(el.get("id"))
    for el in root:
        mx = el if el.tag == "mxCell" else el.find("mxCell")
        if mx is not None and mx.get("parent") is not None and mx.get("parent") not in ids:
            out.append(el.get("id"))
    return out


def edit(path, fn):
    tree = ET.parse(path)
    fn(tree.getroot().find("diagram/mxGraphModel/root"))
    tree.write(path, encoding="utf-8")


def cell(root, cid):
    return next(el for el in root if el.get("id") == cid)


def geometry(path, cid):
    el = cell(root_of(path), cid)
    mx = el if el.tag == "mxCell" else el.find("mxCell")
    g = mx.find("mxGeometry")
    return g.get("x"), g.get("y")


class OverlaysSurvive(Base):
    def setUp(self):
        super().setUp()
        self.doc = self.write("index.md", full_doc())
        self.dia = self.write("components.drawio", DIAGRAM.replace("</root>", HAND + "</root>"))
        self.cfg = config.load(None, near=self.doc)

    def kinds(self, changes):
        return [(c.action, c.kind, c.id) for c in changes]

    def assert_hand_layer_intact(self):
        root = root_of(self.dia)
        lyr = cell(root, "lyr-runtime-handoff")
        self.assertEqual((lyr.get("parent"), lyr.get("value"), lyr.get("visible")),
                         ("0", "Runtime identity hand-off", "0"))
        for cid, parent in HAND_CELLS.items():
            self.assertEqual(cell(root, cid).get("parent"), parent, cid)
        self.assertEqual(dangling(self.dia), [])

    # ------------------------------------------------------------- an author's layer
    def test_an_authored_lyr_layer_keeps_its_cells_and_the_scenarios_are_rebuilt(self):
        changes = self.sync()
        self.assertIn(("rebuild", "scen", "S1"), self.kinds(changes))
        self.assert_hand_layer_intact()
        layers = layers_of(self.dia)
        self.assertEqual(layers["lyr-S1"][0], "S1 Read a record")
        self.assertEqual(layers["lyr-S2"][0], "S2 Revoke")
        self.assertEqual(layers["lyr-runtime-handoff"][2], 3)
        # A second sync changes nothing on any layer.
        before = layers_of(self.dia)
        self.assertNotIn("scen", [c.kind for c in self.sync()])
        self.assertEqual(layers_of(self.dia), before)
        self.assert_hand_layer_intact()

    def test_a_dry_run_neither_writes_nor_names_the_authored_layer(self):
        self.sync()
        with open(self.dia, encoding="utf-8") as fh:
            text = fh.read()
        changes = self.sync(dry_run=True)
        self.assertFalse([c for c in changes if "runtime-handoff" in str(c)])
        with open(self.dia, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), text)

    # ------------------------------------------------------------------- scenarios
    def test_a_scenario_dropped_from_the_document_loses_its_layer_and_says_so(self):
        self.sync()
        self.doc = self.write("index.md", full_doc((S1,)))
        self.assertIn(("remove", "scen", "S2"), self.kinds(self.sync(dry_run=True)))
        self.assertIn("lyr-S2", layers_of(self.dia))         # a dry run writes nothing
        self.assertIn(("remove", "scen", "S2"), self.kinds(self.sync()))
        layers = layers_of(self.dia)
        self.assertNotIn("lyr-S2", layers)
        self.assertIn("lyr-S1", layers)
        self.assertFalse([o for o in root_of(self.dia).iter("object") if o.get("scenario") == "S2"])
        self.assert_hand_layer_intact()

    def test_a_dropped_scenario_layer_holding_an_authors_cell_stays(self):
        self.sync()
        edit(self.dia, lambda root: ET.SubElement(root, "mxCell", {
            "id": "note-s2", "value": "see runbook", "vertex": "1", "parent": "lyr-S2"}))
        self.doc = self.write("index.md", full_doc((S1,)))
        self.assertIn(("skip", "scen", "S2"), self.kinds(self.sync()))
        self.assertEqual(layers_of(self.dia)["lyr-S2"][2], 1)
        self.assertEqual(dangling(self.dia), [])

    def test_a_scenario_layer_keeps_its_place_and_visibility(self):
        self.sync()

        def show_and_lift(root):
            lyr = cell(root, "lyr-S1")
            lyr.set("visible", "1")
            root.remove(lyr)
            root.insert(list(root).index(cell(root, "lyr-runtime-handoff")), lyr)
        edit(self.dia, show_and_lift)
        order = list(layers_of(self.dia))
        self.sync()
        self.assertEqual(list(layers_of(self.dia)), order)
        self.assertEqual(layers_of(self.dia)["lyr-S1"][1], "1")

    def test_a_step_an_author_arranged_keeps_its_badge_while_its_endpoints_hold(self):
        self.sync()

        def move(root):
            g = cell(root, "S1-badge-1").find("mxCell/mxGeometry")
            g.set("x", "777"); g.set("y", "333")
        edit(self.dia, move)
        self.sync()
        self.assertEqual(geometry(self.dia, "S1-badge-1"), ("777", "333"))
        # Step 1 now starts at the gateway, so its badge is placed afresh.
        self.doc = self.write("index.md", full_doc((S1.replace(
            "| 1 | 02 Store | ABB-901 Gateway |", "| 1 | ABB-901 Gateway | 02 Store |"), S2)))
        self.assertIn(("rebuild", "scen", "S1"), self.kinds(self.sync()))
        self.assertNotEqual(geometry(self.dia, "S1-badge-1"), ("777", "333"))
        self.assert_hand_layer_intact()

    # ---------------------------------------------------- controls, risks, delivery
    def badge_ids(self, attrs):
        return {o.get("id") for o in root_of(self.dia).iter("object")
                if any(o.get(a) for a in attrs)}

    def test_controls_risks_and_delivery_keep_their_layers_badges_and_places(self):
        self.sync()
        layers = layers_of(self.dia)
        for lid in ("controls-layer", "risks-layer", "delivery-layer"):
            self.assertGreater(layers[lid][2], 0, lid)
        ctl = sorted(self.badge_ids(("control_id", "local_control_id")))[0]
        risk = sorted(self.badge_ids(("risk_id", "local_risk_id")))[0]
        dlv = sorted(self.badge_ids(("increment_id", "local_increment_id")))[0]

        def arrange(root):
            for i, cid in enumerate((ctl, risk, dlv)):
                g = cell(root, cid).find("mxCell/mxGeometry")
                g.set("x", str(900 + i)); g.set("y", str(450 + i))
            for lid in ("controls-layer", "risks-layer", "delivery-layer"):
                cell(root, lid).set("visible", "1")
            ET.SubElement(root, "mxCell", {"id": "ctl-note", "value": "reviewed", "vertex": "1",
                                           "parent": "controls-layer"})
        edit(self.dia, arrange)
        before = layers_of(self.dia)
        for c in self.sync():
            self.assertNotIn(c.action, ("add", "remove"), str(c))
        self.assertEqual(layers_of(self.dia), before)
        for i, cid in enumerate((ctl, risk, dlv)):
            self.assertEqual(geometry(self.dia, cid), (str(900 + i), str(450 + i)))
        self.assertEqual(cell(root_of(self.dia), "ctl-note").get("parent"), "controls-layer")
        self.assert_hand_layer_intact()

    def test_a_control_dropped_from_the_document_takes_only_its_own_badges(self):
        self.sync()
        before = layers_of(self.dia)
        self.doc = self.write("index.md", full_doc().replace(
            "| LC-02 Revocable in one step | Vendor admin console |\n", ""))
        changes = self.sync()
        self.assertEqual([c.id for c in changes if c.action == "remove"], ["LC-02 on system"])
        after = layers_of(self.dia)
        self.assertEqual(after["controls-layer"][2], before["controls-layer"][2] - 1)
        for lid in before:
            if lid != "controls-layer":
                self.assertEqual(after[lid], before[lid], lid)
        self.assert_hand_layer_intact()


class RegionsSurvive(test_composition.Base):
    def emit(self):
        c = self.cfg()
        out = os.path.join(os.path.dirname(self.composite), "components.drawio")
        drawio.write(markdown.read(self.composite, c), out, c)
        edit(out, lambda root: root.extend(ET.fromstring(f"<r>{HAND}</r>")))
        return out, c

    def test_the_regions_layer_keeps_its_place_and_visibility_and_the_authored_layer_stays(self):
        out, c = self.emit()

        def hide_and_lift(root):
            lyr = cell(root, drawio.REGIONS_LAYER_ID)
            lyr.set("visible", "0")
            root.remove(lyr)
            root.append(lyr)
        edit(out, hide_and_lift)
        order = list(layers_of(out))
        sync.sync(markdown.read(self.composite, c), out, c)
        layers = layers_of(out)
        self.assertEqual(list(layers), order)
        self.assertEqual(layers[drawio.REGIONS_LAYER_ID][1:], ("0", 1))
        self.assertEqual(layers["lyr-runtime-handoff"][2], 3)
        self.assertEqual(dangling(out), [])

    def test_a_regions_layer_holding_an_authors_cell_stays_when_nothing_is_composed(self):
        out, c = self.emit()
        edit(out, lambda root: ET.SubElement(root, "mxCell", {
            "id": "region-note", "value": "phase 2", "vertex": "1",
            "parent": drawio.REGIONS_LAYER_ID}))
        self.edit(self.composite, "PAT-905 S1 payment capture", "")
        changes = sync.sync(markdown.read(self.composite, c), out, c)
        self.assertIn(("remove", "region", "PAT-905"), [(x.action, x.kind, x.id) for x in changes])
        self.assertEqual(layers_of(out)[drawio.REGIONS_LAYER_ID][2], 1)
        self.assertEqual(dangling(out), [])


if __name__ == "__main__":
    unittest.main()
