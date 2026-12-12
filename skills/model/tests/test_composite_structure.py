# SPDX-License-Identifier: Apache-2.0
"""Building-block composite parts stay inside their boundary across emit and sync."""
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))
from model import config, drawio, markdown, sync, validate


class CompositeStructure(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.doc = os.path.join(self.tmp.name, "index.md")
        self.diagram = os.path.join(self.tmp.name, "components.drawio")
        with open(os.path.join(self.tmp.name, "model.toml"), "w", encoding="utf-8") as f:
            f.write("""[model]
local_pattern = '[0-9]{1,3}'
[[markdown.tables]]
section = "Composition"
entity = "node"
columns = { id = "Part", label = "Part", description = "Description" }
""")
        self.write_parts(["01 Instructions", "02 Topics"])
        self.cfg = config.load(None, near=self.doc)

    def write_parts(self, parts):
        with open(self.doc, "w", encoding="utf-8") as f:
            f.write('---\ntitle: "Example"\nmodel:\n  diagram: components.drawio\n'
                    '  kind: composite-structure\n---\n\n## Composition\n\n'
                    '| Part | Description |\n|---|---|\n')
            for part in parts:
                f.write(f"| {part} | Example |\n")

    def findings(self):
        doc = markdown.read(self.doc, self.cfg)
        return validate.check(doc, self.cfg, drawio.read(self.diagram, self.cfg))

    def test_internal_connections_are_optional_and_only_inside_composition(self):
        ic = ("| Connection | From | To | Label | Kind |\n|---|---|---|---|---|\n"
              "| IC-01 | 01 Instructions | 02 Topics | steers | secondary |\n")
        rule = lambda: [f for f in validate.check(markdown.read(self.doc, self.cfg), self.cfg)
                        if f.rule == "internal_connections"]
        # Optional: a Composition without them is fine.
        self.assertFalse(rule())
        # Inside Composition: read, and no finding.
        with open(self.doc, "a", encoding="utf-8") as f:
            f.write("\n### Internal Connections\n\n" + ic)
        self.assertFalse(rule())
        self.assertEqual(["IC-01"], [e.id for e in markdown.read(self.doc, self.cfg).edges])
        # Outside it, as a section of its own: reported.
        self.write_parts(["01 Instructions", "02 Topics"])
        with open(self.doc, "a", encoding="utf-8") as f:
            f.write("\n## Internal Connections\n\n" + ic)
        self.assertTrue(any("belongs only" in f.message for f in rule()))
        # With a Composition that lists no parts: reported.
        self.write_parts([])
        with open(self.doc, "a", encoding="utf-8") as f:
            f.write("\n### Internal Connections\n\n" + ic)
        self.assertTrue(any("no parts" in f.message for f in rule()))

    def test_boundary_port_number_keeps_two_digits_and_specializations(self):
        self.assertEqual(drawio.boundary_port_number("P07"), "07")
        self.assertEqual(drawio.boundary_port_number("P03.1"), "03.1")
        self.assertEqual(drawio.boundary_port_number("I2"), "02")
        self.assertEqual(drawio.boundary_port_number("IF-01"), "IF-01")

    def test_emit_and_sync_keep_parts_in_the_boundary(self):
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        self.assertFalse([f for f in self.findings() if f.severity == "error"])
        self.write_parts(["01 Instructions", "02 Topics", "03 Tools"])
        self.assertTrue(any(f.rule == "composite_part" for f in self.findings()))
        sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        self.assertFalse([f for f in self.findings() if f.severity == "error"])

    def test_validation_rejects_part_outside_boundary_and_wrong_shape(self):
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        tree = ET.parse(self.diagram)
        node = tree.getroot().find(".//object[@local_id='01']/mxCell")
        node.set("parent", "1")
        node.set("style", "shape=component")
        tree.write(self.diagram, encoding="utf-8")
        problems = [f.message for f in self.findings() if f.rule == "composite_part"]
        self.assertTrue(any("not contained" in p for p in problems))
        self.assertTrue(any("not drawn as a simple box" in p for p in problems))

    def test_sync_rejects_missing_boundary(self):
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        tree = ET.parse(self.diagram)
        boundary = tree.getroot().find(".//object[@composite_boundary='1']")
        boundary.attrib.pop("composite_boundary")
        tree.write(self.diagram, encoding="utf-8")
        self.assertTrue(any(f.rule == "composite_boundary" for f in self.findings()))
        with self.assertRaises(SystemExit):
            sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)

    def test_validation_rejects_missing_geometry_and_escaping_part(self):
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        tree = ET.parse(self.diagram)
        first = tree.getroot().find(".//object[@local_id='01']/mxCell/mxGeometry")
        first.attrib.pop("width")
        second = tree.getroot().find(".//object[@local_id='02']/mxCell/mxGeometry")
        second.set("x", "1000")
        tree.write(self.diagram, encoding="utf-8")
        problems = [f for f in self.findings() if f.rule == "composite_part"]
        self.assertEqual({"01", "02"}, {f.where for f in problems})

    def test_boundary_must_be_unique_and_on_structure_layer(self):
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        tree = ET.parse(self.diagram)
        root = tree.getroot().find(".//root")
        boundary = root.find("./object[@composite_boundary='1']")
        duplicate = ET.fromstring(ET.tostring(boundary))
        duplicate.set("id", "other-boundary")
        duplicate.find("mxCell").set("parent", "other-layer")
        ET.SubElement(root, "mxCell", {"id": "other-layer", "parent": "0"})
        root.append(duplicate)
        tree.write(self.diagram, encoding="utf-8")
        self.assertTrue(any(f.rule == "composite_boundary" for f in self.findings()))
        with self.assertRaises(SystemExit):
            sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        root.remove(duplicate)
        boundary.find("mxCell").set("parent", "other-layer")
        tree.write(self.diagram, encoding="utf-8")
        self.assertTrue(any(f.rule == "composite_boundary" for f in self.findings()))
        with self.assertRaises(SystemExit):
            sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)

    def test_sync_brings_older_port_styles_to_font_14(self):
        with open(self.doc, "a", encoding="utf-8") as f:
            f.write("\n## Ports\n\n| Port | Direction | Protocol | Contract |\n"
                    "|---|---|---|---|\n| I1 | provided | Chat | Invoke |\n")
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        tree = ET.parse(self.diagram)
        root = tree.getroot()
        square = root.find(".//object[@boundary_port='I1']/mxCell")
        label = root.find(".//object[@boundary_port_label='I1']/mxCell")
        for cell in (square, label):
            cell.set("style", cell.get("style").replace("fontSize=14;", "fontSize=12;"))
        tree.write(self.diagram, encoding="utf-8")
        sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        root = ET.parse(self.diagram).getroot()
        for xpath in (".//object[@boundary_port='I1']/mxCell", ".//object[@boundary_port_label='I1']/mxCell"):
            self.assertIn("fontSize=14;", root.find(xpath).get("style"))

    def test_a_port_label_keeps_its_authors_place_on_its_side(self):
        with open(self.doc, "a", encoding="utf-8") as f:
            f.write("\n## Ports\n\n| Port | Direction | Protocol | Contract |\n"
                    "|---|---|---|---|\n| P01 | provided | Chat | Invoke |\n")
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        tree = ET.parse(self.diagram)
        g = tree.getroot().find(".//object[@boundary_port_label='P01']/mxCell/mxGeometry")
        g.set("x", "-150"); g.set("width", "142")
        tree.write(self.diagram, encoding="utf-8")
        self.assertFalse([c for c in sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg,
                                               dry_run=True) if c.kind == "port-label"])
        self.assertFalse([f for f in self.findings() if f.severity == "error"])
        g.set("x", "40")
        tree.write(self.diagram, encoding="utf-8")
        sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        g = ET.parse(self.diagram).getroot().find(".//object[@boundary_port_label='P01']/mxCell/mxGeometry")
        self.assertLessEqual(float(g.get("x")) + float(g.get("width")), 0, "a label on the wrong side goes back")

    def test_sync_puts_a_dropped_part_back_into_the_boundary(self):
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        tree = ET.parse(self.diagram)
        root = tree.getroot().find(".//root")
        boundary = root.find("./object[@composite_boundary='1']/mxCell/mxGeometry")
        part = root.find("./object[@local_id]/mxCell")
        g = part.find("mxGeometry")
        ax = float(g.get("x")) + float(boundary.get("x"))
        ay = float(g.get("y")) + float(boundary.get("y"))
        part.set("parent", "1"); g.set("x", str(ax)); g.set("y", str(ay))
        tree.write(self.diagram, encoding="utf-8")
        self.assertTrue(any(f.rule == "composite_part" for f in self.findings()))
        sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        self.assertFalse([f for f in self.findings() if f.severity == "error"])
        part = ET.parse(self.diagram).getroot().find(".//object[@local_id]/mxCell")
        self.assertEqual(part.get("parent"), "composite-boundary")

    def test_ports_are_generated_checked_and_synchronised(self):
        with open(self.doc, "a", encoding="utf-8") as f:
            f.write("\n## Ports\n\n| Port | Direction | Protocol | Contract |\n"
                    "|---|---|---|---|\n| I1 | provided | Chat | Invoke |\n"
                    "| I2 | required | API | Call |\n")
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        self.assertFalse([f for f in self.findings() if f.severity == "error"])
        with open(self.doc, "a", encoding="utf-8") as f:
            f.write("| I3 | required | Search | Query |\n")
        self.assertTrue(any(f.rule == "composite_port" for f in self.findings()))
        sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        self.assertFalse([f for f in self.findings() if f.severity == "error"])
        tree = ET.parse(self.diagram)
        root = tree.getroot()
        self.assertEqual(3, len(root.findall(".//object[@boundary_port]")))
        root.find(".//object[@boundary_port='I2']").set("direction", "provided")
        tree.write(self.diagram, encoding="utf-8")
        self.assertTrue(any(f.rule == "composite_port" for f in self.findings()))
        sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        tree = ET.parse(self.diagram)
        tree.getroot().find(".//object[@boundary_port='I2']/mxCell/mxGeometry").set("x", "400")
        tree.write(self.diagram, encoding="utf-8")
        self.assertTrue(any("boundary side" in f.message for f in self.findings()
                            if f.rule == "composite_port"))

    def test_integration_points_with_offered_and_needed_read_as_ports(self):
        with open(self.doc, "a", encoding="utf-8") as f:
            f.write("\n## Integration Points\n\n| Integration point | Direction | Protocol |\n"
                    "|---|---|---|\n| I1 | offered | Chat |\n| I2 | needed | API |\n")
        ports = markdown.read(self.doc, self.cfg).attrs["boundary_ports"]
        self.assertEqual([("I1", "provided"), ("I2", "required")], [(p["id"], p["direction"]) for p in ports])
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        self.assertFalse([f for f in self.findings() if f.severity == "error"])

    def test_part_descriptions_are_synchronised_and_checked(self):
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        node = ET.parse(self.diagram).find(".//object[@local_id='01']")
        self.assertIn("Example", node.get("label"))
        with open(self.doc, encoding="utf-8") as f:
            text = f.read().replace("| 01 Instructions | Example |", "| 01 Instructions | Updated purpose. |")
        with open(self.doc, "w", encoding="utf-8") as f:
            f.write(text)
        self.assertTrue(any("description" in f.message for f in self.findings()
                            if f.rule == "composite_part"))
        sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        self.assertFalse([f for f in self.findings() if f.severity == "error"])
        self.assertIn("Updated purpose.", ET.parse(self.diagram).find(".//object[@local_id='01']").get("label"))
        self.assertFalse(sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg, dry_run=True))

    def test_formatted_port_label_is_preserved_and_validated(self):
        with open(self.doc, "a", encoding="utf-8") as f:
            f.write("\n## Ports\n\n| Port | Direction | Protocol |\n|---|---|---|\n"
                    "| I1 | provided | Teams channel conversation |\n")
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        tree = ET.parse(self.diagram)
        label = tree.find(".//object[@boundary_port_label='I1']")
        formatted = 'Teams channel&nbsp;<div>conversation</div>'
        label.set("label", formatted)
        tree.write(self.diagram, encoding="utf-8")
        self.assertFalse([f for f in self.findings() if f.rule == "composite_port"])
        self.assertFalse(sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg, dry_run=True))
        sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        self.assertEqual(formatted, ET.parse(self.diagram).find(".//object[@boundary_port_label='I1']").get("label"))

    def test_port_square_fill_and_label_show_direction_and_name(self):
        with open(self.doc, "a", encoding="utf-8") as f:
            f.write("\n### Internal Connections\n\n| Connection | From | To | Label | Kind |\n"
                    "|---|---|---|---|---|\n| IC-01 | P01 Chat | 01 Instructions | ask | request |\n"
                    "\n## Ports\n\n| Port | Direction | Protocol |\n|---|---|---|\n"
                    "| P01 | provided | Chat |\n| P02 | required | Search |\n")
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        self.assertFalse([f for f in self.findings() if f.severity == "error"])
        root = ET.parse(self.diagram).getroot()
        self.assertIn("fillColor=#000000;", root.find(".//object[@boundary_port='P01']/mxCell").get("style"))
        self.assertIn("fillColor=#FFFFFF;", root.find(".//object[@boundary_port='P02']/mxCell").get("style"))
        self.assertEqual("Search", root.find(".//object[@boundary_port_label='P02']").get("label"))
        keys = {o.get("id") for o in root.findall(".//object[@model_key='1']")}
        self.assertTrue({"key-swatch-port-provided", "key-swatch-port-required",
                         "key-swatch-connection-request"} <= keys)
        # An earlier release's label and a white provided square are flagged, then migrated.
        tree = ET.parse(self.diagram)
        tree.find(".//object[@boundary_port_label='P02']").set("label", "Search (required)")
        tree.find(".//object[@boundary_port='P01']/mxCell").set("style", drawio.BOUNDARY_PORT_STYLE)
        tree.write(self.diagram, encoding="utf-8")
        messages = [f.message for f in self.findings() if f.rule == "composite_port"]
        self.assertTrue(any("P02 adjacent label" in m for m in messages))
        self.assertTrue(any("P01 square should be dark" in m for m in messages))
        sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        self.assertFalse([f for f in self.findings() if f.severity == "error"])
        root = ET.parse(self.diagram).getroot()
        self.assertEqual("Search", root.find(".//object[@boundary_port_label='P02']").get("label"))
        self.assertFalse(sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg, dry_run=True))

    def test_port_labels_and_legacy_positions(self):
        with open(self.doc, "a", encoding="utf-8") as f:
            f.write("\n## Ports\n\n| Port | Direction | Protocol |\n|---|---|---|\n"
                    "| I1 | provided | Chat |\n| I2 | required | Search |\n")
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        tree = ET.parse(self.diagram)
        root = tree.getroot().find(".//root")
        port = root.find("./object[@boundary_port='I2']")
        self.assertEqual("02", port.get("label"))
        geom = port.find("mxCell/mxGeometry")
        self.assertEqual(geom.get("height"), geom.get("width"))
        label = root.find("./object[@boundary_port_label='I2']")
        label.set("label", "wrong")
        tree.write(self.diagram, encoding="utf-8")
        self.assertTrue(any("label" in f.message for f in self.findings() if f.rule == "composite_port"))
        duplicate = ET.fromstring(ET.tostring(label))
        duplicate.set("id", "duplicate-label")
        root.append(duplicate)
        tree.write(self.diagram, encoding="utf-8")
        self.assertTrue(any("duplicate labels" in f.message for f in self.findings()))
        with self.assertRaises(SystemExit):
            sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        root.remove(duplicate)
        root.remove(label)
        port.set("label", "I2 (required)\nSearch")
        port.find("mxCell").set("parent", "1")
        geom.attrib.update({"x": "1120", "y": "152", "width": "205", "height": "42"})
        tree.write(self.diagram, encoding="utf-8")
        sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        updated = ET.parse(self.diagram)
        self.assertEqual("152", updated.find(".//object[@boundary_port='I2']/mxCell/mxGeometry").get("y"))
        self.assertFalse([f for f in self.findings() if f.severity == "error"])
        self.assertFalse(sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg, dry_run=True))

    def test_scenario_steps_may_end_at_boundary_ports(self):
        with open(self.doc, "a", encoding="utf-8") as f:
            f.write("\n## Ports\n\n| Port | Direction | Name |\n|---|---|---|\n"
                    "| P01 | provided | Invocation |\n| P02 | required | Tools |\n"
                    "\n## Scenarios\n\n### S1 Call a tool\n\n| Step | Actor | Target | Action |\n"
                    "|---:|---|---|---|\n| 1 | P01 Invocation | 01 Instructions | request arrives |\n"
                    "| 2 | 02 Topics | P02 Tools | invoke the tool |\n")
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        emitted = ET.parse(self.diagram).getroot()
        self.assertEqual("boundary-port-P01", emitted.find(".//object[@id='S1-flow-1']/mxCell").get("source"))
        sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        self.assertFalse([f for f in self.findings() if f.severity == "error"])
        steps = drawio.read(self.diagram, self.cfg).scenario("S1").steps
        self.assertEqual([("P01", "01"), ("02", "P02")], [(s.actor, s.target) for s in steps])
        # The badge sits on the port's absolute position, not its position in the boundary: on
        # its arrow, just after the port, on the left of travel.
        root = ET.parse(self.diagram).getroot()
        port = sync.absolute_boxes(root.find(".//root"))["boundary-port-P01"]
        badge = root.find(".//object[@id='S1-badge-1']/mxCell/mxGeometry")
        self.assertEqual(int(port[0] + port[2] + 6), int(float(badge.get("x"))))
        self.assertLess(float(badge.get("y")) + drawio.BADGE, port[1] + port[3] / 2)
        # A badge the author moves stays where it was put while its shape stays put.
        tree = ET.parse(self.diagram)
        tree.find(".//object[@id='S1-badge-1']/mxCell/mxGeometry").set("x", "5")
        tree.write(self.diagram, encoding="utf-8")
        self.assertFalse(sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg, dry_run=True))
        sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        self.assertEqual("5", ET.parse(self.diagram).find(".//object[@id='S1-badge-1']/mxCell/mxGeometry").get("x"))

    def test_internal_connections_join_parts_and_ports(self):
        with open(self.doc, "a", encoding="utf-8") as f:
            f.write("\n### Internal Connections\n\n| Connection | From | To | Label | Kind |\n"
                    "|---|---|---|---|---|\n| IC-01 | P01 Invocation | 01 Instructions | request | request |\n"
                    "\n## Ports\n\n| Port | Direction | Name |\n|---|---|---|\n"
                    "| P01 | provided | Invocation |\n")
        drawio.write(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        self.assertFalse([f for f in self.findings() if f.severity == "error"])
        edge = ET.parse(self.diagram).find(f".//object[@{self.cfg.edge_id_attr}='IC-01']/mxCell")
        self.assertEqual(("boundary-port-P01", "local-01"), (edge.get("source"), edge.get("target")))
        self.assertIn("startArrow=block", edge.get("style"))
        with open(self.doc, encoding="utf-8") as f:
            text = f.read()
        with open(self.doc, "w", encoding="utf-8") as f:
            f.write(text.replace("| request | request |\n",
                                 "| request | request |\n| IC-02 | 02 Topics | 01 Instructions | steers | secondary |\n"))
        self.assertTrue(any(f.rule == "doc_not_in_diagram" for f in self.findings()))
        sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg)
        self.assertFalse([f for f in self.findings() if f.severity == "error"])
        added = ET.parse(self.diagram).find(f".//object[@{self.cfg.edge_id_attr}='IC-02']/mxCell")
        self.assertIn("dashed=1", added.get("style"))
        self.assertEqual([("P01", "01"), ("02", "01")],
                         [(e.source, e.target) for e in drawio.read(self.diagram, self.cfg).edges])
        self.assertFalse(sync.sync(markdown.read(self.doc, self.cfg), self.diagram, self.cfg, dry_run=True))


if __name__ == "__main__":
    unittest.main()
