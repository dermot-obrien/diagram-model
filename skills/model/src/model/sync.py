# SPDX-License-Identifier: Apache-2.0
"""Reconcile a document's model with an existing diagram, preserving layout.

The division of ownership is the whole point:

    the document owns   what exists, and what connects to what
    the diagram owns    where things sit, how edges route, how they look

So sync adds shapes for new rows, updates labels, flags shapes whose row has gone, and
does not touch the geometry of anything that survives. Regeneration that moved the
author's boxes would be abandoned after the first use, so geometry is never rewritten.

It works on the XML tree rather than through the Model, because a real diagram holds
bands, legends, annotations and swimlanes that the model has no place for. Anything
without a recognised identifier is left exactly as it was.

Scenario overlays are the exception: they are derived from the steps table, so they are
regenerated wholesale. Hand edits to an overlay will not survive, which is the correct
trade for contiguity and endpoint agreement holding by construction; a step whose
endpoints are unchanged still keeps the routing and badge position the author gave it.

Sync rebuilds only what it derives, and only the layers it owns: each scenario's
`lyr-<key>`, the Participating patterns layer, and the Controls, Risks and Delivery
layers. An owned layer that survives keeps its place, name and visibility, and one is
removed only when nothing an author put there is left on it. Every other layer, whatever
its id, is the author's and is left exactly as it was, with its children.
"""
from __future__ import annotations

import html
import math
import os
import copy
import re
import xml.etree.ElementTree as ET

from . import palette as palette_mod
from .drawio import (REGIONS_LAYER, REGIONS_LAYER_ID, overlays_on_wrong_layer, REGION_STYLE, regions, region_cell_id,
                     participant_names, uses_label, link_attrs, node_label, box_style,
                     key_cells, KEY_ATTR, KEY_GAP, edge_style, style_value, STYLE_DEFAULTS)
from .drawio import (NODE_W, NODE_H, ROW_GAP, MARGIN, BADGE, OBJECT_TAGS, RESERVED,
                     FLOW_USES_STYLE, PORT_OF, PORT_STYLE, PORT_X, port_size, port_end_style,
                     is_legacy_port_style, BOX_PORT, is_copy, box_port_cell_id, box_port_sides,
                     box_ports_wanted, _strip_html, PART_STYLE,
                     BOUNDARY_PORT_STYLE, BOUNDARY_PORT_W, BOUNDARY_PORT_H, BOUNDARY_PORT_STEP,
                     BOUNDARY_PORT_LABEL_W, BOUNDARY_PORT_LABEL_H, COMPOSITE_STYLE, PART_H,
                     boundary_port_number, boundary_port_label, boundary_port_label_style,
                     port_side, port_label_geometry,
                     composite_part_label, composite_edge_style, COMPOSITE_EDGE_STYLES,
                     LEGACY_COMPOSITE_EDGE_STYLES, LEGACY_BOUNDARY_PORT_STYLES,
                     GENERATED_BOUNDARY_PORT_STYLES, boundary_port_style,
                     composite_key_cells, composite_key_top)

ORPHAN_STYLE = "strokeColor=#DC2626;strokeWidth=3;dashed=1;"


class Change:
    __slots__ = ("action", "kind", "id", "detail")

    def __init__(self, action, kind, ident, detail=""):
        self.action, self.kind, self.id, self.detail = action, kind, ident, detail

    def __str__(self):
        d = f"  {self.detail}" if self.detail else ""
        return f"{self.action:<8} {self.kind:<5} {self.id}{d}"

    def to_dict(self):
        return {"action": self.action, "kind": self.kind, "id": self.id, "detail": self.detail}


def _first(attrs, names):
    for n in names:
        if attrs.get(n):
            return attrs[n]
    return ""


def _obj_of(el):
    """(object_element, mxCell_element) for a cell, whichever wrapper it uses."""
    if el.tag in OBJECT_TAGS:
        mx = el.find("mxCell")
        return (el, mx) if mx is not None else (None, None)
    if el.tag == "mxCell":
        return None, el
    return None, None


def _attrs_of(obj, mx):
    return {k: v for k, v in obj.attrib.items() if k not in RESERVED} if obj is not None else {}


def _label_of(obj, mx):
    return (obj.get("label") if obj is not None else mx.get("value")) or ""


def _set_label(obj, mx, value):
    if obj is not None:
        obj.set("label", value)
    else:
        mx.set("value", value)


def _sync_boundary_ports(root, doc, path, boundary, geometry, base_id, ports, labels, dry_run, prune):
    changes = []
    wanted = doc.attrs.get("boundary_ports", [])
    ids = [p["id"] for p in wanted]
    if len(set(ids)) != len(ids):
        raise SystemExit(f"  ! {path}: duplicate port in document")
    if any(p["direction"] not in ("provided", "required") for p in wanted):
        raise SystemExit(f"  ! {path}: invalid boundary port direction")
    boundary_id = boundary.get("id")
    bx, by = float(geometry.get("x") or 0), float(geometry.get("y") or 0)
    width = float(geometry.get("width"))
    height = float(geometry.get("height"))
    side_y = {"provided": 2.0, "required": 2.0}
    for ident, (_el, obj, mx) in ports.items():
        g = mx.find("mxGeometry")
        if g is None or mx.get("parent") not in (boundary_id, base_id):
            raise SystemExit(f"  ! {path}: port {ident} has no geometry or invalid parent")
        try:
            y = float(g.get("y") or 0) - (by if mx.get("parent") == base_id else 0)
        except ValueError:
            raise SystemExit(f"  ! {path}: invalid boundary port geometry")
        if obj.get("direction") in side_y and port_side(obj.get("direction"), obj.get("side", "")) in ("left", "right"):
            side_y[obj.get("direction")] = max(side_y[obj.get("direction")], y)
    for port in wanted:
        ident, direction = port["id"], port["direction"]
        if ident not in ports:
            side_y[direction] += BOUNDARY_PORT_STEP
            changes.append(Change("add", "port", ident, "placed at the boundary"))
            if dry_run:
                continue
            obj = ET.SubElement(root, "object", {"id": f"boundary-port-{ident}",
                                "boundary_port": ident, "direction": direction})
            mx = ET.SubElement(obj, "mxCell", {"style": boundary_port_style(direction), "vertex": "1",
                                               "parent": boundary_id})
            ET.SubElement(mx, "mxGeometry", {"y": str(int(side_y[direction])), "as": "geometry"})
            ports[ident] = (obj, obj, mx)
        _el, obj, mx = ports[ident]
        g = mx.find("mxGeometry")
        changed_side = obj.get("direction") != direction
        # A port the author has put on the top or bottom side (attribute `side`) keeps
        # its x and has its y held to that side; one on the left or right the reverse.
        side = port_side(direction, "" if changed_side else obj.get("side", ""))
        if side in ("top", "bottom"):
            fixed = (0 if side == "top" else height) - BOUNDARY_PORT_H / 2
            fixed += by if mx.get("parent") == base_id else 0
            axis = "y"
        else:
            fixed = (0 if side == "left" else width) - BOUNDARY_PORT_W / 2
            fixed += bx if mx.get("parent") == base_id else 0
            axis = "x"
        number = boundary_port_number(ident)
        # A square still in a generated style takes its direction's; one styled by hand keeps it.
        want_style = boundary_port_style(direction)
        if mx.get("style") in GENERATED_BOUNDARY_PORT_STYLES and mx.get("style") != want_style:
            changes.append(Change("update", "port", ident, "square style"))
            if not dry_run:
                mx.set("style", want_style)
        if (changed_side or _label_of(obj, mx) != number
                or g.get(axis) != str(int(fixed))
                or g.get("width") != str(BOUNDARY_PORT_W) or g.get("height") != str(BOUNDARY_PORT_H)):
            changes.append(Change("update", "port", ident, "square and direction"))
            if not dry_run:
                if changed_side:
                    side_y[direction] += BOUNDARY_PORT_STEP
                    y = side_y[direction] + (by if mx.get("parent") == base_id else 0)
                    g.set("y", str(int(y)))
                obj.set("direction", direction)
                if changed_side:
                    obj.attrib.pop("side", None)
                _set_label(obj, mx, number)
                g.set(axis, str(int(fixed)))
                g.set("width", str(BOUNDARY_PORT_W))
                g.set("height", str(BOUNDARY_PORT_H))
        label_text = boundary_port_label(port)
        label_x, label_y = port_label_geometry(side)
        if ident not in labels:
            changes.append(Change("add", "port-label", ident, "adjacent description"))
            if dry_run:
                continue
            lab = ET.SubElement(root, "object", {"id": f"boundary-port-label-{ident}",
                                "boundary_port_label": ident})
            lm = ET.SubElement(lab, "mxCell", {"vertex": "1"})
            ET.SubElement(lm, "mxGeometry", {"as": "geometry"})
            labels[ident] = (lab, lab, lm)
        _lel, lab, lm = labels[ident]
        lg = lm.find("mxGeometry")
        if lg is None:
            raise SystemExit(f"  ! {path}: label for port {ident} has no geometry")
        style = boundary_port_label_style(direction, side)
        text_changed = _norm(_label_of(lab, lm)) != _norm(label_text)
        # An author may move or resize a label; it keeps its place while it stays on the
        # port's side, as parts and port squares keep theirs.
        if (text_changed or lm.get("parent") != obj.get("id")
                or lm.get("style") != style or not _label_on_side(lg, side)):
            changes.append(Change("update", "port-label", ident, "text and placement"))
            if not dry_run:
                if text_changed:
                    _set_label(lab, lm, label_text)
                lm.set("parent", obj.get("id"))
                lm.set("style", style)
                lg.attrib.update({"x": str(label_x), "y": str(label_y), "width": str(BOUNDARY_PORT_LABEL_W),
                                  "height": str(BOUNDARY_PORT_LABEL_H)})
    for ident in (ports.keys() | labels.keys()) - set(ids):
        changes.append(Change("remove" if prune else "orphan", "port", ident, "no row in the document"))
        if not dry_run:
            for entry in (ports.get(ident), labels.get(ident)):
                if entry:
                    if prune:
                        root.remove(entry[0])
                    else:
                        _mark_orphan(entry[2])
    if not dry_run:
        geometry.set("height", str(int(max(float(geometry.get("height")),
                                           max(side_y.values()) + BOUNDARY_PORT_H + 10))))
    return changes


def _seen(label) -> str:
    """A label as a reader sees it, case kept: an author's line breaks and spacing are not
    a different label."""
    s = re.sub(r"<br\s*/?>|<div>|</div>|<p>|</p>", " ", str(label or ""), flags=re.I)
    return re.sub(r"\s+", " ", html.unescape(_strip_html(s))).strip()


def _norm(label) -> str:
    """A label as a reader sees it: line breaks as spaces, tags and entities gone."""
    return _seen(label).lower()


