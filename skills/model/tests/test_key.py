# SPDX-License-Identifier: Apache-2.0
"""The key: one row along the bottom of a generated diagram, and boxes styled by abstraction.

    python -m unittest discover -s tests
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import textwrap
import unittest
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from model import config, drawio, markdown, sync  # noqa: E402
from model import palette

BINDINGS = textwrap.dedent("""\
    bindingsVersion = "1.0"

    [model]
    node_id_attrs = ["abb_id", "sbb_id"]
    edge_id_attr  = "iface_id"
    local_pattern = '[0-9]{1,3}'

    [[markdown.tables]]
    section    = "Building Blocks"
    entity     = "node"
    id_pattern = 'ABB-[0-9]{3}|SBB-[0-9]{3}(\\.[0-9]+)?'
    columns    = { id = "Building Block", label = "Building Block" }

    [[markdown.tables]]
    section    = "Connections"
    entity     = "edge"
    id_pattern = 'IF-[0-9]{2}'
    columns    = { id = "Connection", source = "Provider", target = "Consumer", label = "Purpose" }

    [[catalogues]]
    path   = "abbs.csv"
    column = "id"
    level  = "logical"

    [[catalogues]]
    path   = "sbbs.csv"
    column = "id"
    level  = "physical"

    [style]
    key_logical = "ABB, no SBB yet"
    """)

DOC = textwrap.dedent("""\
    # Test

    ## Building Blocks

    | Building Block | Role |
    |---|---|
    | SBB-018.2 Gateway | Front door |
    | ABB-024 Identity Provider | Issues tokens |
    | 01 User | Asks |

    ## Connections

    | Connection | Consumer | Consumer Port | Provider | Provider Port | Purpose |
    |---|---|---|---|---|---|
    | IF-01 | 01 User | | SBB-018.2 Gateway | I1 | call |
    | IF-02 | SBB-018.2 Gateway | | ABB-024 Identity Provider | I3 | exchange |
    """)


def cells(path):
    root = ET.parse(path).getroot().find("diagram/mxGraphModel/root")
    out = {}
    for el in root:
        mx = el.find("mxCell") if el.tag == "object" else el
        g = mx.find("mxGeometry") if mx is not None else None
        out[el.get("id")] = (el, mx, g)
    return out


class Key(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        for name, text in (("skill-bindings.toml", BINDINGS), ("abbs.csv", "id\nABB-024\n"),
                           ("sbbs.csv", "id\nSBB-018.2\n"), ("index.md", DOC)):
            with open(os.path.join(self.dir, name), "w", encoding="utf-8") as fh:
                fh.write(text)
        self.doc = os.path.join(self.dir, "index.md")
        self.out = os.path.join(self.dir, "components.drawio")
        self.cfg = config.load(None, near=self.doc)
        self.m = markdown.read(self.doc, self.cfg)
        drawio.write(self.m, self.out, self.cfg, style=self.cfg.style)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_the_key_is_one_row_under_every_box(self):
        c = cells(self.out)
        keys = {k: v for k, v in c.items() if v[0].get(drawio.KEY_ATTR)}
        labels = [v[0].get("label") for k, v in keys.items() if k.startswith("key-label-")]
        self.assertEqual(labels, ["Local building block", "SBB, chosen product", "ABB, no SBB yet",
                                  "Connection", "Offered integration point", "Needed integration point"])
        lowest = max(float(v[2].get("y")) + float(v[2].get("height")) for k, v in c.items()
                     if v[0].get("abb_id") or v[0].get("sbb_id") or v[0].get("local_id"))
        panel = keys["key-panel"][2]
        self.assertGreater(float(panel.get("y")), lowest)
        self.assertEqual(len({float(v[2].get("y")) + float(v[2].get("height")) / 2
                              for k, v in keys.items() if k.startswith("key-swatch-")}), 1)

    def test_boxes_are_styled_by_abstraction_and_labelled_with_their_id(self):
        c = cells(self.out)
        self.assertIn("dashed=1", c["ABB-024"][1].get("style"))
        self.assertNotIn("dashed=1", c["SBB-018.2"][1].get("style"))
        self.assertEqual(c["SBB-018.2"][0].get("label"), "SBB-018.2\nGateway")
        self.assertEqual(c["local-01"][0].get("label"), "User")

    def test_sync_moves_the_key_below_a_box_moved_down(self):
        tree = ET.parse(self.out)
        root = tree.getroot().find("diagram/mxGraphModel/root")
        for el in root:
            if el.get("id") == "ABB-024":
                el.find("mxCell/mxGeometry").set("y", "900")
        tree.write(self.out, encoding="utf-8")
        sync.sync(self.m, self.out, self.cfg)
        panel = cells(self.out)["key-panel"][2]
        self.assertGreaterEqual(float(panel.get("y")), 900 + 80 + drawio.KEY_GAP)

    def test_a_hand_made_key_is_kept_and_the_model_key_removed(self):
        tree = ET.parse(self.out)
        root = tree.getroot().find("diagram/mxGraphModel/root")
        ET.SubElement(root, "mxCell", {"id": "legend-panel", "parent": "1", "vertex": "1", "value": ""})
        tree.write(self.out, encoding="utf-8")
        sync.sync(self.m, self.out, self.cfg)
        c = cells(self.out)
        self.assertIn("legend-panel", c)
        self.assertFalse([k for k, v in c.items() if v[0].get(drawio.KEY_ATTR)])


    def test_generated_styles_move_to_the_binding_and_hand_styles_stay(self):
        tree = ET.parse(self.out)
        root = tree.getroot().find("diagram/mxGraphModel/root")
        for el in root:
            mx = el.find("mxCell")
            if el.get("id") == "SBB-018.2":
                mx.set("style", "rounded=1;whiteSpace=wrap;html=1;fillColor=#FFFFFF;strokeColor=#3A4654;fontSize=14;")
            if el.get("id") == "ABB-024":
                mx.set("style", "rounded=1;html=1;fillColor=#123456;strokeColor=#654321;fontSize=17;container=1;")
            if el.get("iface_id") == "IF-01" and not el.get("scenario"):
                mx.set("style", "edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;strokeColor=#3A4654;exitX=0;exitY=0.5;")
        tree.write(self.out, encoding="utf-8")
        sync.restyle(self.m, self.out, self.cfg)
        c = cells(self.out)
        self.assertIn(palette.apply("fillColor=#FFF4E5", self.cfg.palette), c["SBB-018.2"][1].get("style"))
        self.assertIn("fillColor=#123456", c["ABB-024"][1].get("style"), "a hand style is kept")
        edge = next(v for k, v in c.items() if v[0].get("iface_id") == "IF-01" and not v[0].get("scenario"))
        self.assertIn(palette.apply("strokeColor=#002F6B", self.cfg.palette), edge[1].get("style"))
        self.assertIn("exitX=0", edge[1].get("style"), "routing is kept")
        self.assertIn("edgeStyle=orthogonalEdgeStyle", edge[1].get("style"))
        sync.restyle(self.m, self.out, self.cfg, force=True)
        s = cells(self.out)["ABB-024"][1].get("style")
        self.assertIn(palette.apply("fillColor=#FFF4E5", self.cfg.palette), s)
        self.assertIn("container=1", s, "only visual keys change")


    def test_a_group_styles_its_boxes_and_an_abb_in_it_stays_dashed(self):
        from model.schema import Node
        style = {"node_group_shared_control": "rounded=1;fillColor=#FFF4E5;strokeColor=#ED6B06;",
                 "key_group_shared_control": "Shared control, SBB"}
        sbb, lvl = drawio.box_style(Node(id="SBB-018.2", group="Shared control"), self.cfg, style)
        abb, _ = drawio.box_style(Node(id="ABB-024", group="Shared control"), self.cfg, style)
        _, other = drawio.box_style(Node(id="SBB-018.2", group="Runtime"), self.cfg, style)
        self.assertEqual((lvl, "dashed=1" in sbb), ("group:Shared control", False))
        self.assertIn("dashed=1", abb)
        self.assertIn("fillColor=#FFF4E5", abb)
        self.assertEqual(other, "physical", "an unstyled group falls back to its abstraction")

if __name__ == "__main__":
    unittest.main()
