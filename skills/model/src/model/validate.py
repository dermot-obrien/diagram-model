# SPDX-License-Identifier: Apache-2.0
"""Rules over a Model, and over the agreement between two representations of one.

Every rule has a configurable severity, because a rule that is right for a new diagram
authored to the convention is often wrong as a hard failure across an existing estate.
A tool that cannot be adopted incrementally does not get adopted.

The rules that earn their keep are the agreement ones. Anyone can see that a box has no
label. Nobody can see, by looking, that an arrow was re-pointed without its metadata
following, or that a row was added to a table and never drawn.
"""
from __future__ import annotations

import csv
import html
import os
import re

from .config import MAPPING_RELATIONSHIPS
from .drawio import (boundary_port_label, boundary_port_number, composite_part_label, port_side,
                     port_fill_shows_direction)
from .schema import Model


class Finding:
    __slots__ = ("rule", "severity", "message", "where")

    def __init__(self, rule, severity, message, where=""):
        self.rule, self.severity, self.message, self.where = rule, severity, message, where

    def __str__(self):
        w = f"{self.where}: " if self.where else ""
        return f"{self.severity}  {w}{self.message}  [{self.rule}]"

    def to_dict(self):
        return {"rule": self.rule, "severity": self.severity,
                "message": self.message, "where": self.where}


def _add(out, cfg, rule, message, where=""):
    sev = cfg.severity(rule)
    if sev != "off":
        out.append(Finding(rule, sev, message, where))


def load_catalogue(cfg, entity="node"):
    """Identifiers the project recognises, plus anything wrong with getting them.

    Returns (ids, problems), from the catalogues listing `entity` ("node" or "control"),
    or from every catalogue when `entity` is None. A declared catalogue that cannot be
    read is a problem, not an absence. Skipping it silently turns `not_in_catalogue` into
    a no-op precisely when the configuration is wrong, which is the moment it most needs
    to speak up: a skill installed into a repository with a different layout points at
    nothing, and a rule set to `error` then passes everything.

    Three ways it can be wrong, all of them silent before: the file is not there, the
    declared column is not in it, or the column is there and empty.
    """
    ids, problems = set(), []
    for cat in cfg.catalogues:
        if entity is not None and cat.entity != entity:
            continue
        p = cfg.resolve(cat.path)
        if not os.path.exists(p):
            problems.append((cat, f"catalogue not found: {p}"))
            continue
        try:
            with open(p, newline="", encoding="utf-8-sig") as fh:
                reader = csv.DictReader(fh)
                cols = reader.fieldnames or []
                if cat.column not in cols:
                    shown = ", ".join(cols[:8]) + ("..." if len(cols) > 8 else "")
                    problems.append((cat, f"catalogue {cat.path} has no column "
                                          f"'{cat.column}'; it has {shown or '(no header)'}"))
                    continue
                found = 0
                for row in reader:
                    v = (row.get(cat.column) or "").strip()
                    if v:
                        ids.add(v)
                        found += 1
                if not found:
                    problems.append((cat, f"catalogue {cat.path} column "
                                          f"'{cat.column}' holds no values"))
        except (OSError, UnicodeDecodeError, csv.Error) as ex:
            problems.append((cat, f"catalogue {cat.path} could not be read: {ex}"))
    return ids, problems


def catalogue_levels(cfg) -> dict:
    """Identifier -> abstraction level, from every catalogue that declares a level.

    Read problems are reported by `catalogue`; here an unreadable catalogue simply
    contributes nothing.
    """
    out = {}
    for cat in cfg.catalogues:
        if not cat.level or cat.entity != "node":
            continue
        p = cfg.resolve(cat.path)
        try:
            with open(p, newline="", encoding="utf-8-sig") as fh:
                for row in csv.DictReader(fh):
                    v = (row.get(cat.column) or "").strip()
                    if v:
                        out[v] = cat.level
        except (OSError, UnicodeDecodeError, csv.Error):
            continue
    return out