def _label_keys(label) -> list:
    """Every form of a label a row might be written as.

    Hand-drawn shapes usually carry a name and a description: `<b>Q&A agent</b><br/>
    retrieve and synthesise`. A row names the component, not its caption, so the whole
    label, its first line, and its leading bold run are all offered as matches.
    """
    raw = str(label or "")
    keys = [_norm(raw), _norm(re.split(r"<br\s*/?>|<div>|\n", raw, 1, flags=re.I)[0])]
    bold = re.match(r"\s*<b>(.*?)</b>", raw, re.I | re.S)
    if bold:
        keys.append(_norm(bold.group(1)))
    out = []
    for k in keys:
        if k and k not in out:
            out.append(k)
    return out


def _names_row(label, nid, name) -> bool:
    """Whether a shape's label already names its row, so is the author's formatting of it.

    It does when its whole text, first line or leading bold run is the row's name or
    `id name`, when one of those starts with either and a caption follows, or when its
    first line is the identifier itself, as in `SBB-018.2` above `Kong gateway`. Sync
    rewrites only a label that does none of these, because replacing an author's label
    loses its identifier line, its captions and its short form of the name.
    """
    targets = {t for t in (_norm(name), _norm(f"{nid} {name}")) if t}
    for k in _label_keys(label):
        if k in targets or any(k.startswith(t + " ") for t in targets):
            return True
    first = re.split(r"<br\s*/?>|<div>|\n", str(label or ""), 1, flags=re.I)[0]
    return bool(nid) and _norm(first) == _norm(nid)


def _cell_id(obj, mx):
    return obj.get("id") if obj is not None else mx.get("id")


def _rename_cell(root, old, new):
    """Give a cell a new id and follow every reference to it: parents, edge ends."""
    for el in root.iter():
        for k in ("id", "parent", "source", "target"):
            if el.get(k) == old:
                el.set(k, new)


def _wrap(root, el):
    """Turn a bare mxCell into an object-wrapped one, in place, keeping z-order."""
    if el.tag != "mxCell":
        return el, el.find("mxCell")
    idx = list(root).index(el)
    obj = ET.Element("object")
    obj.set("id", el.get("id"))
    obj.set("label", el.get("value") or "")
    for k in ("id", "value"):
        if k in el.attrib:
            del el.attrib[k]
    root.remove(el)
    obj.append(el)
    root.insert(idx, obj)
    return obj, el


def _sync_link(root, cfg, nid, drawn_nodes, page_dir, dry_run) -> list:
    """Keep a box's draw.io link in step with the [[links]] rules: set it when a rule
    resolves the id, remove it when a rule matches but no longer resolves. A box no rule
    matches keeps whatever link its author gave it."""
    from . import links
    link = links.resolve(cfg, nid, page_dir)
    if link is None:
        return []
    el, obj, mx = drawn_nodes[nid]
    want = link_attrs(cfg, nid, page_dir)
    have = {k: obj.get(k) for k in ("link", "linkTarget") if obj is not None and obj.get(k)}
    if want == have:
        return []
    if want:
        change = Change("update", "node", nid, f"link -> {want['link']}")
        if not dry_run:
            if obj is None:
                obj, mx = _wrap(root, el)
                drawn_nodes[nid] = (obj, obj, mx)
            for k in ("link", "linkTarget"):
                obj.attrib.pop(k, None)
            for k, v in want.items():
                obj.set(k, v)
        return [change]
    if not have:
        return []
    if not dry_run:
        for k in ("link", "linkTarget"):
            obj.attrib.pop(k, None)
    return [Change("update", "node", nid, f"link removed; {link.problem}")]


