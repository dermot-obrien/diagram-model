# SPDX-License-Identifier: Apache-2.0
"""Ports: the Provider Port and Consumer Port columns of an edge table.

    python -m unittest discover -s tests
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from model import config, drawio, markdown, sync, validate  # noqa: E402
from model import palette

BINDINGS = textwrap.dedent("""\
    bindingsVersion = "1.0"

    [model]
    node_id_attrs = ["abb_id", "sbb_id"]
    edge_id_attr  = "iface_id"

    [[markdown.tables]]
    section    = "Building Blocks"
    entity     = "node"
    id_pattern = 'ABB-[0-9]{3}|SBB-[0-9]{3}(\\.[0-9]+)?'
    columns    = { id = "Building Block", label = "Building Block" }

    [[markdown.tables]]
    section    = "Connections"
    entity     = "edge"
    id_pattern = 'IF-[0-9]{2}|ABB-[0-9]{3}|SBB-[0-9]{3}(\\.[0-9]+)?'
    columns    = { id = "Connection", source = "Provider", target = "Consumer", label = "Purpose" }
    order      = ["id", "target", "source", "label"]
    """)

DOC = textwrap.dedent("""\
    # Test

    ## Building Blocks

    | Building Block | Role |
    |---|---|
    | SBB-018.2 Gateway | Front door |
    | ABB-024 Identity Provider | Issues tokens |
    | ABB-036 Audit | Records |

    ## Connections

    | Connection | Consumer | Consumer Port | Provider | Provider Port | Purpose |
    |---|---|---|---|---|---|
    | IF-01 | SBB-018.2 Gateway | I5 | ABB-024 Identity Provider | I3 token exchange | exchange |
    | IF-02 | SBB-018.2 Gateway | | ABB-036 Audit | I1 | record |
    """)


class Ports(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        with open(os.path.join(self.dir, "skill-bindings.toml"), "w", encoding="utf-8") as fh:
            fh.write(BINDINGS)
        self.doc = os.path.join(self.dir, "index.md")
        self.write(DOC)
        self.cfg = config.load(None, near=self.doc)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, text):
        with open(self.doc, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_ports_are_read_by_role_and_not_carried_as_attributes(self):
        m = markdown.read(self.doc, self.cfg)
        e1, e2 = m.edges
        self.assertEqual((e1.source, e1.source_port, e1.target, e1.target_port),
                         ("ABB-024", "I3", "SBB-018.2", "I5"))
        self.assertEqual((e2.source_port, e2.target_port), ("I1", ""))
        self.assertNotIn("provider_port", e1.attrs)

    def test_integration_point_columns_are_read_as_ports(self):
        self.write(DOC.replace("Consumer Port", "Consumer integration point")
                      .replace("Provider Port", "Provider integration point"))
        e1, e2 = markdown.read(self.doc, self.cfg).edges
        self.assertEqual((e1.source_port, e1.target_port, e2.source_port), ("I3", "I5", "I1"))
        self.assertNotIn("provider_integration_point", e1.attrs)

    def test_emit_writes_each_port_beside_its_box(self):
        m = markdown.read(self.doc, self.cfg)
        out = os.path.join(self.dir, "out.md")
        markdown.write(m, out, self.cfg)
        with open(out, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("| Connection | Consumer | Consumer integration point | Provider | Provider integration point | Purpose |", text)
        self.assertIn("| IF-01 | SBB-018.2 | I5 | ABB-024 | I3 | exchange |", text)

    def test_a_port_both_provided_and_consumed_is_reported(self):
        self.write(DOC.replace("| IF-02 | SBB-018.2 Gateway | |", "| IF-02 | SBB-018.2 Gateway | |")
                   + "| IF-03 | ABB-024 Identity Provider | I3 | ABB-036 Audit | I1 | log |\n")
        m = markdown.read(self.doc, self.cfg)
        rules = [f.rule for f in validate.structural(m, self.cfg)]
        self.assertEqual(rules.count("port_direction"), 1)

    def _cells(self, out):
        import xml.etree.ElementTree as ET
        root = ET.parse(out).getroot().find(".//root")
        cells = {}
        for el in root:
            mx = el if el.tag == "mxCell" else el.find("mxCell")
            cells[el.get("id")] = (el, mx)
        return cells

    def test_drawio_draws_each_port_as_a_square_on_its_box_that_the_line_attaches_to(self):
        m = markdown.read(self.doc, self.cfg)
        out = os.path.join(self.dir, "components.drawio")
        drawio.write(m, out, self.cfg)
        cells = self._cells(out)
        port, port_mx = cells["ABB-024-port-I3"]
        self.assertEqual((port.get("box_port"), port.get("direction"), port.get("label")), ("I3", "provided", "03"))
        self.assertEqual(port_mx.get("parent"), "ABB-024", "a port square is a child of its box")
        self.assertEqual(cells["IF-01"][1].get("source"), "ABB-024-port-I3", "the line attaches to the square")
        self.assertEqual(cells["IF-01"][1].get("target"), "SBB-018.2-port-I5")
        self.assertNotIn("port_of=", open(out, encoding="utf-8").read())
        g = drawio.read(out, self.cfg)
        self.assertEqual({e.id: (e.source, e.source_port, e.target, e.target_port) for e in g.edges},
                         {"IF-01": ("ABB-024", "I3", "SBB-018.2", "I5"), "IF-02": ("ABB-036", "I1", "SBB-018.2", "")})
        self.assertEqual(len(g.nodes), 3, "a port square is not a box")
        self.assertFalse([f for f in validate.agreement(m, g, self.cfg) if f.rule in ("port_mismatch", "edge_unknown_endpoint")])

    def test_a_port_square_is_the_smallest_box_that_holds_its_number(self):
        out = os.path.join(self.dir, "components.drawio")
        drawio.write(markdown.read(self.doc, self.cfg), out, self.cfg)
        import xml.etree.ElementTree as ET
        tree = ET.parse(out)
        g = tree.getroot().find(".//object[@id='ABB-024-port-I3']/mxCell/mxGeometry")
        self.assertEqual((g.get("width"), g.get("height")), ("18", "16"))
        self.assertIn("spacing=0;", tree.getroot().find(".//object[@id='ABB-024-port-I3']/mxCell").get("style"))
        cx, cy = float(g.get("x")) + 9, float(g.get("y")) + 8
        g.set("x", str(cx - 16)); g.set("y", str(cy - 16)); g.set("width", "32"); g.set("height", "32")
        tree.write(out, encoding="utf-8")
        sync.sync(markdown.read(self.doc, self.cfg), out, self.cfg)
        g = ET.parse(out).getroot().find(".//object[@id='ABB-024-port-I3']/mxCell/mxGeometry")
        self.assertEqual((float(g.get("x")) + 9, float(g.get("y")) + 8, g.get("width"), g.get("height")),
                         (cx, cy, "18", "16"))

    def test_a_copy_of_a_box_is_the_same_box_and_keeps_its_lines(self):
        out = os.path.join(self.dir, "components.drawio")
        drawio.write(markdown.read(self.doc, self.cfg), out, self.cfg)
        import copy as copy_mod
        import xml.etree.ElementTree as ET
        tree = ET.parse(out)
        root = tree.getroot().find(".//root")
        box = root.find("./object[@id='ABB-024']")
        port = root.find("./object[@id='ABB-024-port-I3']")
        dup, dup_port = copy_mod.deepcopy(box), copy_mod.deepcopy(port)
        dup.set("id", "ABB-024-copy"); dup.set("copy", "1")
        dup.find("mxCell/mxGeometry").set("y", "600")
        dup_port.set("id", "ABB-024-copy-port-I3"); dup_port.find("mxCell").set("parent", "ABB-024-copy")
        root.extend([dup, dup_port])
        for el in root.findall("./object[@iface_id='IF-01']/mxCell"):
            el.set("source", "ABB-024-copy-port-I3")
        tree.write(out, encoding="utf-8")
        m = markdown.read(self.doc, self.cfg)
        g = drawio.read(out, self.cfg)
        self.assertEqual([n.id for n in g.nodes].count("ABB-024"), 1, "a copy is not a second box")
        self.assertEqual(g.edges[0].source, "ABB-024", "a line on a copy ends at the box")
        self.assertFalse([f for f in validate.agreement(m, g, self.cfg) if f.severity == "error"])
        sync.sync(m, out, self.cfg)
        cells = self._cells(out)
        self.assertEqual(cells["IF-01"][1].get("source"), "ABB-024-copy-port-I3", "sync leaves a line on a copy")
        self.assertIn("ABB-024-copy-port-I3", cells, "a copy's port square is kept")
        self.assertFalse(sync.sync(m, out, self.cfg, dry_run=True))
        # The same port drawn twice on one box: a line on either square stays there.
        tree = ET.parse(out)
        root = tree.getroot().find(".//root")
        again = copy_mod.deepcopy(root.find("./object[@id='ABB-024-port-I3']"))
        again.set("id", "ABB-024-port-I3-again")
        again.find("mxCell/mxGeometry").set("y", "-8")
        root.append(again)
        for el in root.findall("./object[@iface_id='IF-01']/mxCell"):
            el.set("source", "ABB-024-port-I3-again")
        tree.write(out, encoding="utf-8")
        self.assertFalse(sync.sync(m, out, self.cfg, dry_run=True))
        sync.sync(m, out, self.cfg)
        cells = self._cells(out)
        self.assertEqual(cells["IF-01"][1].get("source"), "ABB-024-port-I3-again")
        self.assertTrue({"ABB-024-port-I3", "ABB-024-port-I3-again", "ABB-024-copy-port-I3"} <= set(cells))

    def test_sync_puts_back_what_an_editor_dropped_on_the_wrong_layer(self):
        out = os.path.join(self.dir, "components.drawio")
        drawio.write(markdown.read(self.doc, self.cfg), out, self.cfg)
        import xml.etree.ElementTree as ET
        tree = ET.parse(out)
        root = tree.getroot().find(".//root")
        port = root.find("./object[@id='ABB-024-port-I3']/mxCell")
        box = root.find("./object[@id='ABB-024']/mxCell/mxGeometry")
        g = port.find("mxGeometry")
        ax, ay = float(g.get("x")) + float(box.get("x")), float(g.get("y")) + float(box.get("y"))
        port.set("parent", "1"); g.set("x", str(ax)); g.set("y", str(ay))
        ET.SubElement(root, "mxCell", {"id": "lyr-S1", "value": "S1 A walk", "parent": "0"})
        badge = ET.SubElement(root, "object", {"id": "S1-badge-1", "label": "1", "scenario": "S1", "step": "1"})
        cell = ET.SubElement(badge, "mxCell", {"style": "ellipse;", "vertex": "1", "parent": "1"})
        ET.SubElement(cell, "mxGeometry", {"x": "10", "y": "10", "width": "30", "height": "30", "as": "geometry"})
        tree.write(out, encoding="utf-8")
        m = markdown.read(self.doc, self.cfg)
        rules = {f.rule for f in validate.check(m, self.cfg, drawio.read(out, self.cfg))}
        self.assertIn("port_detached", rules)
        self.assertIn("overlay_layer", rules)
        sync.sync(m, out, self.cfg)
        root = ET.parse(out).getroot().find(".//root")
        self.assertEqual(root.find("./object[@id='ABB-024-port-I3']/mxCell").get("parent"), "ABB-024")
        g = root.find("./object[@id='ABB-024-port-I3']/mxCell/mxGeometry")
        self.assertEqual((float(g.get("x")) + float(box.get("x")), float(g.get("y")) + float(box.get("y"))), (ax, ay),
                         "it keeps the place it was moved to")
        self.assertFalse([el for el in root if el.get("scenario") and el.find("mxCell").get("parent") == "1"],
                         "no step is left on the structure layer")
        self.assertFalse({f.rule for f in validate.check(m, self.cfg, drawio.read(out, self.cfg))}
                         & {"port_detached", "overlay_layer"})

    def test_sync_dissolves_a_group_of_a_box_and_its_ports(self):
        out = os.path.join(self.dir, "components.drawio")
        drawio.write(markdown.read(self.doc, self.cfg), out, self.cfg)
        import xml.etree.ElementTree as ET
        tree = ET.parse(out)
        root = tree.getroot().find(".//root")
        box = root.find("./object[@id='ABB-024']/mxCell")
        port = root.find("./object[@id='ABB-024-port-I3']/mxCell")
        bg, pg = box.find("mxGeometry"), port.find("mxGeometry")
        bx, by = float(bg.get("x")), float(bg.get("y"))
        px, py = float(pg.get("x")), float(pg.get("y"))
        group = ET.SubElement(root, "mxCell", {"id": "grp", "style": "group", "vertex": "1",
                                               "connectable": "0", "parent": "1", "value": ""})
        ET.SubElement(group, "mxGeometry", {"x": str(bx - 10), "y": str(by - 10), "width": "300",
                                            "height": "120", "as": "geometry"})
        box.set("parent", "grp"); bg.set("x", "10"); bg.set("y", "10")
        port.set("parent", "grp"); pg.set("x", str(px + 10)); pg.set("y", str(py + 10))
        tree.write(out, encoding="utf-8")
        m = markdown.read(self.doc, self.cfg)
        self.assertIn("port_detached", {f.rule for f in validate.check(m, self.cfg, drawio.read(out, self.cfg))})
        sync.sync(m, out, self.cfg)
        root = ET.parse(out).getroot().find(".//root")
        self.assertIsNone(root.find("./mxCell[@id='grp']"))
        port = root.find("./object[@id='ABB-024-port-I3']/mxCell")
        self.assertEqual(port.get("parent"), "ABB-024")
        self.assertEqual((float(port.find("mxGeometry").get("x")), float(port.find("mxGeometry").get("y"))), (px, py))
        self.assertFalse([f for f in validate.check(m, self.cfg, drawio.read(out, self.cfg)) if f.severity == "error"])

    def test_lines_through_the_same_port_share_one_square(self):
        self.write(DOC.replace("| IF-02 | SBB-018.2 Gateway | |", "| IF-02 | SBB-018.2 Gateway | I5 |"))
        out = os.path.join(self.dir, "components.drawio")
        drawio.write(markdown.read(self.doc, self.cfg), out, self.cfg)
        cells = self._cells(out)
        squares = [k for k, (el, mx) in cells.items() if el.get("box_port") == "I5"]
        self.assertEqual(squares, ["SBB-018.2-port-I5"])
        self.assertEqual({cells[e][1].get("target") for e in ("IF-01", "IF-02")}, {"SBB-018.2-port-I5"})

    def test_sync_brings_a_changed_port_onto_the_diagram(self):
        out = os.path.join(self.dir, "components.drawio")
        drawio.write(markdown.read(self.doc, self.cfg), out, self.cfg)
        self.write(DOC.replace("| I3 token exchange |", "| I4 |"))
        m = markdown.read(self.doc, self.cfg)
        self.assertTrue([f for f in validate.agreement(m, drawio.read(out, self.cfg), self.cfg)
                         if f.rule == "port_mismatch"])
        sync.sync(m, out, self.cfg)
        g = drawio.read(out, self.cfg)
        self.assertEqual((g.edges[0].source, g.edges[0].source_port), ("ABB-024", "I4"))
        cells = self._cells(out)
        self.assertIn("ABB-024-port-I4", cells)
        self.assertNotIn("ABB-024-port-I3", cells, "a square no line names is removed")
        self.assertEqual(cells["IF-01"][1].get("source"), "ABB-024-port-I4")

    def test_sync_moves_a_port_drawn_on_the_line_onto_its_box(self):
        out = os.path.join(self.dir, "components.drawio")
        drawio.write(markdown.read(self.doc, self.cfg), out, self.cfg)
        import xml.etree.ElementTree as ET
        tree = ET.parse(out)
        root = tree.getroot().find(".//root")
        # An earlier release: the line attaches to the boxes and a text label rides on it.
        for el in list(root):
            if el.get("box_port"):
                root.remove(el)
        for el in root:
            mx = el.find("mxCell")
            if el.get("iface_id") == "IF-01":
                mx.set("source", "ABB-024"); mx.set("target", "SBB-018.2")
        label = ET.SubElement(root, "object", {"id": "IF-01-port-source", "label": "I3",
                                               "port_of": "IF-01", "port_end": "source"})
        mx = ET.SubElement(label, "mxCell", {"style": drawio.LEGACY_PORT_STYLE, "vertex": "1",
                                             "connectable": "0", "parent": "IF-01"})
        ET.SubElement(mx, "mxGeometry", {"x": "-0.8", "relative": "1", "as": "geometry"})
        tree.write(out, encoding="utf-8")
        sync.sync(markdown.read(self.doc, self.cfg), out, self.cfg)
        text = open(out, encoding="utf-8").read()
        self.assertNotIn("edgeLabel;", text)
        self.assertNotIn("port_of=", text)
        cells = self._cells(out)
        self.assertEqual(cells["IF-01"][1].get("source"), "ABB-024-port-I3")
        self.assertEqual(cells["ABB-024-port-I3"][1].get("style"), palette.apply(drawio.PROVIDED_PORT_END_STYLE, self.cfg.palette))

    def test_renaming_a_box_keeps_its_ports(self):
        out = os.path.join(self.dir, "components.drawio")
        drawio.write(markdown.read(self.doc, self.cfg), out, self.cfg)
        sync.rename(self.doc, out, "ABB-024", "SBB-024.1", self.cfg)
        m = markdown.read(self.doc, self.cfg)
        self.assertEqual((m.edges[0].source, m.edges[0].source_port), ("SBB-024.1", "I3"))
        g = drawio.read(out, self.cfg)
        self.assertEqual((g.edges[0].source, g.edges[0].source_port), ("SBB-024.1", "I3"))


if __name__ == "__main__":
    unittest.main()