def node_level(n, cfg, levels=None):
    """The abstraction one node contributes: conceptual, logical, physical, None for a
    node outside the model's scope, or "" when nothing is known about it.

    An explicit kind wins. Otherwise a local identifier is conceptual, and a catalogued
    one takes its catalogue's level.
    """
    from .config import KIND_LEVELS
    kind = (n.kind or "").strip().lower()
    if kind in KIND_LEVELS:
        return KIND_LEVELS[kind]
    if n.id and cfg.is_local(n.id):
        return "conceptual"
    if levels is None:
        levels = catalogue_levels(cfg)
    return levels.get(n.id, "")


def abstraction(m: Model, cfg) -> str:
    """How abstract a model is, derived from its nodes and never declared.

    All conceptual is conceptual. Logical nodes, with or without conceptual ones, is
    logical. All physical is physical. Any other mix, or any node whose level is
    unknown, is mixed. Nodes outside the model's scope are ignored. A model with no
    classifiable node returns "".
    """
    levels = catalogue_levels(cfg)
    got = [node_level(n, cfg, levels) for n in m.nodes]
    got = [g for g in got if g is not None]
    if not got:
        return ""
    s = set(got)
    if "" in s:
        return "mixed"
    if s == {"conceptual"}:
        return "conceptual"
    if s <= {"conceptual", "logical"}:
        return "logical"
    if s == {"physical"}:
        return "physical"
    return "mixed"