def sync(doc, path, cfg, prune=False, dry_run=False, adopt=False) -> list:
    """Reconcile `path` with the model `doc`. Returns the changes made or proposed.

    With `adopt`, shapes that carry no identifier but whose label matches a row are
    tagged in place rather than duplicated. That is how a hand-drawn diagram joins the
    model without losing its layout.
    """
    tree = ET.parse(path)
    palette_mod.tree_apply(tree.getroot(), cfg.palette, inverse=True)
    page_dir = os.path.dirname(os.path.abspath(path))
    mxfile = tree.getroot()
    diagrams = mxfile.findall("diagram")
    if not diagrams:
        raise SystemExit(f"  ! {path} has no pages")
    page = diagrams[0]
    gm = page.find("mxGraphModel")
    if gm is None:
        raise SystemExit(
            f"  ! {path} is compressed, so it cannot be edited in place.\n"
            f"    Save it with Compressed unticked in draw.io Preferences, or normalise it:\n"
            f'    drawio -x -f xml -u -o "{path}" "{path}"')
    root = gm.find("root")

    id_attrs = cfg.node_attrs
    edge_attr = cfg.edge_id_attr

    layers = [el for el in root
              if el.tag == "mxCell" and el.get("parent") == "0" and el.get("id") != "0"]
    base_id = layers[0].get("id") if layers else "1"

    # Overlays an editor left on the wrong layer go back to their own, where they were.
    changes_first = []
    items = []
    for el in root:
        obj, mx = _obj_of(el)
        if mx is not None:
            items.append((_cell_id(obj, mx), mx.get("parent"), _attrs_of(obj, mx), mx))
    found = overlays_on_wrong_layer([(i, p, a) for i, p, a, _m in items],
                                    {l.get("id"): l.get("value", "") for l in layers}, cfg)
    mx_of = {i: m for i, _p, _a, m in items}
    for cid, what, have, want_id, want in found:
        changes_first.append(Change("move", "overlay", cid, f"{what}: {have} -> {want}"))
        if not dry_run:
            mx_of[cid].set("parent", want_id)
    changes_first += _reattach(root, cfg, {l.get("id") for l in layers}, base_id, dry_run)
    composite = doc.attrs.get("model", {}).get("kind") == "composite-structure"
    boundary = None
    if composite:
        boundaries = [el for el in root if el.get("composite_boundary") == "1"]
        if len(boundaries) != 1:
            raise SystemExit(f"  ! {path}: expected exactly one composite boundary, found {len(boundaries)}")
        boundary = boundaries[0]
        boundary_cell = boundary.find("mxCell")
        geometry = boundary.find("mxCell/mxGeometry")
        if boundary_cell is None or boundary_cell.get("vertex") != "1" or boundary_cell.get("parent") != base_id:
            raise SystemExit(f"  ! {path}: composite boundary must be a vertex on the structure layer")
        try:
            if geometry is None or float(geometry.get("width")) <= 0 or float(geometry.get("height")) <= 0:
                raise ValueError
        except (TypeError, ValueError):
            raise SystemExit(f"  ! {path}: composite boundary must have positive width and height")

    # ------------------------------------------------- index what is already drawn
    drawn_nodes, drawn_edges, max_y = {}, {}, MARGIN
    composite_max_y = 36
    bare_nodes, bare_edges = [], []
    boundary_ports = {}
    boundary_labels = {}
    ports_drawn = {}
    box_ports_drawn = {}
    copies = {}                                  # {box id: [cell id of each copy]}
    for el in list(root):
        obj, mx = _obj_of(el)
        if mx is None:
            continue
        attrs = _attrs_of(obj, mx)
        if attrs.get("scenario") or attrs.get("participant"):
            continue
        if attrs.get("boundary_port"):
            ident = attrs["boundary_port"]
            if ident in boundary_ports:
                raise SystemExit(f"  ! {path}: duplicate boundary port {ident}")
            boundary_ports[ident] = (el, obj, mx)
            continue
        if attrs.get("boundary_port_label"):
            ident = attrs["boundary_port_label"]
            if ident in boundary_labels:
                raise SystemExit(f"  ! {path}: duplicate boundary port label {ident}")
            boundary_labels[ident] = (el, obj, mx)
            continue
        if attrs.get(PORT_OF):
            ports_drawn.setdefault(attrs[PORT_OF], {})[attrs.get("port_end", "")] = el
            continue                             # a port label: see _sync_ports
        if attrs.get(BOX_PORT):
            box_ports_drawn.setdefault((mx.get("parent"), attrs[BOX_PORT]), []).append((el, obj, mx))
            continue                             # a port square on a box: see _sync_box_ports
        if attrs.get(KEY_ATTR):
            continue                             # the key: see _sync_key
        if _first(attrs, _overlay_attrs(cfg)):
            continue                             # a control, risk or delivery badge: see _sync_controls
        if mx.get("vertex") == "1":
            nid = _first(attrs, id_attrs)
            if nid and is_copy(attrs):
                copies.setdefault(nid, []).append(_cell_id(obj, mx))
                continue                         # a copy of a box: lines and ports may stay on it
            if nid:
                drawn_nodes[nid] = (el, obj, mx)
            else:
                bare_nodes.append(el)
            g = mx.find("mxGeometry")
            if composite and mx.get("parent") == boundary.get("id") and g is not None:
                try:
                    composite_max_y = max(composite_max_y, float(g.get("y") or 0) + float(g.get("height") or 0))
                except ValueError:
                    raise SystemExit(f"  ! {path}: invalid geometry inside composite boundary")
            if g is not None and g.get("y"):
                try:
                    max_y = max(max_y, float(g.get("y")) + float(g.get("height") or NODE_H))
                except ValueError:
                    pass
        elif mx.get("edge") == "1":
            eid = attrs.get(edge_attr)
            if eid:
                drawn_edges[eid] = (el, obj, mx)
            else:
                bare_edges.append(el)

    changes = changes_first
    if composite:
        if "swimlane" in boundary_cell.get("style", "").split(";"):
            changes.append(Change("update", "boundary", boundary.get("id"), "simple box"))
            if not dry_run:
                boundary_cell.set("style", COMPOSITE_STYLE)
    wanted = {n.id: n for n in doc.nodes}
    if adopt:
        _adopt(root, doc, cfg, wanted, drawn_nodes, drawn_edges, bare_nodes, bare_edges,
               changes, dry_run)

    # Edges and overlays reference cells by cell id. That equals the identifier for a
    # generated or adopted shape, but not for a copy-pasted one, so resolve it.
    cell_of = {nid: _cell_id(obj, mx) for nid, (_el, obj, mx) in drawn_nodes.items()}
    for nid in wanted:
        cell_of.setdefault(nid, cfg.cell_id_for(nid))

    # ------------------------------------------------------------------- nodes
    for nid, n in wanted.items():
        label = composite_part_label(n) if composite else node_label(n, cfg)
        name = n.label or n.id
        if nid in drawn_nodes:
            el, obj, mx = drawn_nodes[nid]
            old_part_style = ("shape=component;whiteSpace=wrap;html=1;fillColor=#E0EFF2;"
                              "strokeColor=#0B909F;fontColor=#1F2A3D;fontSize=14;")
            if composite and (mx.get("style") == old_part_style or
                              mx.get("style") == PART_STYLE.replace("fontSize=12;spacing=6;", "fontSize=14;")):
                changes.append(Change("update", "node", nid, "simple box"))
                if not dry_run:
                    mx.set("style", PART_STYLE)
            # A label that already names the row is the author's formatting of it: see
            # _names_row. Leave it be, except the bare generated name of a catalogued box,
            # which gains its identifier line when label_ids is on.
            current = _label_of(obj, mx)
            bare = label != name and _norm(current) == _norm(name)
            if (composite and _norm(current) != _norm(label)) or (not composite and
                    (bare or not _names_row(current, nid, name))):
                changes.append(Change("update", "node", nid, f"label -> {label}"))
                if not dry_run:
                    _set_label(obj, mx, label)
            if composite:
                g = mx.find("mxGeometry")
                if g is None:
                    raise SystemExit(f"  ! {path}: part {nid} has no geometry")
                try:
                    height = float(g.get("height"))
                except (TypeError, ValueError):
                    raise SystemExit(f"  ! {path}: part {nid} has invalid geometry")
                if height < PART_H:
                    changes.append(Change("update", "node", nid, "space for description"))
                    try:
                        bottom = float(g.get("y") or 0) + PART_H
                    except ValueError:
                        raise SystemExit(f"  ! {path}: part {nid} has invalid geometry")
                    composite_max_y = max(composite_max_y, bottom)
                    if not dry_run:
                        g.set("height", str(PART_H))
                        if bottom > float(geometry.get("height")):
                            geometry.set("height", str(int(bottom + 40)))
            if obj is not None and n.group and obj.get(cfg.group_attr) != n.group:
                changes.append(Change("update", "node", nid, f"{cfg.group_attr} -> {n.group}"))
                if not dry_run:
                    obj.set(cfg.group_attr, n.group)
            changes += _sync_link(root, cfg, nid, drawn_nodes, page_dir, dry_run)
        else:
            changes.append(Change("add", "node", nid, "placed below the existing shapes"))
            if not dry_run:
                if composite:
                    composite_max_y += ROW_GAP
                    y = composite_max_y
                    composite_max_y += PART_H
                else:
                    max_y += NODE_H + ROW_GAP
                    y = max_y
                parent = boundary.get("id") if composite else base_id
                node = _new_node(n, cfg, cfg.attr_for(nid), parent, MARGIN, int(y))
                if composite:
                    node.find("mxCell").set("style", PART_STYLE)
                    node.find("mxCell/mxGeometry").set("height", str(PART_H))
                    _set_label(node, node.find("mxCell"), label)
                    geometry = boundary.find("mxCell/mxGeometry")
                    height = max(float(geometry.get("height")), y + PART_H + 40)
                    geometry.set("height", str(int(height)))
                    geometry.set("width", str(int(max(float(geometry.get("width")), MARGIN + NODE_W + 40))))
                for k, v in link_attrs(cfg, nid, page_dir).items():
                    node.set(k, v)
                root.append(node)

    if composite:
        changes += _sync_boundary_ports(root, doc, path, boundary, geometry, base_id,
                                        boundary_ports, boundary_labels, dry_run, prune)

    for nid, (el, obj, mx) in drawn_nodes.items():
        if nid in wanted:
            continue
        if prune:
            changes.append(Change("remove", "node", nid, "no row in the document"))
            if not dry_run:
                root.remove(el)
        else:
            changes.append(Change("orphan", "node", nid, "no row in the document; marked"))
            if not dry_run:
                _mark_orphan(mx)

    # ------------------------------------------------------------------- edges
    if composite:
        # An internal connection may end at a boundary port's square.
        for el in root:
            obj, mx = _obj_of(el)
            if mx is not None and _attrs_of(obj, mx).get("boundary_port"):
                cell_of.setdefault(_attrs_of(obj, mx)["boundary_port"], _cell_id(obj, mx))
    want_edges = {e.id: e for e in doc.edges if e.id}
    # On ordinary boxes a line through a port ends at that port's square.
    end_cell = {} if composite else _sync_box_ports(root, doc, cfg, cell_of, box_ports_drawn,
                                                    changes, dry_run, copies)

    def on_copy(cur, e, role):
        """Whether a line's current end is already the right box or port, drawn on a copy."""
        node, port = (e.source, e.source_port) if role == "source" else (e.target, e.target_port)
        if not port:
            return cur in copies.get(node, [])
        for cell in [cell_of.get(node, node), *copies.get(node, [])]:
            for _el, obj, mx in box_ports_drawn.get((cell, port), []):
                if _cell_id(obj, mx) == cur:
                    return True
        return False

    def end_of(e, role):
        node, port = (e.source, e.source_port) if role == "source" else (e.target, e.target_port)
        return (end_cell.get((node, port)) if port else None) or cell_of.get(node, node)

    for eid, e in want_edges.items():
        if eid in drawn_edges:
            el, obj, mx = drawn_edges[eid]
            generated = [_visual(s) for s in (*COMPOSITE_EDGE_STYLES.values(), *LEGACY_COMPOSITE_EDGE_STYLES)]
            want_style = composite_edge_style(e)
            if composite and _visual(mx.get("style")) in generated \
                    and _visual(mx.get("style")) != _visual(want_style):
                changes.append(Change("update", "edge", eid, f"style -> {e.kind or 'flow'}"))
                if not dry_run:
                    # Routing (exit and entry points) is the author's; only visual keys change.
                    mx.set("style", _apply_visual(mx.get("style"), want_style))
            if e.label and _seen(_label_of(obj, mx)) != _seen(e.label):
                changes.append(Change("update", "edge", eid, f"label -> {e.label}"))
                if not dry_run:
                    _set_label(obj, mx, e.label)
            # Endpoints belong to the document. A diagram that disagrees is the defect
            # `validate` reports, and sync is what resolves it.
            for role, want in (("source", end_of(e, "source")),
                               ("target", end_of(e, "target"))):
                if want and mx.get(role) != want and not on_copy(mx.get(role), e, role):
                    changes.append(Change("rewire", "edge", eid,
                                          f"{role} {mx.get(role)} -> {want}"))
                    if not dry_run:
                        mx.set(role, want)
            _sync_ports(root, obj, e, ports_drawn, changes, dry_run, cfg, composite)
        else:
            changes.append(Change("add", "edge", eid, f"{e.source} -> {e.target}"))
            if not dry_run:
                new = _new_edge(e, cfg, base_id, cell_of)
                new.find("mxCell").set("source", end_of(e, "source"))
                new.find("mxCell").set("target", end_of(e, "target"))
                if composite:
                    new.find("mxCell").set("style", composite_edge_style(e))
                root.append(new)
                _sync_ports(root, new, e, ports_drawn, changes, False, cfg, composite)

    for eid, (el, obj, mx) in drawn_edges.items():
        if eid in want_edges:
            continue
        if prune:
            changes.append(Change("remove", "edge", eid, "no row in the document"))
            if not dry_run:
                root.remove(el)
                for port in ports_drawn.get(obj.get("id") if obj is not None else "", {}).values():
                    root.remove(port)
        else:
            changes.append(Change("orphan", "edge", eid, "no row in the document; marked"))
            if not dry_run:
                _mark_orphan(mx)

    # -------------------------------------------------------- scenario overlays
    # Derived, so replaced rather than reconciled; but a step whose endpoints are unchanged
    # keeps the routing and badge position it had, so an author can arrange a walkthrough.
    # Only the scenarios' own layers are sync's: any other layer, even one whose id starts
    # `lyr-`, is the author's and keeps its place, name, visibility and children.
    previous_overlay = {}
    for el in list(root):
        obj, mx = _obj_of(el)
        if mx is None:
            continue
        if _attrs_of(obj, mx).get("scenario"):
            previous_overlay[el.get("id") or ""] = (obj, mx)
            if not dry_run:
                root.remove(el)
    changes += _retire_scenario_layers(root, doc, previous_overlay, dry_run)

    for sc in doc.scenarios:
        if _overlay_signature(sc, previous_overlay) != _wanted_signature(sc):
            changes.append(Change("rebuild", "scen", sc.key, f"{len(sc.steps)} step(s)"))
        name = f"{sc.key} {sc.name}".strip()
        lyr = _top_layer(root, f"lyr-{sc.key}")
        if lyr is not None and lyr.get("value") != name:
            changes.append(Change("update", "scen", sc.key, f"layer name -> {name}"))
        if dry_run:
            continue
        if composite:
            # A step may start or end at a boundary port, so its square is an endpoint too.
            for el in root:
                obj, mx = _obj_of(el)
                if obj is not None and obj.get("boundary_port") and mx is not None:
                    cell_of.setdefault(obj.get("boundary_port"), _cell_id(obj, mx))
        if lyr is None:
            lyr = ET.SubElement(root, "mxCell")
            lyr.set("id", f"lyr-{sc.key}")
            lyr.set("parent", "0")
            lyr.set("visible", "0")
        # An existing layer is kept where it is, shown or hidden as the author left it.
        lyr.set("value", name)
        _append_overlay(root, sc, cfg, drawn_nodes, wanted, f"lyr-{sc.key}", cell_of,
                        previous=previous_overlay, composite=composite)

    # ------------------------------------------------ participating patterns' regions
    # Derived from the Uses steps and the boxes' current positions, so replaced too.
    changes += _sync_regions(root, doc, cfg, layers, cell_of, dry_run)

    # ------------------------------------------------------ controls and guardrails
    # Reconciled, not replaced: the document decides which badges exist, the author
    # decides where they sit.
    # A badge may sit on a composite structure's boundary port.
    if composite:
        for el in root:
            obj, mx = _obj_of(el)
            if obj is not None and obj.get("boundary_port") and mx is not None:
                cell_of.setdefault(obj.get("boundary_port"), _cell_id(obj, mx))
    changes += _sync_controls(root, doc, cfg, cell_of, page_dir, dry_run)
    changes += _sync_controls(root, doc, cfg, cell_of, page_dir, dry_run, cfg.risks)
    changes += _sync_controls(root, doc, cfg, cell_of, page_dir, dry_run, cfg.delivery)

    # -------------------------------------------------------------------- key
    # Derived from what is drawn, so rebuilt, and kept as one row under everything else.
    if composite:
        box = tuple(float(geometry.get(k) or 0) for k in ("x", "y", "width", "height"))
        changes += _sync_key(root, doc, cfg, base_id, dry_run, composite_box=box)
    else:
        changes += _sync_key(root, doc, cfg, base_id, dry_run)

    if not dry_run:
        mxfile.set("compressed", "false")
        palette_mod.tree_apply(tree.getroot(), cfg.palette)
        tree.write(path, encoding="utf-8", xml_declaration=False)
        # ElementTree writes one long line; a trailing newline keeps git happy.
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n")
    return changes


# ------------------------------------------------------------------- element makers

