# SPDX-License-Identifier: Apache-2.0
"""Controls and guardrails: the table, the badge overlay, sync, rename and the walkthrough.

Standard library only:

    python -m unittest discover -s tests
"""
from __future__ import annotations

import io
import os
import shutil
import struct
import sys
import tempfile
import textwrap
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from model import animate, config, drawio, markdown, scan, sync, validate  # noqa: E402

BINDINGS = textwrap.dedent("""\
    bindingsVersion = "1.0"

    [model]
    node_id_attrs = ["abb_id"]
    edge_id_attr  = "iface_id"
    local_pattern = '[0-9]{1,3}'

    [[markdown.tables]]
    section    = "Building Blocks"
    entity     = "node"
    id_pattern = 'ABB-[0-9]{3}'
    columns    = { id = "Building Block", label = "Building Block" }

    [[markdown.tables]]
    section    = "Interfaces"
    entity     = "edge"
    id_pattern = 'IF-[0-9]{2,3}|ABB-[0-9]{3}'
    columns    = { id = "Interface", source = "Provider", target = "Consumer", label = "Purpose" }

    [markdown.controls]
    section       = "Controls and Guardrails"
    id_pattern    = 'C-[0-9]{3}'
    local_pattern = 'LC-[0-9]{2}'
    columns       = { id = "Control", name = "Control", applies = "Enforcement point" }

    [[catalogues]]
    path   = "controls.csv"
    column = "id"
    entity = "control"
    """)

CONTROLS = textwrap.dedent("""\
    | Control | Enforcement point |
    |---|---|
    | C-001 Only audience-bound tokens | ABB-901 token validation |
    | LC-01 Records are signed | 02 Store; IF-01 |
    | LC-02 Revocable in one step | Vendor admin console |
    """)


def doc_text(controls=CONTROLS):
    return textwrap.dedent("""\
        ---
        title: "Test model"
        model:
          diagram: components.drawio
        ---

        # Test model

        ## Building Blocks

        | Building Block | Role |
        |---|---|
        | ABB-901 Gateway | Front door |
        | 02 Store | Holds things |

        ## Interfaces

        | Interface | Provider | Consumer | Purpose |
        |---|---|---|---|
        | IF-01 | 02 Store | ABB-901 Gateway | records |

        ## Controls and Guardrails

        """) + controls


# The frame spans 0..1000 by 0..500; 02 Store sits inside a container at (600, 100).
DIAGRAM = textwrap.dedent("""\
    <mxfile compressed="false"><diagram id="p" name="p"><mxGraphModel><root>
      <mxCell id="0"/>
      <mxCell id="1" value="Structure" parent="0"/>
      <mxCell id="frame" value="" style="" vertex="1" parent="1"><mxGeometry x="0" y="0" width="1000" height="500" as="geometry"/></mxCell>
      <object label="Gateway" abb_id="ABB-901" id="ABB-901"><mxCell style="" vertex="1" parent="1"><mxGeometry x="100" y="100" width="200" height="80" as="geometry"/></mxCell></object>
      <mxCell id="box" value="" style="container=1" vertex="1" parent="1"><mxGeometry x="600" y="100" width="300" height="300" as="geometry"/></mxCell>
      <object label="02 Store" local_id="02" id="local-02"><mxCell style="" vertex="1" parent="box"><mxGeometry x="50" y="50" width="200" height="80" as="geometry"/></mxCell></object>
      <object label="records" iface_id="IF-01" id="if-01"><mxCell style="" edge="1" parent="1" source="local-02" target="ABB-901"><mxGeometry relative="1" as="geometry"/></mxCell></object>
    </root></mxGraphModel></diagram></mxfile>
    """)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.write("skill-bindings.toml", BINDINGS)
        self.write("controls.csv", "id,name\nC-001,Audience-bound tokens\n")
        self.doc = self.write("index.md", doc_text())
        self.dia = self.write("components.drawio", DIAGRAM)
        self.cfg = config.load(None, near=self.doc)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, name, text):
        p = os.path.join(self.dir, name)
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        return p

    def sync(self, **kw):
        d = markdown.read(self.doc, self.cfg)
        return sync.sync(d, self.dia, self.cfg, **kw)

    def findings(self):
        d = markdown.read(self.doc, self.cfg)
        g = drawio.read(self.dia, self.cfg)
        return validate.check(d, self.cfg, g)

    def rules(self):
        return sorted({f.rule for f in self.findings() if f.rule.startswith("control")})

    def badges(self):
        root = ET.parse(self.dia).getroot().find("diagram/mxGraphModel/root")
        out = {}
        for obj in root.iter("object"):
            cid = obj.get("control_id") or obj.get("local_control_id")
            if cid:
                g = obj.find("mxCell/mxGeometry")
                out[(cid, obj.get("applies_to"))] = (obj, (g.get("x"), g.get("y")))
        return out

    def edit_badge(self, key, **attrs):
        tree = ET.parse(self.dia)
        root = tree.getroot().find("diagram/mxGraphModel/root")
        for obj in root.iter("object"):
            cid = obj.get("control_id") or obj.get("local_control_id")
            if (cid, obj.get("applies_to")) == key:
                g = obj.find("mxCell/mxGeometry")
                for k, v in attrs.items():
                    (g if k in ("x", "y") else obj).set(k, str(v))
        tree.write(self.dia, encoding="utf-8")