def structural(m: Model, cfg) -> list:
    """Rules that need only the model itself."""
    out = []
    seen = {}

    for u in m.attrs.get("unmatched", []):
        hint = (f"; a local id leads its cell, as in '{cfg.local_prefix or ''}01 Name'"
                if cfg.has_local else "")
        _add(out, cfg, "id_unmatched",
             f"'{u['text']}' in {u['section']} matches no identifier rule, so the row "
             f"was not read{hint}", u["section"])

    # Internal Connections are optional and only possible inside the optional parts section.
    for ic in m.attrs.get("internal_connections", []):
        composite = m.attrs.get("model", {}).get("kind") == "composite-structure"
        if not ic["in_parts"]:
            where = f"under '{ic['parent']}'" if ic["parent"] else "outside any section"
            _add(out, cfg, "internal_connections",
                 f"Internal Connections is {where}; it belongs only as a subsection of the parts "
                 f"section (Internals, or Composition in a solution architecture), and is optional", "Internal Connections")
        elif not composite:
            _add(out, cfg, "internal_connections",
                 "Internal Connections needs the parts section modelled as a composite structure "
                 "(front matter model.kind: composite-structure); its table is not read", "Internal Connections")
        elif not m.nodes:
            _add(out, cfg, "internal_connections",
                 "Internal Connections is present but the parts section lists no parts; remove it, "
                 "or add the parts it connects", "Internal Connections")

    for n in m.nodes:
        if not n.id:
            _add(out, cfg, "node_missing_id", f"node '{n.label}' has no identifier")
            continue
        held = n.attrs.get("id_attr")
        if held:
            want = cfg.attr_for(n.id)
            local_held = held == cfg.local_attr
            if cfg.is_local(n.id) != local_held and cfg.has_local:
                _add(out, cfg, "id_attr_mismatch",
                     f"{n.id} is held in '{held}' but belongs in '{want}'; a local id "
                     f"must never pass for a catalogue one, nor the reverse", n.id)
        if n.id in seen:
            _add(out, cfg, "node_duplicate_id",
                 f"{n.id} appears twice, likely a copy-paste", n.id)
        seen.setdefault(n.id, n)
        mx = n.attrs.get("mxcell_id")
        if mx and mx != cfg.cell_id_for(n.id):
            _add(out, cfg, "node_id_mismatch",
                 f"shape id is '{mx}' but should be '{cfg.cell_id_for(n.id)}' for {n.id}, "
                 f"so duplication stays detectable", n.id)

    for cid, port in m.attrs.get("detached_ports", []):
        _add(out, cfg, "port_detached",
             f"port square {cid} ({port}) is not on its box (on the layer or in a group), so its "
             f"lines end nowhere (model sync puts it back on the box it straddles)", cid)
    for cid, what, have, _want_id, want in m.attrs.get("overlays_on_wrong_layer", []):
        _add(out, cfg, "overlay_layer",
             f"{cid} is a {what} on the '{have}' layer; it belongs on '{want}' (model sync moves it)", cid)

    ids = m.node_ids() | {p["id"] for p in m.attrs.get("boundary_ports", [])}
    for e in m.edges:
        where = e.key
        if not e.id:
            _add(out, cfg, "edge_missing_id", "connector has no identifier", where)
        if not e.label:
            _add(out, cfg, "edge_unlabelled", "connector does not say what flows", where)
        if not e.source or not e.target:
            _add(out, cfg, "edge_dangling", "connector has a free end", where)
            continue
        for role, v in (("source", e.source), ("target", e.target)):
            if v not in ids:
                _add(out, cfg, "edge_unknown_endpoint",
                     f"{role} '{v}' is not an identified node", where)

    out += ports(m, cfg)

    for sc in m.scenarios:
        nums = [s.step for s in sc.steps]
        if not sc.key:
            _add(out, cfg, "step_missing_fields", "scenario has no key")
        for s in sc.steps:
            if not s.step or not s.actor:
                _add(out, cfg, "step_missing_fields",
                     f"step '{s.action}' is missing a number or an actor", sc.key)
            for role, claimed in (("from", s.attrs.get("from") or s.attrs.get("from_abb")),
                                  ("to", s.attrs.get("to") or s.attrs.get("to_abb"))):
                real = s.actor if role == "from" else s.target
                if claimed and real and claimed != real:
                    _add(out, cfg, "step_endpoint_mismatch",
                         f"step {s.step} asserts {role}={claimed} but resolves to {real}; "
                         f"it was re-pointed without updating the data", sc.key)
        uniq = sorted(set(nums))
        if uniq and uniq != list(range(1, len(uniq) + 1)):
            _add(out, cfg, "step_not_contiguous",
                 f"step numbers are {uniq}; they must run contiguously from 1", sc.key)
        out += start_finish(m, sc, cfg)

    return out


def ports(m: Model, cfg) -> list:
    """A port is provided or consumed, never both: a box's port named at the provider end
    of one line and at the consumer end of another has been confused with another port.

    In an edge table the source is the provider and the target the consumer; a table
    that binds them the other way round is read the same way, so the rule follows the
    table's roles, not the arrow's direction.
    """
    out, seen = [], {}
    for e in m.edges:
        for box, port, role in ((e.source, e.source_port, "source"),
                                (e.target, e.target_port, "target")):
            if box and port:
                seen.setdefault((box, port), {}).setdefault(role, e.key)
    for (box, port), roles in sorted(seen.items()):
        if len(roles) > 1:
            _add(out, cfg, "port_direction",
                 f"{box} port {port} is at the source end of {roles['source']} and the "
                 f"target end of {roles['target']}; a port is provided or required, not both",
                 f"{box}.{port}")
    return out