def _sync_key(root, doc, cfg, base_id, dry_run, composite_box=None) -> list:
    """Rebuild the model's key as one row under everything on the structure and regions
    layers, or, for a composite structure, under its boundary and bottom port labels. A
    diagram with a hand-made key (cells whose id starts `legend-`) keeps its own, and
    `[style] key = "none"` removes the model's."""
    from .validate import catalogue_levels
    off = str(cfg.style.get("key", "row")).lower() == "none"
    hand = any((el.get("id") or "").startswith("legend-") and not el.get(KEY_ATTR) for el in root)
    old = [el for el in root if el.get(KEY_ATTR)]
    if off or hand:
        if old and not dry_run:
            for el in old:
                root.remove(el)
        return [Change("remove", "key", "key", "hand-made key kept" if hand else "key is off")] if old else []
    if composite_box is not None:
        bx, by, _bw, bh = composite_box
        left, bottom = round(bx), composite_key_top(by + bh)
        cells = composite_key_cells(doc, cfg, left, bottom)
        spans = [()]
    else:
        spans = []
    has_regions = False
    for el in (root if composite_box is None else ()):
        if el.get(KEY_ATTR):
            continue
        obj, mx = _obj_of(el)
        if mx is None or mx.get("vertex") != "1" or mx.get("parent") not in (base_id, REGIONS_LAYER_ID):
            continue
        g = mx.find("mxGeometry")
        if g is None or g.get("relative") == "1":
            continue
        try:
            x, y, h = float(g.get("x") or 0), float(g.get("y") or 0), float(g.get("height") or 0)
        except ValueError:
            continue
        spans.append((x, y + h))
        has_regions = has_regions or mx.get("parent") == REGIONS_LAYER_ID
    if not spans:
        return []
    if composite_box is None:
        left = round(min(s[0] for s in spans))
        bottom = round(max(s[1] for s in spans) + KEY_GAP)
        cells = key_cells(doc, cfg, left, bottom, levels=catalogue_levels(cfg), regions=has_regions)
    def sig(c):
        return (c["id"], c["value"], c["style"], str(c["x"]), str(c["y"]), str(c["w"]), str(c["h"]))
    have = []
    for el in old:
        obj, mx = _obj_of(el)
        g = mx.find("mxGeometry") if mx is not None else None
        if g is None:
            continue
        have.append((el.get("id"), _label_of(obj, mx), mx.get("style"), g.get("x"), g.get("y"),
                     g.get("width"), g.get("height")))
    if have == [sig(c) for c in cells]:
        return []
    if not dry_run:
        for el in old:
            root.remove(el)
        for c in cells:
            obj = ET.SubElement(root, "object")
            obj.set("id", c["id"]); obj.set("label", c["value"]); obj.set(KEY_ATTR, "1")
            mx = ET.SubElement(obj, "mxCell")
            mx.set("style", c["style"]); mx.set("vertex", "1"); mx.set("parent", base_id)
            g = ET.SubElement(mx, "mxGeometry")
            for k in ("x", "y"):
                g.set(k, str(c[k]))
            g.set("width", str(c["w"])); g.set("height", str(c["h"])); g.set("as", "geometry")
    return [Change("rebuild", "key", "key", f"{(len(cells) - 2) // 2} entries, one row at y={bottom}")]


def _mark_orphan(mx):
    s = mx.get("style", "")
    if ORPHAN_STYLE not in s:
        mx.set("style", s + (";" if s and not s.endswith(";") else "") + ORPHAN_STYLE)


def _new_node(n, cfg, id_attr, parent, x, y):
    obj = ET.Element("object")
    obj.set("id", cfg.cell_id_for(n.id))
    obj.set("label", node_label(n, cfg))
    obj.set(id_attr, n.id)
    if n.group:
        obj.set(cfg.group_attr, n.group)
    mx = ET.SubElement(obj, "mxCell")
    mx.set("style", box_style(n, cfg)[0])
    mx.set("vertex", "1")
    mx.set("parent", parent)
    g = ET.SubElement(mx, "mxGeometry")
    g.set("x", str(x)); g.set("y", str(y))
    g.set("width", str(NODE_W)); g.set("height", str(NODE_H))
    g.set("as", "geometry")
    return obj


def _sync_ports(root, obj, e, ports_drawn, changes, dry_run, cfg, composite=True):
    """Keep a connector's port attributes, and in a composite structure its port squares,
    in step with the document.

    The ports are attributes on the connector, read back by `drawio.read`. On ordinary
    boxes they are drawn as squares on the boxes (`_sync_box_ports`), so any square or
    label an earlier release hung on the line itself is removed. In a composite structure
    a square sits at each end of the line, as before.
    """
    if obj is None:
        return
    cid = obj.get("id")
    have = ports_drawn.get(cid, {})
    for end, port in (("source", e.source_port), ("target", e.target_port)):
        attr = f"{end}_port"
        if (obj.get(attr) or "") != port:
            changes.append(Change("update", "edge", e.id, f"{attr} -> {port or '(none)'}"))
            if not dry_run:
                if port:
                    obj.set(attr, port)
                elif attr in obj.attrib:
                    del obj.attrib[attr]
        label = have.get(end)
        if not composite:
            if label is not None:
                changes.append(Change("update", "port", f"{e.id} {end}", "moved from the line to its box"))
                if not dry_run:
                    root.remove(label)
            continue
        number = boundary_port_number(port) if port else ""
        if label is not None and not port:
            if not dry_run:
                root.remove(label)
        elif label is not None:
            mx = label.find("mxCell")
            legacy = mx is not None and is_legacy_port_style(mx.get("style"))
            if label.get("label") != number or legacy:
                changes.append(Change("update", "port", f"{e.id} {port}", "square" if legacy else "number"))
            if not dry_run:
                label.set("label", number)
                if legacy:
                    mx.set("style", port_end_style(end, cfg.style))
                    _port_square_geometry(mx, end, number)
        elif port and not dry_run:
            lab = ET.Element("object")
            lab.set("id", f"{cid}-port-{end}")
            lab.set("label", number)
            lab.set(PORT_OF, cid)
            lab.set("port_end", end)
            mx = ET.SubElement(lab, "mxCell")
            mx.set("style", port_end_style(end, cfg.style))
            mx.set("vertex", "1")
            mx.set("connectable", "0")
            mx.set("parent", cid)
            _port_square_geometry(mx, end, number)
            root.append(lab)


def _cell_geom(root, cell_id):
    """(x, y, w, h) of the vertex with this cell id, wherever it sits in the root."""
    for el in root:
        obj, mx = _obj_of(el)
        if mx is None or _cell_id(obj, mx) != cell_id:
            continue
        g = mx.find("mxGeometry")
        if g is None:
            return None
        try:
            return (float(g.get("x") or 0), float(g.get("y") or 0),
                    float(g.get("width") or NODE_W), float(g.get("height") or NODE_H))
        except ValueError:
            return None
    return None


def _sync_box_ports(root, doc, cfg, cell_of, drawn, changes, dry_run, copies=None):
    """Keep one port square per (box, port) the document's connections name, as a child of
    the box, and return {(box id, port): its cell id} for the lines to attach to.

    A new square goes on the side of its box facing what the port joins, spread along that
    side with the box's other new squares; an existing one keeps the place its author gave
    it, and only its number, fill and direction follow the document. A square no
    connection names any more is removed."""
    wanted = box_ports_wanted(doc, cfg)
    geom = {}
    for box in {b for b, _ in wanted} | {p for w in wanted.values() for p in w["peers"]}:
        g = _cell_geom(root, cell_of.get(box, cfg.cell_id_for(box)))
        if g:
            geom[box] = g
    centre = {b: (g[0] + g[2] / 2, g[1] + g[3] / 2) for b, g in geom.items()}

    out, new_by_box = {}, {}
    for (box, port), w in wanted.items():
        box_cell = cell_of.get(box, cfg.cell_id_for(box))
        end = "source" if w["direction"] == "provided" else "target"
        # Every square drawn for this port: on the box, more than once if its author drew it
        # again for readability, and on any copy of the box. The first is where a new line
        # attaches; a line already on any of them stays there.
        squares = [*drawn.get((box_cell, port), []),
                   *(sq for c in (copies or {}).get(box, []) for sq in drawn.get((c, port), []))]
        if squares:
            out[(box, port)] = _cell_id(squares[0][1], squares[0][2])
            number = boundary_port_number(port)
            for _el, obj, mx in squares:
                node = obj if obj is not None else mx
                if node.get("label", node.get("value")) != number or node.get("direction") != w["direction"]:
                    changes.append(Change("update", "port", f"{box} {port}", w["direction"]))
                    if not dry_run:
                        node.set("label" if obj is not None else "value", number)
                        node.set("direction", w["direction"])
                        mx.set("style", port_end_style(end, cfg.style))
                if not dry_run:
                    _fit_box_port(mx, number)
            continue
        new_by_box.setdefault(box, {})[port] = w

    for box, ports in new_by_box.items():
        if box not in geom:
            continue
        towards = {p: [centre[q] for q in w["peers"] if q in centre] or [centre[box]] for p, w in ports.items()}
        x, y, bw, bh = geom[box]
        places = box_port_sides((x, y, bw, bh), towards)
        box_cell = cell_of.get(box, cfg.cell_id_for(box))
        for port, (px, py) in places.items():
            cid = box_port_cell_id(box_cell, port)
            out[(box, port)] = cid
            changes.append(Change("add", "port", f"{box} {port}", "on the box, facing what it joins"))
            if dry_run:
                continue
            w = ports[port]
            obj = ET.Element("object")
            obj.set("id", cid)
            obj.set("label", boundary_port_number(port))
            obj.set(BOX_PORT, port)
            obj.set("direction", w["direction"])
            mx = ET.SubElement(obj, "mxCell")
            mx.set("style", port_end_style("source" if w["direction"] == "provided" else "target", cfg.style))
            mx.set("vertex", "1")
            mx.set("parent", box_cell)
            g = ET.SubElement(mx, "mxGeometry")
            g.set("x", str(px)); g.set("y", str(py))
            pw, ph = port_size(boundary_port_number(port))
            g.set("width", str(pw)); g.set("height", str(ph))
            g.set("as", "geometry")
            root.append(obj)

    keep = {(cell_of.get(b, cfg.cell_id_for(b)), p) for b, p in wanted}
    keep |= {(c, p) for b, p in wanted for c in (copies or {}).get(b, [])}
    for key, squares in drawn.items():
        if key in keep:
            continue
        for el, obj, mx in squares:
            changes.append(Change("remove", "port", f"{key[0]} {key[1]}", "no connection names it"))
            if not dry_run:
                root.remove(el)
    return out