class ReadTable(Base):
    def test_catalogued_and_local_controls_with_their_targets(self):
        d = markdown.read(self.doc, self.cfg)
        got = {c.id: (c.name, c.applies) for c in d.controls}
        self.assertEqual(got, {
            "C-001": ("Only audience-bound tokens", ["ABB-901"]),
            "LC-01": ("Records are signed", ["02", "IF-01"]),
            "LC-02": ("Revocable in one step", []),
        })

    def test_a_local_box_id_counts_only_where_it_leads_a_part_of_the_cell(self):
        self.write("index.md", doc_text("| Control | Enforcement point |\n|---|---|\n"
                                        "| LC-01 Pinned | the 02 rollout, OAuth 2.0 |\n"
                                        "| LC-02 Pinned | 02 Store; ABB-901 |\n"))
        d = markdown.read(self.doc, self.cfg)
        self.assertEqual({c.id: c.applies for c in d.controls},
                         {"LC-01": [], "LC-02": ["02", "ABB-901"]})

    def test_the_id_alone_in_control_with_the_statement_in_description(self):
        self.write("skill-bindings.toml", BINDINGS.replace(
            'name = "Control"', 'name = "Description|Control"'))
        self.cfg = config.load(None, near=self.doc)
        self.write("index.md", doc_text("| Control | Description | Enforcement point |\n"
                                        "|---|---|---|\n"
                                        "| C-001 | Only audience-bound tokens | ABB-901 |\n"
                                        "| LC-01 | Records are signed | 02 Store |\n"))
        d = markdown.read(self.doc, self.cfg)
        self.assertEqual({c.id: (c.name, c.applies) for c in d.controls},
                         {"C-001": ("Only audience-bound tokens", ["ABB-901"]),
                          "LC-01": ("Records are signed", ["02"])})
        out = os.path.join(self.dir, "out.md")
        markdown.write(d, out, self.cfg)
        with open(out, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("| Control | Description | Enforcement point |", text)
        self.assertIn("| LC-01 | Records are signed | 02 |", text)

    def test_an_unnumbered_controls_table_is_left_alone(self):
        self.write("index.md", doc_text("| Control | Enforcement point |\n|---|---|\n"
                                        "| Tokens are audience bound | ABB-901 |\n"))
        d = markdown.read(self.doc, self.cfg)
        self.assertEqual(d.controls, [])
        self.assertNotIn("control_unmatched", {f.rule for f in validate.check(d, self.cfg)})

    def test_an_unnumbered_row_in_a_numbered_table_is_reported(self):
        self.write("index.md", doc_text(CONTROLS + "| Unnumbered control | ABB-901 |\n"))
        d = markdown.read(self.doc, self.cfg)
        self.assertIn("control_unmatched", {f.rule for f in validate.check(d, self.cfg)})


class Overlay(Base):
    def use_status_bindings(self):
        self.write("skill-bindings.toml", BINDINGS.replace(
            "id_pattern    = 'C-[0-9]{3}'", "id_pattern    = 'SEC:C-[0-9]{3}'").replace(
            'columns       = { id = "Control", name = "Control", applies = "Enforcement point" }',
            'columns       = { id = "Control", name = "Control", applies = "Enforcement point", status = "Status" }\n'
            "label_strip   = 'SEC:'\n"
            'status_styles = { FAILED = "fillColor=#B91C1C;strokeColor=#B91C1C;fontColor=#FFFFFF", '
            'COMPLIANT = "fillColor=#2E7D32;strokeColor=#2E7D32;fontColor=#FFFFFF" }'))
        self.write("controls.csv", "id,name\nSEC:C-001,Audience-bound tokens\n")
        self.cfg = config.load(None, near=self.doc)
        self.write("index.md", doc_text("| Control | Enforcement point | Status |\n|---|---|---|\n"
                                        "| SEC:C-001 Only audience-bound tokens | ABB-901 | **`FAILED`** (SEC:FND-0001) |\n"
                                        "| LC-01 Records are signed | 02 Store | `COMPLIANT` |\n"
                                        "| LC-02 Revocable in one step | Vendor admin console | |\n"))

    def test_a_badge_shows_its_id_without_the_stripped_prefix_and_is_coloured_by_status(self):
        self.use_status_bindings()
        self.sync()
        b = self.badges()
        failed, compliant, plain = (b[k][0] for k in (("SEC:C-001", "ABB-901"), ("LC-01", "02"), ("LC-02", "")))
        self.assertEqual(failed.get("label"), "C-001")
        self.assertEqual(failed.get("control_id"), "SEC:C-001")
        self.assertEqual(failed.get("tooltip"), "SEC:C-001 Only audience-bound tokens · FAILED (SEC:FND-0001)")
        self.assertIn("fillColor=#B91C1C", failed.find("mxCell").get("style"))
        self.assertIn("fillColor=#2E7D32", compliant.find("mxCell").get("style"))
        # No status keeps the badge's own style.
        self.assertIn("strokeColor=#A2ABBA", plain.find("mxCell").get("style"))
        self.assertEqual([c for c in self.sync() if c.kind == "ctl"], [])

    def test_a_status_change_recolours_the_badge_in_place(self):
        self.use_status_bindings()
        self.sync()
        self.edit_badge(("SEC:C-001", "ABB-901"), x=150, y=60)
        self.write("index.md", open(self.doc, encoding="utf-8").read().replace("**`FAILED`** (SEC:FND-0001)", "`COMPLIANT`"))
        self.sync()
        obj, xy = self.badges()[("SEC:C-001", "ABB-901")]
        self.assertIn("fillColor=#2E7D32", obj.find("mxCell").get("style"))
        self.assertEqual(xy, ("150", "60"))

    def test_sync_draws_one_badge_per_pair_and_validates_clean(self):
        self.assertEqual(self.rules(), ["control_not_in_diagram"])
        self.sync()
        b = self.badges()
        self.assertEqual(set(b), {("C-001", "ABB-901"), ("LC-01", "02"), ("LC-01", "IF-01"),
                                  ("LC-02", "")})
        # A local control is held as one and drawn outlined; a catalogued one is solid.
        self.assertIsNotNone(b[("LC-01", "02")][0].get("local_control_id"))
        self.assertIsNotNone(b[("C-001", "ABB-901")][0].get("control_id"))
        self.assertIn("strokeColor=#A2ABBA", b[("LC-01", "02")][0].find("mxCell").get("style"))
        self.assertEqual(self.rules(), [])
        self.assertEqual(drawio.layer_names(self.dia), ["Structure", "Controls"])

    def test_sync_is_idempotent_and_keeps_a_badge_the_author_moved(self):
        self.sync()
        self.edit_badge(("LC-01", "02"), x=700, y=140)
        changes = [c for c in self.sync() if c.kind == "ctl"]
        self.assertEqual(changes, [])
        self.assertEqual(self.badges()[("LC-01", "02")][1], ("700", "140"))

    def test_a_target_dropped_from_the_document_loses_its_badge(self):
        self.sync()
        self.write("index.md", doc_text(CONTROLS.replace("02 Store; IF-01", "IF-01")))
        changes = self.sync()
        self.assertIn(("remove", "LC-01 on 02"), {(c.action, c.id) for c in changes})
        self.assertNotIn(("LC-01", "02"), self.badges())

    def test_the_tray_sits_below_everything_on_the_structure(self):
        self.sync()
        _obj, (_x, y) = self.badges()[("LC-02", "")]
        self.assertGreater(float(y), 500)

    def test_badge_disagreements_are_reported(self):
        self.sync()
        self.edit_badge(("LC-01", "02"), x=0, y=480)                        # far from 02
        self.edit_badge(("C-001", "ABB-901"), applies_to="ABB-999")         # nothing there
        self.assertEqual(self.rules(), ["control_misplaced", "control_not_in_diagram",
                                        "control_not_in_doc", "control_unknown_target"])

    def test_a_local_id_held_as_catalogued_is_reported(self):
        self.sync()
        tree = ET.parse(self.dia)
        for obj in tree.getroot().iter("object"):
            if obj.get("local_control_id") == "LC-02":
                del obj.attrib["local_control_id"]
                obj.set("control_id", "LC-02")
        tree.write(self.dia, encoding="utf-8")
        self.assertIn("control_attr_mismatch", self.rules())

    def test_catalogued_controls_are_checked_against_control_catalogues_only(self):
        self.write("index.md", doc_text(CONTROLS.replace("C-001", "C-002")))
        rules = {f.rule for f in validate.check(markdown.read(self.doc, self.cfg), self.cfg)}
        self.assertIn("control_not_in_catalogue", rules)
        # The controls catalogue does not vouch for, or flag, the boxes.
        self.assertNotIn("not_in_catalogue", rules)

    def test_rename_promotes_a_local_control_and_sync_restyles_it_in_place(self):
        self.sync()
        before = self.badges()[("LC-01", "02")][1]
        self.write("controls.csv", "id,name\nC-001,a\nC-003,b\n")
        sync.rename(self.doc, self.dia, "LC-01", "C-003", self.cfg)
        self.sync()
        b = self.badges()
        self.assertIn(("C-003", "02"), b)
        self.assertEqual(b[("C-003", "02")][1], before)
        self.assertEqual(b[("C-003", "02")][0].get("control_id"), "C-003")
        self.assertEqual(b[("C-003", "02")][0].get("id"), "ctl-c-003-02")
        self.assertNotIn("#A2ABBA", b[("C-003", "02")][0].find("mxCell").get("style"))
        self.assertEqual(self.rules(), [])

    def test_a_catalogued_control_links_by_rule_and_a_local_one_never_does(self):
        self.write("skill-bindings.toml", BINDINGS.replace("[model]", '[model]\nlink_site = "https://site"') +
                   '\n[[links]]\nmatch = \'C-[0-9]{3}\'\nhref = "{site}/controls/#{id_lower}"\n'
                   '\n[[links]]\nmatch = \'LC-[0-9]{2}\'\nhref = "{site}/never/{id}"\n')
        self.cfg = config.load(None, near=self.doc)
        self.sync()
        b = self.badges()
        self.assertEqual(b[("C-001", "ABB-901")][0].get("link"), "https://site/controls/#c-001")
        self.assertIsNone(b[("LC-01", "02")][0].get("link"))

    def test_emit_writes_the_overlay(self):
        out = os.path.join(self.dir, "emitted.drawio")
        drawio.write(markdown.read(self.doc, self.cfg), out, self.cfg)
        g = drawio.read(out, self.cfg)
        self.assertEqual(g.control_pairs(), markdown.read(self.doc, self.cfg).control_pairs())

    def test_scan_lists_the_controls_view(self):
        self.sync()
        views = scan.view_names(self.dia, self.cfg.controls.layer)
        self.assertIn({"file": "components-controls.svg", "layers": ["Structure", "Controls"],
                       "controls": True, "composed": True}, views)


def png(w, h):
    ihdr = struct.pack(">II", w, h) + b"\x08\x06\x00\x00\x00"
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\x00\x00\x00\x00"


class Walkthrough(Base):
    def test_controls_reach_the_page_without_any_scenario(self):
        self.sync()
        img = os.path.join(self.dir, "view.png")
        with open(img, "wb") as fh:
            fh.write(png(1000, 500))
        data = animate.build(self.doc, self.cfg, image=img)
        by_id = {c["id"]: c for c in data["controls"]}
        self.assertEqual(set(by_id), {"C-001", "LC-01", "LC-02"})
        self.assertEqual(by_id["C-001"]["targets"], ["ABB-901"])
        self.assertEqual(len(by_id["LC-01"]["badges"]), 2)
        self.assertEqual(by_id["LC-01"]["ends"], [["02", "ABB-901"]])
        self.assertTrue(by_id["LC-02"]["tray"])
        self.assertTrue(by_id["LC-01"]["local"])
        out = os.path.join(self.dir, "scenarios.html")
        with redirect_stdout(io.StringIO()):
            r = animate.write(data, out)
        self.assertEqual(r["controls"], 3)
        with open(out, encoding="utf-8") as fh:
            self.assertIn("pickControls", fh.read())

    def test_the_controls_view_is_composed_without_drawio_and_recorded(self):
        self.sync()
        img = os.path.join(self.dir, "view.png")
        with open(img, "wb") as fh:
            fh.write(png(1000, 500))
        r = animate.controls_view(self.doc, self.cfg, image=img)
        self.assertEqual(os.path.basename(r["path"]), "components-controls.svg")
        self.assertEqual((r["controls"], r["badges"], r["tray"]), (3, 3, 1))
        with open(r["path"], encoding="utf-8") as fh:
            svg = fh.read()
        for cid in ("C-001", "LC-01", "LC-02"):
            self.assertIn(f">{cid}</text>", svg)
        self.assertIn("System-wide", svg)
        self.assertNotIn("Controls and guardrails on the diagram", svg)
        self.assertIn('viewBox="0 0 1000 ', svg)
        from model import render
        fresh, _src, rec = render.check_record(r["path"])
        self.assertTrue(fresh)
        self.assertEqual(rec["layers"], ["Structure", "Controls"])


if __name__ == "__main__":
    unittest.main()