def start_finish(m: Model, sc, cfg) -> list:
    """A declared Start is the first step's actor, a declared Finish the last step's actor
    or target, and both are boxes of this model: a scenario's ports, or its start and end
    events, which a composite pattern that runs it joins to."""
    out = []
    if not (sc.start or sc.finish) or not sc.steps:
        return out
    ids = m.node_ids()
    first, last = sc.steps[0], sc.steps[-1]
    for role, box, allowed, says in (
            ("Start", sc.start, [first.actor], f"the first step's actor, {first.actor or '(none)'}"),
            ("Finish", sc.finish, [last.actor, last.target],
             f"the last step's actor or target, {' or '.join(x for x in (last.actor, last.target) if x) or '(none)'}")):
        if not box:
            continue
        if ids and box not in ids:
            _add(out, cfg, "scenario_start_finish",
                 f"{role} {box} is not a box of this pattern", sc.key)
        elif box not in [a for a in allowed if a]:
            _add(out, cfg, "scenario_start_finish",
                 f"{role} {box} is not {says}", sc.key)
    return out


def catalogue(m: Model, cfg) -> list:
    out = []
    if not any(c.entity == "node" for c in cfg.catalogues):
        return out                      # none declared: there is nothing to check against

    known, problems = load_catalogue(cfg)
    for cat, msg in problems:
        _add(out, cfg, "catalogue_unreadable", msg, cat.path)
    if not known:
        # Every catalogue failed, and each failure is already reported. Flagging every
        # node as unknown on top of that would bury the one finding that matters.
        return out

    for n in m.nodes:
        if n.id and not cfg.is_local(n.id) and n.id not in known:
            _add(out, cfg, "not_in_catalogue", f"{n.id} is not in the catalogue", n.id)
    return out


def mapping(m: Model, cfg) -> list:
    """Every local node says what it realises, partly covers, or leaves as a gap.

    Only local nodes need a row. A catalogued node is its own mapping, which is why a
    row for one is reported rather than silently carried.
    """
    out = []
    if not cfg.has_local:
        return out
    rows = m.attrs.get("mapping", [])
    locals_ = {n.id for n in m.nodes if cfg.is_local(n.id)}
    by_local = {}
    known, _problems = (load_catalogue(cfg) if any(c.entity == "node" for c in cfg.catalogues)
                        else (set(), []))
    drawn = m.node_ids()
    sec = cfg.mapping.section

    for r in rows:
        lid, tgt, rel = r["local"], r["maps_to"], r["relationship"]
        where = f"{sec}: {lid}"
        by_local.setdefault(lid, []).append(r)
        if not cfg.is_local(lid):
            _add(out, cfg, "mapping_invalid",
                 f"{lid} is not a local id; only local ids belong here", where)
            continue
        if lid not in locals_:
            _add(out, cfg, "mapping_unknown_local",
                 f"{lid} has a mapping row but is not a node in this document", where)
        if rel not in MAPPING_RELATIONSHIPS:
            _add(out, cfg, "mapping_invalid",
                 f"relationship '{rel or '(blank)'}' must be one of "
                 f"{', '.join(MAPPING_RELATIONSHIPS)}", where)
            continue
        if rel == "gap" and tgt:
            _add(out, cfg, "mapping_invalid",
                 f"{lid} is a gap but names {tgt}; a gap has no target", where)
        if rel != "gap" and not tgt:
            _add(out, cfg, "mapping_invalid",
                 f"{lid} is '{rel}' but names no target", where)
        if tgt:
            if cfg.is_local(tgt):
                _add(out, cfg, "mapping_invalid",
                     f"{lid} maps to {tgt}, another local id; map to the catalogue", where)
            elif known and tgt not in known:
                _add(out, cfg, "mapping_not_in_catalogue",
                     f"{lid} maps to {tgt}, which is not in the catalogue", where)
            if rel == "realises" and tgt in drawn:
                _add(out, cfg, "mapping_duplicates_node",
                     f"{lid} realises {tgt}, which is also drawn here; one concept, two "
                     f"boxes", where)

    for lid in sorted(locals_):
        if lid not in by_local:
            _add(out, cfg, "mapping_missing",
                 f"{lid} has no row in {sec}; say what it realises, or that it is a gap",
                 lid)
    return out


def composition(m: Model, cfg) -> list:
    """Participation steps, which run another pattern's scenario: see composition.py. Nothing is read
    for a document without a Uses column."""
    from . import composition as composition_mod
    return composition_mod.findings(m, cfg)