def _reattach(root, cfg, layer_ids, base_id, dry_run):
    """Put back children an editor dropped onto the layer. draw.io keeps a child inside its
    parent only when the parent is a container, so moving a port square or a part takes it
    out: a box's port square goes back to the box (or copy) whose edge it straddles, and a
    part of a composite structure goes back into the boundary. Each keeps the place it was
    moved to. A boundary port on the layer is the legacy form, which the boundary-port sync
    already reads and keeps on its side."""
    changes = []

    def geom(mx):
        g = mx.find("mxGeometry")
        if g is None:
            return None
        try:
            return [float(g.get(k) or 0) for k in ("x", "y", "width", "height")]
        except ValueError:
            return None

    # A group an author made to move a box with its ports, or parts together, is dissolved:
    # its members go to the group's parent where they are, and are re-attached below.
    by_id = {}
    for el in root:
        obj, mx = _obj_of(el)
        if mx is not None:
            by_id[_cell_id(obj, mx)] = (el, obj, mx)
    for gid, (gel, gobj, gmx) in list(by_id.items()):
        if "group" not in (gmx.get("style") or "").split(";"):
            continue
        members = [(cid, mx) for cid, (_e, obj, mx) in by_id.items() if mx.get("parent") == gid]
        modelled = [cid for cid, mx in members
                    if _first(_attrs_of(by_id[cid][1], mx), cfg.node_attrs)
                    or _attrs_of(by_id[cid][1], mx).get(BOX_PORT)]
        if not modelled:
            continue
        gx, gy = (geom(gmx) or [0, 0])[:2]
        changes.append(Change("ungroup", "group", gid, f"{len(members)} member(s) kept in place"))
        if dry_run:
            continue
        for _cid, mx in members:
            g = mx.find("mxGeometry")
            if g is not None and g.get("relative") != "1":
                x, y = float(g.get("x") or 0) + gx, float(g.get("y") or 0) + gy
                g.set("x", str(int(x)) if x == int(x) else str(round(x, 2)))
                g.set("y", str(int(y)) if y == int(y) else str(round(y, 2)))
            mx.set("parent", gmx.get("parent"))
        root.remove(gel)

    def reparent(mx, parent, px, py):
        g = mx.find("mxGeometry")
        x, y = float(g.get("x") or 0) - px, float(g.get("y") or 0) - py
        g.set("x", str(int(x)) if x == int(x) else str(round(x, 2)))
        g.set("y", str(int(y)) if y == int(y) else str(round(y, 2)))
        mx.set("parent", parent)

    cells = []
    for el in root:
        obj, mx = _obj_of(el)
        if mx is not None and mx.get("vertex") == "1":
            cells.append((_cell_id(obj, mx), _attrs_of(obj, mx), mx))
    boxes = [(cid, geom(mx)) for cid, attrs, mx in cells
             if mx.get("parent") == base_id and _first(attrs, cfg.node_attrs) and not attrs.get(BOX_PORT)]
    boxes = [(cid, g) for cid, g in boxes if g]
    boundary = next(((cid, geom(mx)) for cid, attrs, mx in cells
                     if attrs.get("composite_boundary") == "1" and mx.get("parent") == base_id), None)
    for cid, attrs, mx in cells:
        if mx.get("parent") not in layer_ids:
            continue
        g = geom(mx)
        if not g:
            continue
        cx, cy = g[0] + g[2] / 2, g[1] + g[3] / 2
        if attrs.get(BOX_PORT):
            best = None
            for bid, (bx, by, bw, bh) in boxes:
                d = math.hypot(max(bx - cx, 0, cx - bx - bw), max(by - cy, 0, cy - by - bh))
                if d <= 12 and (best is None or d < best[0]):
                    best = (d, bid, bx, by)
            if best:
                changes.append(Change("move", "port", cid, f"back onto {best[1]}"))
                if not dry_run:
                    reparent(mx, best[1], best[2], best[3])
        elif boundary and boundary[1] and cid != boundary[0] and not attrs.get("boundary_port") \
                and _first(attrs, cfg.node_attrs):
            bx, by, bw, bh = boundary[1]
            if bx - 20 <= cx <= bx + bw + 20 and by - 20 <= cy <= by + bh + 20:
                changes.append(Change("move", "part", cid, "back into the composite boundary"))
                if not dry_run:
                    reparent(mx, boundary[0], bx, by)
    return changes


def _label_on_side(g, side):
    """Whether a boundary port's label, positioned relative to its square, sits on the
    square's side of the boundary: left of a left port, right of a right one, above a top
    one and below a bottom one."""
    try:
        x, y = float(g.get("x") or 0), float(g.get("y") or 0)
        w, h = float(g.get("width") or 0), float(g.get("height") or 0)
    except ValueError:
        return False
    if w <= 0 or h <= 0:
        return False
    if side == "left":
        return x + w <= 0
    if side == "right":
        return x >= BOUNDARY_PORT_W
    if side == "top":
        return y + h <= 0
    if side == "bottom":
        return y >= BOUNDARY_PORT_H
    return False


def _fit_box_port(mx, label):
    """Shrink or grow a box port to the smallest square that holds its number, keeping its
    centre where it was."""
    g = mx.find("mxGeometry")
    if g is None:
        return
    pw, ph = port_size(label)
    w, h = float(g.get("width", pw)), float(g.get("height", ph))
    if (w, h) == (pw, ph):
        return
    cx, cy = float(g.get("x", 0)) + w / 2, float(g.get("y", 0)) + h / 2
    for k, v in (("x", cx - pw / 2), ("y", cy - ph / 2), ("width", pw), ("height", ph)):
        g.set(k, str(int(v)) if v == int(v) else str(v))