def links(m: Model, cfg) -> list:
    """Boxes a [[links]] rule matches but whose page is not found: see links.py."""
    from . import links as links_mod
    return links_mod.findings(m, cfg)


def pattern_types(m: Model, cfg) -> list:
    """A document's pattern type against its boxes, and what it implements: see
    pattern_types.py. Nothing is read when no types are bound and nothing is implemented."""
    from . import pattern_types as types_mod
    return types_mod.findings(m, cfg)


def controls(doc: Model, cfg, diagram: Model = None) -> list:
    """The controls table, and with a diagram its badges: see controls.py."""
    from . import controls as controls_mod
    return controls_mod.findings(doc, cfg, diagram)


def check(doc: Model, cfg, diagram: Model = None) -> list:
    """Every rule that applies to a document, and to its diagram when there is one."""
    findings = (structural(doc, cfg) + catalogue(doc, cfg) + mapping(doc, cfg)
                + composition(doc, cfg) + links(doc, cfg) + pattern_types(doc, cfg)
                + controls(doc, cfg, diagram))
    if diagram is not None:
        findings += [f for f in structural(diagram, cfg)
                     if f.rule in ("node_duplicate_id", "id_attr_mismatch",
                                   "edge_dangling", "edge_unknown_endpoint",
                                   "step_endpoint_mismatch", "step_not_contiguous",
                                   "overlay_layer", "port_detached")]
        findings += agreement(doc, diagram, cfg)
        if doc.attrs.get("model", {}).get("kind") == "composite-structure":
            boundaries = diagram.attrs.get("composite_boundaries", [])
            if len(boundaries) != 1:
                _add(findings, cfg, "composite_boundary",
                     f"expected one composite boundary, found {len(boundaries)}")
            else:
                boundary = boundaries[0]
                boxes = diagram.attrs.get("composite_boxes", {})
                outer = boxes.get(boundary)
                geometry_valid = diagram.attrs.get("composite_geometry_valid", {})
                if not diagram.attrs.get("composite_boundary_on_base", {}).get(boundary):
                    _add(findings, cfg, "composite_boundary",
                         "composite boundary must be a vertex on the structure layer")
                if "swimlane" in diagram.attrs.get("composite_boundary_style", {}).get(boundary, "").split(";"):
                    _add(findings, cfg, "composite_boundary", "composite boundary must be a simple box")
                if (not geometry_valid.get(boundary) or outer is None
                        or outer[2] <= 0 or outer[3] <= 0):
                    _add(findings, cfg, "composite_boundary",
                         "composite boundary must have positive width and height")
                for n in diagram.nodes:
                    box = boxes.get(n.attrs.get("mxcell_id"))
                    if n.attrs.get("composite_parent") != boundary:
                        _add(findings, cfg, "composite_part",
                             f"{n.id} is not contained by the composite boundary", n.id)
                    if "shape=component" in n.attrs.get("composite_style", "").split(";"):
                        _add(findings, cfg, "composite_part",
                             f"{n.id} is not drawn as a simple box", n.id)
                    if (not geometry_valid.get(n.attrs.get("mxcell_id")) or outer is None
                            or box is None or box[2] <= 0 or box[3] <= 0
                            or (box[0] < outer[0] or box[1] < outer[1]
                            or box[0] + box[2] > outer[0] + outer[2]
                            or box[1] + box[3] > outer[1] + outer[3])):
                        _add(findings, cfg, "composite_part",
                             f"{n.id} is not geometrically inside the boundary", n.id)
                    source = next((p for p in doc.nodes if p.id == n.id), None)
                    if source:
                        def text(label):
                            label = re.sub(r"<br\s*/?>|</?(?:div|p)>", " ", label, flags=re.I)
                            return " ".join(html.unescape(re.sub(r"<[^>]*>", "", label)).split())
                        if text(n.attrs.get("composite_label", "")) != text(composite_part_label(source)):
                            _add(findings, cfg, "composite_part",
                                 f"{n.id} name or description disagrees with the document", n.id)
            for nid in sorted(doc.node_ids() ^ diagram.node_ids()):
                _add(findings, cfg, "composite_part",
                     f"{nid} is not present on both the document and diagram", nid)
            expected = doc.attrs.get("boundary_ports", [])
            actual = diagram.attrs.get("boundary_ports", [])
            label_cells = diagram.attrs.get("boundary_port_labels", [])
            for side, ports in (("document", expected), ("diagram", actual)):
                ids = [p["id"] for p in ports]
                for ident in sorted({i for i in ids if ids.count(i) > 1}):
                    _add(findings, cfg, "composite_port", f"{ident} is duplicated in the {side}", ident)
            wanted = {p["id"]: p for p in expected}
            found = {p["id"]: p for p in actual}
            label_ids = [p["id"] for p in label_cells]
            for ident in sorted({i for i in label_ids if label_ids.count(i) > 1}):
                _add(findings, cfg, "composite_port", f"{ident} has duplicate labels", ident)
            for ident in sorted(set(label_ids) - wanted.keys()):
                _add(findings, cfg, "composite_port", f"{ident} has a label without a document port", ident)
            labels = {p["id"]: p for p in label_cells}
            for ident in sorted(wanted.keys() | found.keys()):
                a, b = wanted.get(ident), found.get(ident)
                if a is None or b is None:
                    _add(findings, cfg, "composite_port", f"{ident} is not present on both sides", ident)
                elif (a["direction"] not in ("provided", "required")
                      or a["direction"] != b["direction"]
                      or b["label"] != boundary_port_number(ident)
                      or len(boundaries) != 1 or b["parent"] not in
                      (boundaries[0], diagram.attrs.get("composite_base_id"))):
                    _add(findings, cfg, "composite_port",
                         f"{ident} direction, label or boundary disagrees", ident)
                elif not port_fill_shows_direction(b.get("style"), a["direction"]):
                    _add(findings, cfg, "composite_port",
                         f"{ident} square should be {'dark' if a['direction'] == 'provided' else 'white'} "
                         f"for a {a['direction']} port; run model sync", ident)
                elif len(boundaries) == 1:
                    port_box = diagram.attrs.get("composite_boxes", {}).get(b["mxcell_id"])
                    outer_box = diagram.attrs.get("composite_boxes", {}).get(boundaries[0])
                    valid = diagram.attrs.get("composite_geometry_valid", {}).get(b["mxcell_id"])
                    side = b.get("side") or port_side(a["direction"])
                    on_side = False
                    if valid and port_box is not None and outer_box is not None:
                        cx, cy = port_box[0] + port_box[2] / 2, port_box[1] + port_box[3] / 2
                        ox, oy, ow, oh = outer_box
                        if side in ("left", "right"):
                            on_side = (abs(cx - (ox if side == "left" else ox + ow)) <= 1
                                       and port_box[1] >= oy and port_box[1] + port_box[3] <= oy + oh)
                        else:
                            on_side = (abs(cy - (oy if side == "top" else oy + oh)) <= 1
                                       and port_box[0] >= ox and port_box[0] + port_box[2] <= ox + ow)
                    if (not on_side or port_box[2] <= 0 or port_box[3] <= 0
                            or abs(port_box[2] - port_box[3]) > 1):
                        _add(findings, cfg, "composite_port",
                             f"{ident} is not positioned on its boundary side", ident)
                label = labels.get(ident)
                if a is not None and b is not None:
                    label_box = diagram.attrs.get("composite_boxes", {}).get(label["mxcell_id"]) if label else None
                    port_box = diagram.attrs.get("composite_boxes", {}).get(b["mxcell_id"])
                    side = b.get("side") or port_side(a["direction"])

                    def outside(lb, pb):
                        return {"left": lb[0] + lb[2] <= pb[0], "right": lb[0] >= pb[0] + pb[2],
                                "top": lb[1] + lb[3] <= pb[1], "bottom": lb[1] >= pb[1] + pb[3]}[side]
                    if (not label or label["parent"] != b["mxcell_id"]
                            or " ".join(label["label"].split()) != " ".join(boundary_port_label(a).split())
                            or label_box is None or port_box is None
                            or not outside(label_box, port_box)):
                        _add(findings, cfg, "composite_port",
                             f"{ident} adjacent label is missing, incorrect or on the wrong side", ident)
    return findings


def agreement(doc: Model, diagram: Model, cfg) -> list:
    """Where the document and the diagram disagree, in both directions."""
    out = []
    d_nodes, g_nodes = doc.node_ids(), diagram.node_ids()
    d_edges, g_edges = doc.edge_ids(), diagram.edge_ids()

    for i in sorted(d_nodes - g_nodes):
        _add(out, cfg, "doc_not_in_diagram", f"{i} is in the document but not on the diagram", i)
    for i in sorted(g_nodes - d_nodes):
        _add(out, cfg, "diagram_not_in_doc", f"{i} is on the diagram but not in the document", i)
    for i in sorted(d_edges - g_edges):
        _add(out, cfg, "doc_not_in_diagram",
             f"{i} is in the document but no connector carries it", i)
    for i in sorted(g_edges - d_edges):
        _add(out, cfg, "diagram_not_in_doc",
             f"{i} is on a connector but not in the document", i)

    # An edge present in both but wired differently is the quietest and worst defect.
    by_id = {e.id: e for e in diagram.edges if e.id}
    for e in doc.edges:
        g = by_id.get(e.id)
        if not g or not e.source or not e.target:
            continue
        if (g.source, g.target) != (e.source, e.target):
            _add(out, cfg, "step_endpoint_mismatch",
                 f"{e.id} is {e.source}->{e.target} in the document but "
                 f"{g.source}->{g.target} on the diagram", e.id)
            continue
        for end in ("source_port", "target_port"):
            want, got = getattr(e, end), getattr(g, end)
            if want != got:
                _add(out, cfg, "port_mismatch",
                     f"{e.id} {end.replace('_', ' ')} is '{want or '(none)'}' in the document "
                     f"but '{got or '(none)'}' on the diagram; run model sync", e.id)

    # A participation step: the overlay arrow carries it as `uses`.
    g_scen = {s.key: {st.step: st for st in s.steps} for s in diagram.scenarios}
    for sc in doc.scenarios:
        drawn = g_scen.get(sc.key, {})
        for st in sc.steps:
            g = drawn.get(st.step)
            if g is not None and (st.uses or g.uses) and st.uses != g.uses:
                _add(out, cfg, "step_uses_mismatch",
                     f"step {st.step} uses '{st.uses or '(none)'}' in the document but "
                     f"'{g.uses or '(none)'}' on the diagram; run model sync", sc.key)

    # The participating patterns' regions: one per participating pattern, no more.
    from .drawio import participants, REGIONS_LAYER
    want = {p[0] for p in participants(doc, cfg)}
    drawn = {r["participant"] for r in diagram.attrs.get("regions", [])}
    for p in sorted(want - drawn):
        _add(out, cfg, "step_uses_mismatch",
             f"{p} has no region on the {REGIONS_LAYER} layer; run model sync", p)
    for p in sorted(drawn - want):
        _add(out, cfg, "step_uses_mismatch",
             f"the region for {p} is on the diagram but no step runs it; run model sync", p)
    return out


def worst(findings) -> str:
    if any(f.severity == "error" for f in findings):
        return "error"
    if any(f.severity == "warn" for f in findings):
        return "warn"
    return "ok"