def _port_square_geometry(mx, end, label=""):
    """A port square's geometry: at the line's end, centred on it, so it straddles the edge
    of the box the line attaches to."""
    g = mx.find("mxGeometry")
    if g is None:
        g = ET.SubElement(mx, "mxGeometry")
    for child in list(g):
        g.remove(child)
    g.attrib.clear()
    g.set("x", PORT_X[end])
    pw, ph = port_size(label)
    g.set("width", str(pw))
    g.set("height", str(ph))
    g.set("relative", "1")
    g.set("as", "geometry")
    pt = ET.SubElement(g, "mxPoint")
    pt.set("x", str(-pw // 2))
    pt.set("y", str(-ph // 2))
    pt.set("as", "offset")


def _new_edge(e, cfg, parent, cell_of=None):
    cell_of = cell_of or {}
    obj = ET.Element("object")
    obj.set("id", e.id or f"{e.source}-{e.target}")
    obj.set("label", e.label or "")
    if e.id:
        obj.set(cfg.edge_id_attr, e.id)
    mx = ET.SubElement(obj, "mxCell")
    mx.set("style", edge_style(e, cfg.style))
    mx.set("edge", "1")
    mx.set("parent", parent)
    mx.set("source", cell_of.get(e.source, e.source))
    mx.set("target", cell_of.get(e.target, e.target))
    g = ET.SubElement(mx, "mxGeometry")
    g.set("relative", "1"); g.set("as", "geometry")
    return obj


def _geom_of(entry):
    _el, _obj, mx = entry
    g = mx.find("mxGeometry")
    if g is None:
        return None
    try:
        return float(g.get("x") or 0), float(g.get("y") or 0)
    except ValueError:
        return None


def absolute_boxes(root) -> dict:
    """{cell id: (x, y, w, h)} for every vertex, made absolute by adding the position of
    each group or container it sits in, as draw.io stores a nested cell relative to them."""
    cells = {}
    for el in root:
        obj, mx = _obj_of(el)
        if mx is None or mx.get("vertex") != "1":
            continue
        g = mx.find("mxGeometry")
        if g is None:
            continue
        try:
            geo = tuple(float(g.get(k) or 0) for k in ("x", "y", "width", "height"))
        except ValueError:
            continue
        cells[_cell_id(obj, mx)] = (mx.get("parent"), geo)
    out = {}

    def resolve(cid, seen=()):
        if cid in out:
            return out[cid]
        parent, (x, y, w, h) = cells[cid]
        if parent in cells and parent not in seen:
            px, py, _w, _h = resolve(parent, seen + (cid,))
            x, y = x + px, y + py
        out[cid] = (x, y, w, h)
        return out[cid]

    for cid in cells:
        resolve(cid)
    return out


def _sync_regions(root, doc, cfg, layers, cell_of, dry_run) -> list:
    """Replace the participating patterns' regions with ones computed from the boxes'
    current positions, and drop the layer when nothing is composed and nothing else is on
    it. The layer itself is kept where it is, shown or hidden as the author left it."""
    changes = []
    had = {}
    for el in list(root):
        obj, mx = _obj_of(el)
        if obj is not None and obj.get("participant"):
            had[obj.get("participant")] = el
    boxes = absolute_boxes(root)
    by_node = {nid: boxes[c] for nid, c in cell_of.items() if c in boxes}
    areas = regions(doc, by_node, participant_names(doc, cfg), cfg)
    for p in sorted(set(had) - {a["participant"] for a in areas}):
        changes.append(Change("remove", "region", p, "no step runs it"))
    for a in areas:
        changes.append(Change("rebuild", "region", a["participant"],
                              f"{a['w']}x{a['h']} at {a['x']},{a['y']}"))
    found = [el for el in root if el.tag == "mxCell" and (el.get("id") == REGIONS_LAYER_ID
             or (el.get("parent") == "0" and el.get("value") == REGIONS_LAYER))]
    # The first is kept while there are regions; any other goes, unless an author has put
    # something of their own on it.
    lyr = next((el for el in found if el.get("id") == REGIONS_LAYER_ID), found[0]) \
        if found and areas else None
    gone = []
    for el in found:
        if el is lyr:
            continue
        others = _layer_children(root, el.get("id"), skip=lambda a: bool(a.get("participant")))
        if others:
            changes.append(Change("skip", "layer", REGIONS_LAYER,
                                  f"holds {others} other cell(s), so it stays"))
        else:
            gone.append(el)
            if not areas:
                changes.append(Change("remove", "layer", REGIONS_LAYER, "nothing is composed"))
    if dry_run:
        return changes
    for el in had.values():
        root.remove(el)
    for el in gone:
        root.remove(el)
    if not areas:
        return changes
    if lyr is None:
        # A new layer sits just above the structure, below the scenario overlays.
        base = next((el for el in root if el.tag == "mxCell" and el.get("parent") == "0"
                     and el.get("id") != "0"), None)
        lyr = ET.Element("mxCell")
        lyr.set("id", REGIONS_LAYER_ID)
        lyr.set("value", REGIONS_LAYER)
        lyr.set("parent", "0")
        idx = list(root).index(base) + 1 if base is not None else len(root)
        root.insert(idx, lyr)
    elif lyr.get("id") != REGIONS_LAYER_ID:
        _rename_cell(root, lyr.get("id"), REGIONS_LAYER_ID)
    style = cfg.style.get("region", REGION_STYLE)
    for a in areas:
        obj = ET.SubElement(root, "object")
        obj.set("id", region_cell_id(a["participant"]))
        obj.set("label", a["label"])
        obj.set("participant", a["participant"])
        mx = ET.SubElement(obj, "mxCell")
        mx.set("style", style); mx.set("vertex", "1"); mx.set("parent", REGIONS_LAYER_ID)
        g = ET.SubElement(mx, "mxGeometry")
        for k, v in (("x", a["x"]), ("y", a["y"]), ("width", a["w"]), ("height", a["h"])):
            g.set(k, str(v))
        g.set("as", "geometry")
    return changes


def _parents(root) -> dict:
    """{cell id: parent id} for every cell, whichever wrapper it uses."""
    out = {}
    for el in root:
        obj, mx = _obj_of(el)
        if mx is not None:
            out[_cell_id(obj, mx)] = mx.get("parent")
    return out


def _on_layer(parents, mx, layer_id) -> bool:
    """Whether a cell sits on a layer, directly or inside groups and containers on it."""
    cur, seen = mx.get("parent"), set()
    while cur and cur not in seen:
        if cur == layer_id:
            return True
        seen.add(cur)
        cur = parents.get(cur)
    return False


def _overlay_attrs(cfg) -> tuple:
    """The id attributes of every overlay's badges: controls, risks and delivery."""
    from . import controls as controls_mod
    return tuple(a for o in controls_mod.specs(cfg) for a in (o.local_attr, o.id_attr))


def _sync_controls(root, doc, cfg, cell_of, page_dir, dry_run, spec=None) -> list:
    """Add a badge for each new (control, target) pair the document asks for, remove each
    the document no longer asks for, and keep every surviving badge where it is.

    A surviving badge still has its label, tooltip, link, style and identifier attribute
    brought into line, so promoting a local control to a catalogued one, or renaming it,
    restyles the badges without moving them. The layer goes when nothing is left on it.
    """
    from . import controls as controls_mod
    from .drawio import badge_xml, badge_tooltip, badge_extra
    spec = spec or cfg.controls
    items = doc.overlay(spec.kind)
    tag = {"risk": "risk", "delivery": "dlv"}.get(spec.kind, "ctl")
    changes = []
    ctl_attrs = (spec.local_attr, spec.id_attr)
    # Every overlay's badges, so none counts another's as structure.
    all_badge_attrs = _overlay_attrs(cfg)
    have = {}
    for el in list(root):
        obj, mx = _obj_of(el)
        if obj is None or mx is None or mx.get("vertex") != "1":
            continue
        cid = _first(obj.attrib, ctl_attrs)
        if cid:
            have.setdefault((cid, obj.get(spec.applies_attr, "")), []).append((el, obj, mx))
    want = [(c.id, a) for c in items for a in (c.applies or [""])]
    names = {c.id: c.name for c in items}
    statuses = {c.id: c.attrs.get("status", "") for c in items}
    extras = {c.id: badge_extra(spec, c) for c in items}
    layer = next((el for el in root if el.tag == "mxCell" and el.get("parent") == "0"
                  and (controls_mod.is_layer_id(el.get("id"), spec) or el.get("value") == spec.layer)),
                 None)
    lid = layer.get("id") if layer is not None else spec.layer_id

    for key in sorted(set(have) - set(want)):
        for el, _obj, _mx in have[key]:
            changes.append(Change("remove", tag, f"{key[0]} on {key[1] or 'system'}",
                                  "the document no longer applies it there"))
            if not dry_run:
                root.remove(el)
    for key in sorted(set(have) & set(want)):
        dupes = have[key][1:]
        for el, _obj, _mx in dupes:
            changes.append(Change("remove", tag, f"{key[0]} on {key[1] or 'system'}",
                                  "a second badge for the same pair"))
            if not dry_run:
                root.remove(el)
        _el, obj, mx = have[key][0]
        cid = key[0]
        extra = extras.get(cid) or {}
        note = " · ".join(v for v in (statuses.get(cid, ""), extra.get("capability", ""),
                                      extra.get("period", "")) if v)
        fixes = {"label": spec.display(cid), "tooltip": badge_tooltip(cid, names.get(cid, ''), note)}
        if spec.kind == "delivery":
            fixes.update({k: extra.get(k, "") for k in ("period", "capability")})
        lk = {} if spec.is_local(cid) else link_attrs(cfg, cid, page_dir)
        wrong_attr = obj.get(spec.attr_for(cid)) != cid
        drift = [k for k, v in fixes.items() if (obj.get(k) or "") != v]
        drift += [k for k in ("link", "linkTarget") if obj.get(k) != lk.get(k)]
        style = controls_mod.style_for(cfg, cid, spec, statuses.get(cid, ""))
        if wrong_attr or drift or mx.get("style") != style:
            changes.append(Change("update", tag, f"{cid} on {key[1] or 'system'}",
                                  "identifier, label, link or style brought into line; kept in place"))
            if not dry_run:
                for a in ctl_attrs:
                    obj.attrib.pop(a, None)
                obj.set(spec.attr_for(cid), cid)
                for k, v in fixes.items():
                    if v or k in ("label", "tooltip"):
                        obj.set(k, v)
                    else:
                        obj.attrib.pop(k, None)
                for k in ("link", "linkTarget"):
                    obj.attrib.pop(k, None)
                for k, v in lk.items():
                    obj.set(k, v)
                mx.set("style", style)

    new = [k for k in want if k not in have]
    if new:
        boxes = absolute_boxes(root)
        by_node = {nid: boxes[c] for nid, c in cell_of.items() if c in boxes}
        ends = {e.id: (e.source, e.target) for e in doc.edges if e.id}
        # The tray clears everything on the structure: bands and annotations as well as
        # the identified boxes, but not overlays.
        base_id = next((el.get("id") for el in root if el.tag == "mxCell"
                        and el.get("parent") == "0" and el.get("id") != "0"), "1")
        structure = []
        parents = _parents(root)
        for el in root:
            o, m_ = _obj_of(el)
            if m_ is None or m_.get("vertex") != "1":
                continue
            a = _attrs_of(o, m_)
            if a.get("scenario") or a.get("participant") or _first(a, all_badge_attrs):
                continue
            if _on_layer(parents, m_, base_id) and _cell_id(o, m_) in boxes:
                structure.append(boxes[_cell_id(o, m_)])
        extent = ((min(b[0] for b in structure), max(b[1] + b[3] for b in structure))
                  if structure else None)
        taken = {}
        tray_from = None
        for (cid, target), entries in have.items():
            if (cid, target) not in want:
                continue
            if target:
                taken[target] = taken.get(target, 0) + len(entries)
            else:
                for _el, _obj, mx in entries:
                    g = mx.find("mxGeometry")
                    if g is not None:
                        right = float(g.get("x") or 0) + float(g.get("width") or 0)
                        tray_from = max(tray_from or right, right) + controls_mod.BADGE_GAP
        sides = {}
        for el in root:
            o, m_ = _obj_of(el)
            if o is not None and o.get("boundary_port"):
                sides[o.get("boundary_port")] = port_side(o.get("direction", ""), o.get("side", ""))
        placed = controls_mod.placements(new, by_node, ends, taken, tray_from, extent,
                                         lane=controls_mod.lane(spec), sides=sides, label_of=spec.display)
        got = {(p["control"], p["target"]) for p in placed}
        for cid, target in new:
            if (cid, target) not in got:
                changes.append(Change("skip", tag, f"{cid} on {target}",
                                      "its target is not drawn, so the badge has nowhere to go"))
        for p in placed:
            changes.append(Change("add", tag, f"{p['control']} on {p['target'] or 'system'}",
                                  f"at {p['x']},{p['y']}"))
        if not dry_run and placed:
            if layer is None:
                layer = ET.Element("mxCell")
                layer.set("id", lid)
                layer.set("value", spec.layer)
                layer.set("parent", "0")
                layer.set("visible", "0")
                layers = [el for el in root if el.tag == "mxCell" and el.get("parent") == "0"
                          and el.get("id") != "0" and not str(el.get("id")).startswith("lyr-")]
                idx = list(root).index(layers[-1]) + 1 if layers else len(root)
                root.insert(idx, layer)
            used = {el.get("id") for el in root.iter() if el.get("id")}
            for p in placed:
                el = ET.fromstring(badge_xml(cfg, p, names.get(p["control"], ""), page_dir, spec,
                                             statuses.get(p["control"], ""),
                                             extras.get(p["control"])))
                cid, k = el.get("id"), 2
                while el.get("id") in used:
                    el.set("id", f"{cid}-{k}")
                    k += 1
                used.add(el.get("id"))
                el.find("mxCell").set("parent", lid)
                root.append(el)

    if not dry_run and layer is not None and not want:
        if not any(_obj_of(el)[1] is not None and _obj_of(el)[1].get("parent") == lid
                   for el in root):
            root.remove(layer)
            changes.append(Change("remove", "layer", spec.layer, f"no {spec.kind}s are applied"))
    return changes


def _top_layer(root, lid):
    """The layer (a top-level mxCell) with id `lid`, or None."""
    return next((el for el in root if el.tag == "mxCell" and el.get("parent") == "0"
                 and el.get("id") == lid), None)


def _layer_children(root, lid, skip=lambda attrs: False) -> int:
    """How many cells sit directly on layer `lid`, not counting those `skip` accepts."""
    n = 0
    for el in root:
        obj, mx = _obj_of(el)
        if mx is not None and mx.get("parent") == lid and not skip(_attrs_of(obj, mx)):
            n += 1
    return n


def _retire_scenario_layers(root, doc, previous, dry_run) -> list:
    """Remove the layer of each scenario the document no longer has.

    A layer is a scenario's when its id is `lyr-<key>` and either the overlay cells on the
    diagram carry that key or the layer is named as sync names one, `<key> <name>`. Every
    other layer is left alone, whatever its id. A retired layer that still holds cells
    that are not overlay cells is kept, so nothing an author drew loses its parent."""
    keep = {sc.key for sc in doc.scenarios}
    keys = {_attrs_of(obj, mx).get("scenario") for obj, mx in previous.values()}
    changes = []
    for el in list(root):
        lid = str(el.get("id") or "")
        if el.tag != "mxCell" or el.get("parent") != "0" or not lid.startswith("lyr-"):
            continue
        key = lid[len("lyr-"):]
        name = el.get("value") or ""
        if key in keep or not (key in keys or name == key or name.startswith(key + " ")):
            continue
        others = _layer_children(root, lid, skip=lambda a: bool(a.get("scenario")))
        if others:
            changes.append(Change("skip", "scen", key, f"no longer in the document; its layer "
                                                       f"holds {others} other cell(s), so it stays"))
            continue
        changes.append(Change("remove", "scen", key, "no longer in the document; layer removed"))
        if not dry_run:
            root.remove(el)
    return changes


def _wanted_signature(sc):
    sig = set()
    for st in sc.steps:
        sig.add((f"{sc.key}-badge-{st.step}", st.actor or ""))
        if st.actor and st.target:
            sig.add((f"{sc.key}-flow-{st.step}", f"{st.actor}>{st.target}>{st.uses or ''}"))
    return sig


def _overlay_signature(sc, previous):
    sig = set()
    for ident, (obj, mx) in previous.items():
        if obj.get("scenario") != sc.key:
            continue
        if mx.get("edge") == "1":
            sig.add((ident, f"{obj.get('from', '')}>{obj.get('to', '')}>{obj.get('uses', '')}"))
        else:
            sig.add((ident, obj.get("at", "")))
    return sig


_ROUTE_KEYS = ("exitX", "exitY", "exitDx", "exitDy", "entryX", "entryY", "entryDx", "entryDy")


def _style_map(style):
    return dict(p.split("=", 1) for p in (style or "").split(";") if "=" in p)


def _structure_routes(root, absolute):
    """{(source cell, target cell): (style keys, absolute waypoints)} for every drawn line
    that is not a scenario overlay, so an overlay arrow can follow the line it walks."""
    routes = {}
    for el in root:
        obj, mx = _obj_of(el)
        if mx is None or mx.get("edge") != "1" or _attrs_of(obj, mx).get("scenario"):
            continue
        src, tgt = mx.get("source"), mx.get("target")
        if not src or not tgt:
            continue
        ox, oy = absolute.get(mx.get("parent"), (0, 0, 0, 0))[:2]
        pts = []
        g = mx.find("mxGeometry")
        arr = g.find("Array") if g is not None else None
        for p in (arr.findall("mxPoint") if arr is not None else []):
            try:
                pts.append((float(p.get("x") or 0) + ox, float(p.get("y") or 0) + oy))
            except ValueError:
                pts = []
                break
        keys = {k: v for k, v in _style_map(mx.get("style")).items() if k in _ROUTE_KEYS}
        routes.setdefault((src, tgt), (keys, pts))
    return routes


def _reverse_route(keys, pts):
    swapped = {}
    for k, v in keys.items():
        swapped[k.replace("exit", "\0").replace("entry", "exit").replace("\0", "entry")] = v
    return swapped, list(reversed(pts))


def _facing(box_a, box_b):
    """Exit side of box_a and entry side of box_b, on the axis the two are furthest apart."""
    ax, ay = box_a[0] + box_a[2] / 2, box_a[1] + box_a[3] / 2
    bx, by = box_b[0] + box_b[2] / 2, box_b[1] + box_b[3] / 2
    if abs(bx - ax) >= abs(by - ay):
        e = (1, 0.5) if bx > ax else (0, 0.5)
        n = (0, 0.5) if bx > ax else (1, 0.5)
    else:
        e = (0.5, 1) if by > ay else (0.5, 0)
        n = (0.5, 0) if by > ay else (0.5, 1)
    return {"exitX": str(e[0]), "exitY": str(e[1]), "exitDx": "0", "exitDy": "0",
            "entryX": str(n[0]), "entryY": str(n[1]), "entryDx": "0", "entryDy": "0"}


def _badge_centre(box, keys, pts, k):
    """Where a step's badge goes: on its arrow just after the source, on the left-hand side
    of travel, the k-th badge from the same exit one further along."""
    fx, fy = float(keys.get("exitX", 0.5)), float(keys.get("exitY", 0.5))
    x, y = box[0] + fx * box[2], box[1] + fy * box[3]
    if pts:
        dx, dy = pts[0][0] - x, pts[0][1] - y
        d = (1 if dx > 0 else -1, 0) if abs(dx) >= abs(dy) else (0, 1 if dy > 0 else -1)
    elif fx in (0.0, 1.0):
        d = (1 if fx == 1.0 else -1, 0)
    else:
        d = (0, 1 if fy == 1.0 else -1)
    along = BADGE / 2 + 6 + k * (BADGE + 4)
    left = (d[1], -d[0])                      # left of travel, with y growing downward
    side = BADGE / 2 + 3
    return x + d[0] * along + left[0] * side, y + d[1] * along + left[1] * side


def _append_overlay(root, sc, cfg, drawn_nodes, wanted, lyr, cell_of=None, previous=None,
                    composite=False):
    """Badges and flow arrows over the real shapes, at their real positions.

    An arrow follows the drawn line between the same two shapes, in either direction, or else
    leaves the side of its source facing its target. Its badge rides on it, just after the
    source. A step whose endpoints are unchanged keeps the routing and badge position it had."""
    cell_of = cell_of or {}
    previous = previous or {}
    badge_style = cfg.style.get("badge", "ellipse;whiteSpace=wrap;html=1;fillColor=#C25B54;"
                                         "strokeColor=none;fontColor=#FFFFFF;fontStyle=1;")
    flow_style = cfg.style.get("flow", "edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;"
                                       "dashed=1;strokeWidth=2;strokeColor=#C25B54;")
    uses_style = cfg.style.get("flow_uses", FLOW_USES_STYLE)
    # Badges sit on the scenario layer, so at absolute positions: a part inside a composite
    # boundary, or a boundary port, stores its position relative to the boundary.
    absolute = absolute_boxes(root)
    routes = _structure_routes(root, absolute)
    used_on = {}

    def box_of(ident):
        box = absolute.get(cell_of.get(ident, ""))
        if box:
            return box
        entry = drawn_nodes.get(ident)
        xy = _geom_of(entry) if entry else None
        return (xy[0], xy[1], NODE_W, NODE_H) if xy else None

    for st in sc.steps:
        src_cell, tgt_cell = cell_of.get(st.actor, st.actor), cell_of.get(st.target, st.target)
        src_box, tgt_box = box_of(st.actor), (box_of(st.target) if st.target else None)
        keys, pts = {}, []
        here = _box_sig(src_box) + "|" + _box_sig(tgt_box)
        if composite and st.actor and st.target and src_box and tgt_box:
            if (src_cell, tgt_cell) in routes:
                keys, pts = routes[(src_cell, tgt_cell)]
            elif (tgt_cell, src_cell) in routes:
                keys, pts = _reverse_route(*routes[(tgt_cell, src_cell)])
            if not keys or "exitX" not in keys:
                keys = {**_facing(src_box, tgt_box), **keys}
        flow_id, badge_id = f"{sc.key}-flow-{st.step}", f"{sc.key}-badge-{st.step}"
        old_flow = previous.get(flow_id)
        if old_flow and ((old_flow[0].get("from"), old_flow[0].get("to"), old_flow[0].get("uses") or None)
                         != (st.actor, st.target, st.uses or None) or old_flow[0].get("at_box") != here):
            old_flow = None
        if old_flow:
            kept = {k: v for k, v in _style_map(old_flow[1].get("style")).items() if k in _ROUTE_KEYS}
            if kept:
                keys = kept
        if src_box:
            exit_key = (st.actor, keys.get("exitX"), keys.get("exitY"))
            k = used_on.get(exit_key, 0)
            used_on[exit_key] = k + 1
            obj = ET.SubElement(root, "object")
            obj.set("id", badge_id)
            obj.set("label", str(st.step))
            obj.set("scenario", sc.key)
            obj.set("step", str(st.step))
            obj.set("at", st.actor)
            obj.set("at_box", _box_sig(src_box))
            mx = ET.SubElement(obj, "mxCell")
            mx.set("style", badge_style); mx.set("vertex", "1"); mx.set("parent", lyr)
            old_badge = previous.get(badge_id)
            old_g = (old_badge[1].find("mxGeometry") if old_badge and old_badge[0].get("at") == st.actor
                     and old_badge[0].get("at_box") == _box_sig(src_box) else None)
            if old_g is not None:
                mx.append(copy.deepcopy(old_g))
            else:
                if keys:
                    cx, cy = _badge_centre(src_box, keys, pts, k)
                else:
                    cx, cy = src_box[0] + k * (BADGE + 6), src_box[1]
                g = ET.SubElement(mx, "mxGeometry")
                g.set("x", str(int(cx - BADGE // 2)))
                g.set("y", str(int(cy - BADGE // 2)))
                g.set("width", str(BADGE)); g.set("height", str(BADGE)); g.set("as", "geometry")
        if st.actor and st.target:
            obj = ET.SubElement(root, "object")
            obj.set("id", flow_id)
            obj.set("label", uses_label(st.step, st.uses) if st.uses else str(st.step))
            obj.set("scenario", sc.key)
            obj.set("step", str(st.step))
            if st.edge:
                obj.set(cfg.edge_id_attr, st.edge)
            if st.uses:
                obj.set("uses", st.uses)
            obj.set("from", st.actor)
            obj.set("to", st.target)
            obj.set("at_box", here)
            mx = ET.SubElement(obj, "mxCell")
            base = uses_style if st.uses else flow_style
            mx.set("style", _with_keys(base, keys) if keys else base)
            mx.set("edge", "1"); mx.set("parent", lyr)
            mx.set("source", src_cell)
            mx.set("target", tgt_cell)
            old_g = old_flow[1].find("mxGeometry") if old_flow else None
            if old_g is not None:
                mx.append(copy.deepcopy(old_g))
                continue
            g = ET.SubElement(mx, "mxGeometry")
            g.set("relative", "1"); g.set("as", "geometry")
            if pts:
                arr = ET.SubElement(g, "Array", {"as": "points"})
                for px, py in pts:
                    ET.SubElement(arr, "mxPoint", {"x": str(round(px, 1)), "y": str(round(py, 1))})


def _box_sig(box):
    return ",".join(str(int(round(v))) for v in box) if box else ""


def _with_keys(style, keys):
    parts = [p for p in style.split(";") if p and p.split("=", 1)[0] not in keys]
    return ";".join(parts + [f"{k}={v}" for k, v in keys.items()]) + ";"


# ------------------------------------------------------------------------ adoption

def _adopt(root, doc, cfg, wanted, drawn_nodes, drawn_edges, bare_nodes, bare_edges,
           changes, dry_run):
    """Tag unidentified shapes whose label names a row, and the connectors between them.

    A match is exact after normalising case, whitespace and markup, against the label,
    the identifier, or both together. One candidate is adopted; two are reported and
    left alone, because guessing which box an author meant is how a model goes wrong
    quietly.
    """
    index = {}
    for el in bare_nodes:
        obj, mx = _obj_of(el)
        for key in _label_keys(_label_of(obj, mx)):
            index.setdefault(key, []).append(el)
    taken = set()
    used_ids = {el.get("id") for el in root.iter() if el.get("id")}

    for nid, n in wanted.items():
        if nid in drawn_nodes:
            continue
        keys = [k for k in (_norm(n.label), _norm(f"{nid} {n.label}"), _norm(nid)) if k]
        cands = []
        for k in keys:
            cands = list({id(el): el for el in index.get(k, [])
                          if id(el) not in taken}.values())
            if cands:
                break
        if not cands:
            continue
        if len(cands) > 1:
            changes.append(Change("ambig", "node", nid,
                                  f"{len(cands)} shapes are labelled '{n.label}'; none tagged"))
            continue
        el = cands[0]
        taken.add(id(el))
        obj, mx = _obj_of(el)
        changes.append(Change("adopt", "node", nid,
                              f"tagged the shape labelled '{_label_keys(_label_of(obj, mx))[-1]}'"))
        if dry_run:
            drawn_nodes[nid] = (el, obj, mx)
            continue
        obj, mx = _wrap(root, el)
        obj.set(cfg.attr_for(nid), nid)
        old = obj.get("id")
        target = cfg.cell_id_for(nid)
        if old != target and target not in used_ids:
            _rename_cell(root, old, target)
            used_ids.add(target)
        drawn_nodes[nid] = (obj, obj, mx)

    # Connectors: a bare edge between two identified shapes takes the id of the one row
    # joining them, in either direction. Direction then follows the document, which is
    # what the rewire pass in sync does.
    by_cell = {_cell_id(o, m): nid for nid, (_e, o, m) in drawn_nodes.items()}
    rows = {}
    for e in doc.edges:
        if e.id and e.id not in drawn_edges:
            rows.setdefault(frozenset((e.source, e.target)), []).append(e)
    for el in bare_edges:
        obj, mx = _obj_of(el)
        s, t = by_cell.get(mx.get("source")), by_cell.get(mx.get("target"))
        if not (s and t):
            continue
        cands = rows.get(frozenset((s, t)), [])
        if len(cands) != 1:
            if len(cands) > 1:
                changes.append(Change("ambig", "edge", f"{s}->{t}",
                                      f"{len(cands)} rows join these; none tagged"))
            continue
        e = cands.pop()
        flipped = (s, t) != (e.source, e.target)
        changes.append(Change("adopt", "edge", e.id,
                              "tagged; direction follows the document" if flipped else "tagged"))
        if dry_run:
            drawn_edges[e.id] = (el, obj, mx)
            continue
        obj, mx = _wrap(root, el)
        obj.set(cfg.edge_id_attr, e.id)
        drawn_edges[e.id] = (obj, obj, mx)


# -------------------------------------------------------------------------- rename

TOKEN = r"(?<![A-Za-z0-9-]){}(?![A-Za-z0-9])"


def rename(doc_path, drawio_path, old, new, cfg, dry_run=False) -> list:
    """Promote or correct an identifier everywhere it lives.

    In the document body, never its front matter: every whole-token occurrence, prose
    included. An identifier with no letters in it, a plain-number local id, is replaced
    only where it leads a table cell, because the same number in prose or a date is not
    the identifier. When a local id is promoted to a catalogue one its mapping row goes,
    because a catalogued node is its own mapping. In the diagram: the identifier moves to
    the attribute the new id belongs in, the cell id follows with every reference to it,
    and overlay assertions and labels are rewritten.
    """
    from . import markdown as md_mod

    changes = []
    rx = re.compile(TOKEN.format(re.escape(old)))
    promoting = cfg.is_local(old) and not cfg.is_local(new)
    numeric = not re.search(r"[A-Za-z]", old)

    doc = md_mod.read(doc_path, cfg)
    if (new in doc.node_ids() or new in doc.edge_ids()
            or new in {c.id for c in doc.controls} or new in {c.id for c in doc.risks}
            or new in {c.id for c in doc.delivery}):
        raise SystemExit(f"  ! {new} is already an identifier in {doc_path}; refusing to merge "
                         f"two identifiers into one")
    with open(doc_path, encoding="utf-8") as fh:
        text = fh.read()
    fm = re.match(r"^---\r?\n.*?\r?\n---\r?\n", text, re.S)
    head, text = (text[:fm.end()], text[fm.end():]) if fm else ("", text)
    out, in_map = [], False
    for ln in text.split("\n"):
        h = re.match(r"^(#{1,6})\s+(.*)$", ln)
        if h:
            in_map = h.group(2).strip().lower() == cfg.mapping.section.strip().lower()
        if promoting and in_map and ln.lstrip().startswith("|"):
            first = ln.strip().strip("|").split("|")[0].strip().strip("`")
            if first.split()[:1] == [old]:
                changes.append(Change("remove", "map", old,
                                      f"mapping row dropped; {new} is catalogued"))
                continue
        out.append(ln)
    body = "\n".join(out)
    if numeric:
        cell = re.compile(r"(\|\s*)" + re.escape(old) + r"(?![A-Za-z0-9.-])")
        n = 0
        lines = []
        for ln in body.split("\n"):
            if ln.lstrip().startswith("|"):
                ln, k = cell.subn(lambda m: m.group(1) + new, ln)
                n += k
            lines.append(ln)
        new_body = "\n".join(lines)
    else:
        new_body, n = rx.subn(new, body)
    changes.append(Change("rename", "doc", old, f"-> {new}, {n} occurrence(s)"))
    if not dry_run:
        with open(doc_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(head + new_body)

    if drawio_path:
        tree = ET.parse(drawio_path)
        palette_mod.tree_apply(tree.getroot(), cfg.palette, inverse=True)
        page = tree.getroot().find("diagram")
        gm = page.find("mxGraphModel") if page is not None else None
        if gm is None:
            raise SystemExit(f"  ! {drawio_path} is compressed or empty; save it uncompressed")
        root = gm.find("root")
        hits = 0
        renamed_cells = []
        for el in list(root):
            obj, mx = _obj_of(el)
            if obj is None:
                continue
            for a in cfg.node_attrs:
                if obj.get(a) == old:
                    del obj.attrib[a]
                    obj.set(cfg.attr_for(new), new)
                    renamed_cells.append(obj.get("id"))
                    hits += 1
            for a in ("from", "to", "from_abb", "to_abb", cfg.controls.applies_attr,
                      cfg.risks.applies_attr, cfg.delivery.applies_attr):
                if obj.get(a) == old:
                    obj.set(a, new)
            for spec in (cfg.controls, cfg.risks, cfg.delivery):
                for a in (spec.local_attr, spec.id_attr):
                    if obj.get(a) == old:
                        del obj.attrib[a]
                        obj.set(spec.attr_for(new), new)
                        hits += 1
                        # The badge's cell id names its control or risk, so it follows the id.
                        from .controls import cell_id as ctl_cell_id
                        want = ctl_cell_id(new, obj.get(spec.applies_attr, ""), spec)
                        if obj.get("id") != want and not any(el.get("id") == want for el in root.iter()):
                            _rename_cell(root, obj.get("id"), want)
            lab = obj.get("label") or ""
            if rx.search(lab):
                obj.set("label", rx.sub(new, lab))
            tip = obj.get("tooltip") or ""
            if rx.search(tip):
                obj.set("tooltip", rx.sub(new, tip))
        # The cell id follows the identifier, as cfg.cell_id_for says it should be, with
        # every edge end and parent that points at it.
        target = cfg.cell_id_for(new)
        for cid in renamed_cells:
            if cid and cid != target and not any(el.get("id") == target for el in root.iter()):
                _rename_cell(root, cid, target)
        changes.append(Change("rename", "shape", old, f"-> {new}, {hits} shape(s)"))
        if not dry_run:
            palette_mod.tree_apply(tree.getroot(), cfg.palette)
            tree.write(drawio_path, encoding="utf-8", xml_declaration=False)
            with open(drawio_path, "a", encoding="utf-8") as fh:
                fh.write("\n")
    return changes


# ------------------------------------------------------------------------- restyle

# What a style carries that restyle changes. Geometry and routing (exit and entry points,
# waypoints, edgeStyle, container, alignment) are the author's and are kept.
VISUAL_KEYS = ("fillColor", "strokeColor", "strokeWidth", "dashed", "dashPattern", "fontColor",
               "fontSize", "fontStyle", "labelBackgroundColor", "startArrow", "endArrow",
               "startFill", "endFill")
# Styles earlier releases generated, so a diagram drawn with them counts as generated.
LEGACY_BOX = ({"fillColor": "#FFFFFF", "strokeColor": "#3A4654"}, {"fillColor": "#FFFFFF", "strokeColor": "#1F2A3D"},
              {"fillColor": "#F1F5F9", "strokeColor": "#3A4654"}, {"fillColor": "#F1F5F9", "strokeColor": "#1F2A3D"})
LEGACY_EDGE_STROKES = ("#3A4654", "#33404F")


def _kv(style):
    return dict(p.split("=", 1) for p in (style or "").split(";") if "=" in p)


def _visual(style):
    kv = _kv(style)
    return {k: kv[k] for k in VISUAL_KEYS if k in kv}


def _apply_visual(old, new):
    """`old` with its visual keys replaced by `new`'s, everything else kept."""
    keep = [p for p in (old or "").split(";") if p and p.split("=", 1)[0] not in VISUAL_KEYS]
    add = [f"{k}={v}" for k, v in _visual(new).items()]
    return ";".join(keep + add) + ";"


def _generated_box(style, cfg):
    vis = _visual(style)
    styles = [v for k, v in {**STYLE_DEFAULTS, **cfg.style}.items() if k.startswith("node")]
    known = [_visual(v) for v in styles] + [_visual(v + "dashed=1;dashPattern=6 4;") for v in styles]
    legacy = [d for d in LEGACY_BOX if all(vis.get(k) == v for k, v in d.items())]
    return vis in known or bool(legacy)


def restyle(doc, path, cfg, force=False, dry_run=False) -> list:
    """Bring a diagram's generated styles to the binding's [style], keeping its layout.

    A box or connection drawn in a style the skill generates, now or in an earlier
    release, takes the current style for its abstraction or kind; one an author styled by
    hand keeps it unless `force`. Only visual keys change: colours, line, dash, arrows and
    font. Port labels, control badges, regions and the key are generated, so they always
    take the current style; the page takes the binding's background when it has none.
    """
    from .controls import style_for as badge_style_for
    statuses = {c.id: c.attrs.get("status", "") for c in doc.controls}
    from .drawio import PORT_STYLE, REGION_STYLE as REGION
    from .validate import catalogue_levels
    tree = ET.parse(path)
    palette_mod.tree_apply(tree.getroot(), cfg.palette, inverse=True)
    gm = tree.getroot().find("diagram").find("mxGraphModel")
    root = gm.find("root")
    changes = []
    bg = style_value(cfg.style, "background")
    if bg and (force or not gm.get("background")) and gm.get("background") != bg:
        changes.append(Change("restyle", "page", "background", bg))
        if not dry_run:
            gm.set("background", bg)
    levels = catalogue_levels(cfg)
    nodes = {n.id: n for n in doc.nodes}
    edges = {e.id: e for e in doc.edges if e.id}
    for el in list(root):
        obj, mx = _obj_of(el)
        if mx is None:
            continue
        attrs = _attrs_of(obj, mx)
        style = mx.get("style", "")
        want, what, ident = None, None, el.get("id")
        nid = _first(attrs, cfg.node_attrs)
        if mx.get("vertex") == "1" and nid in nodes:
            if force or _generated_box(style, cfg):
                want, what, ident = box_style(nodes[nid], cfg, None, levels)[0], "node", nid
        elif mx.get("edge") == "1" and attrs.get(cfg.edge_id_attr) in edges and not attrs.get("scenario"):
            if force or _kv(style).get("strokeColor") in LEGACY_EDGE_STROKES:
                eid = attrs[cfg.edge_id_attr]
                want, what, ident = edge_style(edges[eid], cfg.style), "edge", eid
        elif attrs.get(BOX_PORT):
            end = "source" if attrs.get("direction") == "provided" else "target"
            want, what = port_end_style(end, cfg.style), "port"
            if not dry_run:
                _fit_box_port(mx, attrs.get("label", ""))
        elif attrs.get(PORT_OF):
            want, what = port_end_style(attrs.get("port_end"), cfg.style), "port"
            if is_legacy_port_style(style) and not dry_run:
                _port_square_geometry(mx, attrs.get("port_end") or "target", attrs.get("label", ""))
        elif _first(attrs, (cfg.controls.local_attr, cfg.controls.id_attr)):
            cid = _first(attrs, (cfg.controls.local_attr, cfg.controls.id_attr))
            want, what = badge_style_for(cfg, cid, cfg.controls, statuses.get(cid, "")), "badge"
        elif _first(attrs, (cfg.risks.local_attr, cfg.risks.id_attr)):
            cid = _first(attrs, (cfg.risks.local_attr, cfg.risks.id_attr))
            want, what = badge_style_for(cfg, cid, cfg.risks), "badge"
        elif _first(attrs, (cfg.delivery.local_attr, cfg.delivery.id_attr)):
            cid = _first(attrs, (cfg.delivery.local_attr, cfg.delivery.id_attr))
            want, what = badge_style_for(cfg, cid, cfg.delivery), "badge"
        elif attrs.get("participant"):
            want, what = cfg.style.get("region", REGION), "region"
        if want is None:
            continue
        new = _apply_visual(style, want)
        if _visual(new) != _visual(style):
            changes.append(Change("restyle", what, ident))
            if not dry_run:
                mx.set("style", new)
    if not dry_run and changes:
        palette_mod.tree_apply(tree.getroot(), cfg.palette)
        tree.write(path, encoding="utf-8", xml_declaration=False)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n")
    # The key is rebuilt from the current styles by sync.
    changes += sync(doc, path, cfg, dry_run=dry_run)
    return changes
