# SPDX-License-Identifier: Apache-2.0
"""A step-through animation of a model's scenarios, as one standalone HTML file.

The document supplies the names, the step narratives and the interface details; the
diagram supplies the geometry and the endpoints each step connects. The page draws its
own arrows between the boxes' current positions rather than copying draw.io's routing,
so moving boxes needs nothing but a re-run.

The output opens from disk in any browser: the structure view is embedded as a data
URI, script and styles are inline, and nothing is fetched.

The structure view is the only thing draw.io is needed for, and it is optional. A current
view beside the diagram, `<stem>.svg` or `<stem>.png` with a render record whose
fingerprint matches the diagram, is used as it is: rendered by `model render`, or exported
by hand from draw.io desktop or online and recorded with `model stamp`. Only when there is
no current view is draw.io asked to render one, and only if it is installed. It fails rather than guess:
a step with no narrative, an endpoint with no geometry, or a scenario present on one
side only is an error, because a silent gap produces a confident wrong walkthrough.
"""
from __future__ import annotations

import base64
import json
import os
import re
import struct
import tempfile
import xml.etree.ElementTree as ET

from . import composition, drawio, links, markdown, render, validate
from .schema import Node

DEFAULT_ACCENT = "#D6453D"
TOLERANCE = 0.015          # relative difference between image and diagram aspect ratios


class AnimateError(SystemExit):
    """Raised with every problem found, so one run lists them all."""


# ------------------------------------------------------------------ diagram geometry

def _num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def geometry(path):
    """Absolute geometry of every vertex on the structure layer, keyed by mxCell id.

    draw.io stores a child's position relative to its parent group or container, so
    positions are accumulated up the parent chain until a layer is reached. Returns
    (cells, absolute boxes, structure layer id, structure layer name).
    """
    pages = list(drawio.iter_pages(path))
    if not pages:
        raise AnimateError(f"  ! {path}: no pages")
    cells = drawio._parse_page(pages[0][3])
    layers = drawio._layers(cells)
    if not layers:
        raise AnimateError(f"  ! {path}: no layers")
    base = layers[0]

    boxes = {}

    def absolute(cid, seen=()):
        if cid in boxes:
            return boxes[cid]
        c = cells.get(cid)
        if c is None or c.kind != "vertex" or not c.geom or cid in seen:
            return None
        x, y = _num(c.geom.get("x")), _num(c.geom.get("y"))
        p = cells.get(c.parent)
        if p is not None and p.kind == "vertex":
            pa = absolute(p.id, seen + (cid,))
            if pa:
                x, y = x + pa[0], y + pa[1]
        boxes[cid] = (x, y, _num(c.geom.get("width")), _num(c.geom.get("height")))
        return boxes[cid]

    on_base = {}
    for cid, c in cells.items():
        # A port square sits on its connector's end, positioned relative to the line, so it
        # has no box of its own to measure.
        if c.kind == "vertex" and c.geom and not c.attrs.get("scenario") and not c.attrs.get(drawio.PORT_OF):
            layer = drawio._owning_layer(cells, c)
            if layer is not None and layer.id == base.id:
                b = absolute(cid)
                if b and (b[2] > 0 or b[3] > 0):
                    on_base[cid] = b
    return cells, on_base, base.id, drawio._strip_html(base.label) or "Structure"


def _title_above(style: str) -> float:
    """How far a region's title reaches above its outline: nothing when the title sits
    inside, as the default region style has it; one line of its font, with the spacing
    below it, when a binding puts it above (`verticalLabelPosition=top`)."""
    s = dict(p.split("=", 1) for p in (style or "").split(";") if "=" in p)
    if s.get("verticalLabelPosition") != "top":
        return 0.0
    return round(_num(s.get("fontSize"), 12.0) * 1.3 + _num(s.get("spacingBottom"), 0.0)
                 + _num(s.get("spacing"), 0.0))


def region_boxes(path):
    """{cell id: (x, y, w, h)} of the participating patterns' regions, which sit on
    their own layer at absolute positions. A region whose title is drawn above its
    outline reaches that much higher in the rendered view, so its box does too."""
    pages = list(drawio.iter_pages(path))
    if not pages:
        return {}
    out = {}
    for cid, c in drawio._parse_page(pages[0][3]).items():
        if c.kind == "vertex" and c.geom and c.attrs.get("participant"):
            above = _title_above(c.style) if c.label else 0.0
            out[cid] = (_num(c.geom.get("x")), _num(c.geom.get("y")) - above,
                        _num(c.geom.get("width")), _num(c.geom.get("height")) + above)
    return out


def bounds(boxes):
    xs0 = [b[0] for b in boxes.values()]
    ys0 = [b[1] for b in boxes.values()]
    xs1 = [b[0] + b[2] for b in boxes.values()]
    ys1 = [b[1] + b[3] for b in boxes.values()]
    return min(xs0), min(ys0), max(xs1), max(ys1)


def png_size(data: bytes):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise AnimateError("  ! the structure image is not a PNG")
    w, h = struct.unpack(">II", data[16:24])
    return w, h


def _svg_len(v):
    m = re.match(r"\s*([0-9.]+)\s*(px)?\s*$", v or "")
    return float(m.group(1)) if m else None


def image_info(data: bytes):
    """(mime, width, height) of a PNG or an SVG structure view."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = png_size(data)
        return "image/png", w, h
    head = data[:4096].decode("utf-8", "replace")
    if "<svg" not in head:
        raise AnimateError("  ! the structure image is neither a PNG nor an SVG")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as ex:
        raise AnimateError(f"  ! the structure SVG does not parse: {ex}")
    vb = (root.get("viewBox") or "").replace(",", " ").split()
    if len(vb) == 4:
        w, h = float(vb[2]), float(vb[3])
    else:
        w, h = _svg_len(root.get("width")), _svg_len(root.get("height"))
    if not w or not h:
        raise AnimateError("  ! the structure SVG states no viewBox or pixel size")
    return "image/svg+xml", w, h


RENDER_MODES = ("auto", "always", "never")


def current_view(diagram_path, base_name):
    """A committed view of the structure layer whose record matches the diagram, or None.

    Looks beside the diagram for `<stem>.svg`, then `<stem>.png`. Returns
    (path, None) when current, (None, reason) when not."""
    stem = os.path.splitext(diagram_path)[0]
    reasons = []
    for ext in (".svg", ".png"):
        img = stem + ext
        if not os.path.exists(img):
            continue
        rec = render.check_record(img)
        name = os.path.basename(img)
        if rec is None:
            reasons.append(f"{name} has no render record; record it with `model stamp`")
            continue
        fresh, _src, r = rec
        layers = r.get("layers") or []
        if layers and layers not in ([base_name], [base_name, drawio.REGIONS_LAYER]):
            reasons.append(f"{name} shows layers {layers}, not only {base_name!r}")
            continue
        if not fresh:
            reasons.append(f"{name} is older than the diagram; re-export it and stamp it")
            continue
        return img, None
    if not reasons:
        reasons.append(f"no {os.path.basename(stem)}.svg or .png beside the diagram")
    return None, "; ".join(reasons)


# ------------------------------------------------------------------ assembly

def build(doc_path, cfg, diagram_path=None, image=None, drawio_bin=None, force=False,
          render_mode="auto", out=None):
    """Everything the page needs, as a dict. Raises AnimateError listing every problem.

    `out` is where the page will be written, default `default_out(doc_path)`; a link
    rule's `{rel}` is relative to it."""
    doc = markdown.read(doc_path, cfg)
    page_dir = os.path.dirname(os.path.abspath(out or default_out(doc_path)))
    if not diagram_path:
        block = doc.attrs.get("model") or {}
        if not block.get("diagram"):
            raise AnimateError(f"  ! {doc_path} declares no diagram; add `model: diagram:` "
                               f"to its front matter or pass --diagram")
        diagram_path = os.path.join(os.path.dirname(doc_path), block["diagram"])
    dia = drawio.read(diagram_path, cfg)

    problems = []
    if not force:
        errs = [f for f in validate.check(doc, cfg, dia) if f.severity == "error"]
        problems += [f"  validate: {f}" for f in errs]

    cells, boxes, base_id, base_name = geometry(diagram_path)
    node_cell = {n.id: n.attrs.get("mxcell_id") for n in dia.nodes}
    doc_nodes = {n.id: n for n in doc.nodes}
    # A composite structure's boundary ports are scenario endpoints as well as its parts.
    if doc.attrs.get("model", {}).get("kind") == "composite-structure":
        for p in dia.attrs.get("boundary_ports", []):
            node_cell.setdefault(p["id"], p["mxcell_id"])
        for p in doc.attrs.get("boundary_ports", []):
            doc_nodes.setdefault(p["id"], Node(id=p["id"], label=p.get("name") or p["id"]))
    doc_edges = {e.id: e for e in doc.edges if e.id}
    doc_scen = {s.key: s for s in doc.scenarios}
    dia_scen = {s.key: s for s in dia.scenarios}

    for k in sorted(set(doc_scen) - set(dia_scen)):
        problems.append(f"  {k}: in the document but has no overlay layer on the diagram")
    for k in sorted(set(dia_scen) - set(doc_scen)):
        problems.append(f"  {k}: has an overlay layer but no steps table in the document")

    used_nodes, scenarios = set(), []
    resolver = composition.Resolver(cfg)
    for key in [s.key for s in doc.scenarios if s.key in dia_scen]:
        ds, gs = doc_scen[key], dia_scen[key]
        by_step = {s.step: s for s in ds.steps}
        steps = []
        for g in gs.steps:
            d = by_step.get(g.step)
            where = f"  {key} step {g.step}"
            if d is None:
                problems.append(f"{where}: on the diagram but not in the document's table")
                continue
            if not d.action.strip():
                problems.append(f"{where}: no action text in the document")
            if d.actor and g.actor and d.actor != g.actor:
                problems.append(f"{where}: the document's actor is {d.actor} but the "
                                f"diagram's arrow starts at {g.actor}")
            for end in (g.actor, g.target):
                if not end or not boxes.get(node_cell.get(end)):
                    problems.append(f"{where}: endpoint {end or '(none)'} has no shape on "
                                    f"the structure layer")
                elif end not in doc_nodes:
                    problems.append(f"{where}: endpoint {end} has no row in the document")
                used_nodes.add(end)
            edge = d.edge or g.edge
            if edge and edge not in doc_edges:
                problems.append(f"{where}: interface {edge} has no row in the document")
            step = {"n": g.step, "from": g.actor, "to": g.target, "edge": edge,
                    "action": d.action.strip()}
            if d.uses:
                step["uses"] = _uses(d.uses, doc_path, cfg, resolver, page_dir)
            steps.append(step)
        for s in ds.steps:
            if s.step not in {g.step for g in gs.steps}:
                problems.append(f"  {key} step {s.step}: in the document but has no arrow "
                                f"on the diagram")
        scenarios.append({"key": key, "name": ds.name or gs.name, "steps": steps})

    if not scenarios and not doc.controls and not doc.risks and not doc.delivery and not problems:
        problems.append("  no scenarios, controls, risks or delivery increments to animate")
    if problems:
        raise AnimateError("  ! cannot animate:\n" + "\n".join(problems))

    # The structure view: one supplied, else a current committed view, else a render.
    if render_mode not in RENDER_MODES:
        raise AnimateError(f"  ! render mode must be one of {RENDER_MODES}, not {render_mode!r}")
    if not image and render_mode != "always":
        image, why = current_view(diagram_path, base_name)
        if not image and render_mode == "never":
            raise AnimateError(f"  ! no current view of the {base_name!r} layer: {why}")
        if not image and not render.available(drawio_bin):
            stem = os.path.splitext(os.path.basename(diagram_path))[0]
            raise AnimateError(
                f"  ! no current view of the {base_name!r} layer ({why}), and draw.io desktop "
                f"is not installed to render one. Export only that layer to {stem}.svg, from "
                f"draw.io desktop or online, then record it:\n"
                f"    model stamp {stem}.svg --diagram {os.path.basename(diagram_path)} "
                f"--layer \"{base_name}\"")
    if image:
        with open(image, "rb") as fh:
            view = fh.read()
    else:
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "structure.png")
            render.export(diagram_path, out, fmt="png",
                          layers=render.with_regions(diagram_path, [base_name]), binary=drawio_bin)
            with open(out, "rb") as fh:
                view = fh.read()
    mime, W, H = image_info(view)

    # The view shows the structure alone, or with the participating patterns' regions,
    # which reach beyond the boxes; take the extent whose proportions match it.
    frames = [bounds(boxes)]
    areas = region_boxes(diagram_path)
    if areas:
        frames.append(bounds({**boxes, **areas}))
    # A view rendered before the diagram had its key, and kept current by its record,
    # spans the shapes without the key.
    unkeyed = {k: v for k, v in boxes.items() if not (cells.get(k) and cells[k].attrs.get(drawio.KEY_ATTR))}
    if unkeyed and len(unkeyed) < len(boxes):
        frames.append(bounds(unkeyed))
        if areas:
            frames.append(bounds({**unkeyed, **areas}))
    # draw.io's export adds a one-unit border for the outer shapes' strokes, so a view of
    # boxes spanning 900x80 is 902x82. On a wide, flat diagram that alone moves the
    # proportions past the tolerance, so each extent is also tried with that border.
    frames += [(f[0] - 1, f[1] - 1, f[2] + 1, f[3] + 1) for f in frames]

    def off(f):
        fw, fh = max(f[2] - f[0], 1), max(f[3] - f[1], 1)
        return abs((W / H) - (fw / fh)) / (fw / fh)

    x0, y0, x1, y1 = min(frames, key=off)
    bw, bh = max(x1 - x0, 1), max(y1 - y0, 1)
    if off((x0, y0, x1, y1)) > TOLERANCE:
        raise AnimateError(
            f"  ! the rendered view is {W}x{H} but the shapes span {bw:.0f}x{bh:.0f}, so "
            f"positions would not line up. Something outside the shapes widens the render, "
            f"usually an edge label or waypoint. Add a background rectangle that encloses "
            f"everything on the structure layer, as a frame.")
    s = min(W / bw, H / bh)
    ox, oy = (W - bw * s) / 2, (H - bh * s) / 2

    def px(b):
        return [round((b[0] - x0) * s + ox, 1), round((b[1] - y0) * s + oy, 1),
                round(b[2] * s, 1), round(b[3] * s, 1)]

    # Controls and risks: every badge the diagram draws, positioned on the view, with what
    # the document says each is and applies to. A badge in the system-wide tray sits
    # below the structure, outside the view, so the page lines those up along its foot.
    def overlay(spec, items):
        out = []
        dia_badges = dia.attrs.get(f"{spec.kind}_badges", [])
        for c in items:
            local = spec.is_local(c.id)
            drawn = [b for b in dia_badges if b["control"] == c.id]
            entry = {"id": c.id, "label": spec.display(c.id), "name": c.name, "local": local,
                     "applies": c.attrs.get("applies_text", ""), "targets": [], "ends": [],
                     "badges": [px(b["box"]) for b in drawn if b["target"] and b.get("box")],
                     "tray": (not c.applies) or any(not b["target"] for b in drawn)}
            status = c.attrs.get("status", "")
            if status:
                entry["status"] = status
            over = spec.status_style(status)
            if over:
                from .controls import style_colours
                entry["colours"] = style_colours(over)
            if spec.kind == "risk":
                entry["risk"] = True
                entry["source"] = c.attrs.get("source", "")
                entry["by"] = [k.id for k in doc.controls if c.id in k.mitigates]
            elif spec.kind == "delivery":
                entry["delivery"] = True
                for k in ("capability", "period"):
                    if c.attrs.get(k):
                        entry[k] = c.attrs[k]
            elif c.mitigates:
                entry["mitigates"] = list(c.mitigates)
            for t in c.applies:
                if boxes.get(node_cell.get(t)):
                    entry["targets"].append(t)
                    used_nodes.add(t)
                elif t in doc_edges:
                    ends = [x for x in (doc_edges[t].source, doc_edges[t].target)
                            if x in doc_nodes and boxes.get(node_cell.get(x))]
                    entry["ends"].append(ends)
                    used_nodes.update(ends)
            if not local:
                link = links.resolve(cfg, c.id, page_dir)
                if link is not None and link.href:
                    entry.update({"href": link.href, "target": link.target})
            out.append(entry)
        return out

    controls = overlay(cfg.controls, doc.controls)
    risks = overlay(cfg.risks, doc.risks)
    delivery = overlay(cfg.delivery, doc.delivery)

    # Sorted, because used_nodes is a set and string hashing is randomised per process:
    # iterating it directly gives a different page on every run from the same inputs.
    nodes = {}
    for nid in sorted(used_nodes):
        n = doc_nodes[nid]
        nodes[nid] = {"box": px(boxes[node_cell[nid]]), "name": n.label or nid}
        link = links.resolve(cfg, nid, page_dir)
        if link is not None and link.href:
            nodes[nid].update({"href": link.href, "target": link.target})
    # Every box a link rule resolves gets a hotspot on the view, used in a step or not.
    hot = []
    for n in doc.nodes:
        cell = node_cell.get(n.id)
        if not boxes.get(cell) or any(h["id"] == n.id for h in hot):
            continue
        link = links.resolve(cfg, n.id, page_dir)
        if link is not None and link.href:
            hot.append({"id": n.id, "name": n.label or n.id, "box": px(boxes[cell]),
                        "href": link.href, "target": link.target})
    notes = [f"warn  {f.where}: {f.message}  [{f.rule}]" for f in links.findings(doc, cfg, page_dir)]
    edges = {}
    for sc in scenarios:
        for st in sc["steps"]:
            e = doc_edges.get(st["edge"])
            if e and st["edge"] not in edges:
                edges[st["edge"]] = {"label": e.label,
                                     "details": [[k.replace("_", " ").capitalize(), v]
                                                 for k, v in e.attrs.items()][:3]}
    return {"title": doc.name or os.path.basename(doc_path), "size": [W, H], "nodes": nodes,
            "edges": edges, "scenarios": scenarios, "controls": controls, "risks": risks,
            "delivery": delivery, "hot": hot,
            "notes": notes, "mime": mime,
            "image": base64.b64encode(view).decode("ascii")}


def _uses(value, doc_path, cfg, resolver, page_dir=None):
    """A participation step's drill-in: the ref, and the participating pattern's
    walkthrough when it resolves.

    That page is where `animate` writes it, beside the participating pattern's document.
    The link is made relative in `write`, once the composite pattern's own page has a
    place."""
    val, kind, pid, key = markdown.parse_uses(value, cfg)[:4]
    out = {"ref": val, "kind": kind}
    if kind == "ref":
        out["key"] = key
        # The participating pattern's own page, when a link rule covers its id: a second,
        # lesser link beside the drill-in to its walkthrough.
        link = links.resolve(cfg, pid, page_dir)
        if link is not None and link.href:
            out["page"] = {"href": link.href, "target": link.target, "id": pid}
        paths, _where = resolver.find(pid, doc_path)
        if paths:
            out["_target"] = os.path.abspath(default_out(paths[0]))
    return out


def _links(data, out):
    """Turn each drill-in target into a link relative to the page at `out`, and the way
    back into one relative to the participating pattern's page. Only relative links, so a folder of
    walkthroughs opens from disk and survives being moved as a whole."""
    from urllib.parse import quote
    notes, base = [], os.path.dirname(os.path.abspath(out))
    for sc in data["scenarios"]:
        for st in sc["steps"]:
            u = st.get("uses")
            if not u or "_target" not in u:
                continue
            tgt = u.pop("_target")
            try:
                href = os.path.relpath(tgt, base)
                back = os.path.relpath(os.path.abspath(out), os.path.dirname(tgt))
            except ValueError:               # another drive on Windows: no relative form
                notes.append(f"{sc['key']} step {st['n']}: {u['ref']} is on another drive; "
                             f"no link")
                continue
            u["href"] = quote(href.replace(os.sep, "/"))
            u["back"] = quote(back.replace(os.sep, "/"))
            if not os.path.exists(tgt):
                notes.append(f"{sc['key']} step {st['n']}: {u['ref']} links to "
                             f"{href.replace(os.sep, '/')}, not built yet; run animate there")
    return notes


def controls_out(diagram_path):
    """Where the controls view goes: `<stem>-controls.svg` beside the diagram, the name
    `scan` lists it under."""
    return os.path.splitext(diagram_path)[0] + "-controls.svg"


def risks_out(diagram_path):
    """Where the risks view goes: `<stem>-risks.svg` beside the diagram."""
    return os.path.splitext(diagram_path)[0] + "-risks.svg"


def delivery_out(diagram_path, period="", by=""):
    """Where the delivery view goes: `<stem>-delivery.svg` beside the diagram, with
    `-<period>` for one period's increments, and `-plateau-<period>` for every increment
    up to the end of that period."""
    stem = os.path.splitext(diagram_path)[0] + "-delivery"
    if by:
        return f"{stem}-plateau-{_slug(by)}.svg"
    return f"{stem}-{_slug(period)}.svg" if period else stem + ".svg"


def _slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "-", str(s)).strip("-").lower()


def in_period(item, period="", by=""):
    """Whether a delivery increment belongs in a view: every increment with neither filter,
    those of `period` with it, and those of every period up to and including `by` with
    that, the plateau at the end of `by`. Periods compare as text, so name them so they
    sort (2027-Q1, 2027-Q2). An increment with no period is in only the unfiltered view."""
    p = str(item.get("period") or "").strip()
    if by:
        return bool(p) and p <= str(by).strip()
    if period:
        return p == str(period).strip()
    return True


def delivery_view(doc_path, cfg, out=None, image=None, drawio_bin=None, force=False,
                  render_mode="auto", panel=False, period="", by=""):
    """The delivery view: as `controls_view`, for the Delivery layer, with `period` to show
    one period's increments or `by` to show every increment up to the end of a period."""
    return controls_view(doc_path, cfg, out=out, image=image, drawio_bin=drawio_bin,
                         force=force, render_mode=render_mode, kind="delivery", panel=panel,
                         period=period, by=by)


def risks_view(doc_path, cfg, out=None, image=None, drawio_bin=None, force=False,
               render_mode="auto", panel=False):
    """The risks view: as `controls_view`, for the Risks layer."""
    return controls_view(doc_path, cfg, out=out, image=image, drawio_bin=drawio_bin,
                         force=force, render_mode=render_mode, kind="risk", panel=panel)


def controls_view(doc_path, cfg, out=None, image=None, drawio_bin=None, force=False,
                  render_mode="auto", kind="control", panel=False, period="", by=""):
    """Write the controls view without draw.io: the structure view with every badge drawn
    where the diagram puts it, and the system-wide ones, which have no box to sit on, in a
    labelled row under it. The view is the diagram alone, as large as it can be shown: the
    document's table, and a deck's `list` strip, name each control. With `panel`, a panel
    on the right lists every control by id and name instead, those drawn on the diagram
    first and then the system-wide ones (for risks, with source and mitigating controls).

    It is composed rather than rendered, from the same inputs as the walkthrough, so it
    needs only a current structure view. A render record naming the diagram and the
    Structure and Controls layers is written beside it, so a deck reports it stale when
    the diagram changes. Returns {path, bytes, controls, badges}.
    """
    from . import drawio as drawio_mod
    meta_doc = markdown.read(doc_path, cfg)
    block = meta_doc.attrs.get("model") or {}
    if not block.get("diagram"):
        raise AnimateError(f"  ! {doc_path} declares no diagram")
    diagram_path = os.path.join(os.path.dirname(doc_path), block["diagram"])
    risky = kind == "risk"
    dlv = kind == "delivery"
    spec = cfg.risks if risky else cfg.delivery if dlv else cfg.controls
    out = out or (risks_out(diagram_path) if risky else
                  delivery_out(diagram_path, period, by) if dlv else controls_out(diagram_path))
    data = build(doc_path, cfg, image=image, drawio_bin=drawio_bin, force=force,
                 render_mode=render_mode, out=out)
    data["_palette"] = cfg.palette
    items = data["risks"] if risky else data["delivery"] if dlv else data["controls"]
    noun = "delivery increment" if dlv else kind
    if not items:
        raise AnimateError(f"  ! {doc_path} has no {noun}s to draw")
    if dlv and (period or by):
        items = [c for c in items if in_period(c, period, by)]
        if not items:
            when = f"by the end of {by}" if by else f"in {period}"
            raise AnimateError(f"  ! {doc_path} has no delivery increments {when}; an "
                               f"increment's period comes from the table's Period column")
    data["_view"] = {"kind": kind, "period": period, "by": by}
    whole = "Whole design" if dlv else "System-wide"
    W, H = data["size"]
    boxes = [b for c in items for b in c["badges"]]
    h = sorted(b[3] for b in boxes)[len(boxes) // 2] if boxes else max(18.0, W * 0.012)
    gap, pad = h * 0.35, h * 0.6
    font = "system-ui,-apple-system,'Segoe UI',Roboto,sans-serif"

    def width(cid):
        return max(h * 2.2, (len(cid) * 0.62 + 1.4) * h)

    def badge(c, x, y, w):
        dark = "#1F2A37"
        dash = ""
        if risky:
            fill, ink, edge = "#DC2626", "#FFFFFF", "none"
        elif dlv:
            ind = "#4F46E5"
            fill, ink, edge = ("#FFFFFF", ind, ind) if c["local"] else (ind, "#FFFFFF", ind)
        else:
            fill, ink, edge = ("#FFFFFF", dark, "#A2ABBA") if c["local"] else (dark, "#FFFFFF", dark)
        col = c.get("colours") or {}
        fill, ink, edge = col.get("fill") or fill, col.get("ink") or ink, col.get("stroke") or edge
        sw = 0 if risky else max(1.0, h * .07)
        body = (f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{h / (5 if dlv else 2):.1f}" '
                f'fill="{fill}" stroke="{edge}" stroke-width="{sw:.1f}"{dash}/>'
                f'<text x="{x + w / 2:.1f}" y="{y + h * .68:.1f}" text-anchor="middle" '
                f'font-size="{h * .5:.1f}" font-weight="700" fill="{ink}" font-family="{font}">'
                f'{_esc(c.get("label") or c["id"])}</text>')
        tail = " · ".join(c[k] for k in ("status", "capability", "period") if c.get(k))
        title = f'<title>{_esc((c["id"] + " " + c["name"]).strip() + (" · " + tail if tail else ""))}</title>'
        if c.get("href"):
            return f'<a href="{_esc(c["href"])}">{title}{body}</a>'
        return f"<g>{title}{body}</g>"

    parts = []
    for c in items:
        for b in c["badges"]:
            parts.append(badge(c, b[0], b[1], b[2]))

    tray = [c for c in items if c["tray"]]
    drawn = [c for c in items if c["badges"]]
    if not panel:
        # The system-wide badges in one row under the diagram, after a label; no panel.
        TW, y = float(W), float(H)
        row = [c for c in tray if c not in drawn]
        if row:
            ls = h * 0.62
            x = pad
            y = H + gap
            parts.append(f'<text x="{x:.1f}" y="{y + h * .68:.1f}" font-size="{ls:.1f}" '
                         f'font-weight="700" fill="#5B6474" font-family="{font}">{whole}</text>')
            x += ls * 0.6 * len(whole) + gap * 2
            # Sized like the badges drawn on the diagram, not the panel's.
            ws = sorted(b[2] for b in boxes)
            wd = ws[len(ws) // 2] if ws else None
            for c in row:
                w = max(wd, h * 0.62 * 0.62 * len(c.get("label") or c["id"]) + h * 0.6) if wd else width(c.get("label") or c["id"])
                if x + w > W - pad:
                    x, y = pad + ls * 0.6 * len(whole) + gap * 2, y + h + gap
                parts.append(badge(c, x, y, w))
                x += w + gap
            y += h + pad
        TH = max(float(H), y)
        out_parts = []
        return _write_view(data, out, parts, out_parts, TW, TH, W, H, risky, diagram_path, spec,
                           items, boxes, tray, drawio_mod)

    # The panel on the right lists every control by id and name: those drawn on the
    # diagram first, then the system-wide ones, which have no box to sit on, then a key to
    # the two badge styles. Names wrap to the panel's width.
    tray = [c for c in items if c["tray"]]
    drawn = [c for c in items if c["badges"]]
    ts = max(h * 0.62, W * 0.0085)               # panel text size
    lh = ts * 1.3
    PW = W * 0.42
    G = max(h * 1.2, W * 0.012)                   # white gap between the diagram and the panel
    PX = W + G                                    # where the panel starts
    x0 = PX + pad
    bw = max(width(c.get("label") or c["id"]) for c in items)
    tx = x0 + bw + gap * 2
    per_line = max(12, int((PX + PW - pad - tx) / (ts * 0.52)))

    def wrap(text):
        lines, cur = [], ""
        for word in str(text or "").split():
            if cur and len(cur) + 1 + len(word) > per_line:
                lines.append(cur)
                cur = word
            else:
                cur = f"{cur} {word}".strip()
        return lines + ([cur] if cur else []) or [""]

    out_parts = [f'<rect x="{PX:.1f}" y="0" width="{PW:.1f}" height="__TH__" rx="{h * .4:.1f}" '
                 f'fill="#F5F6F8"/>']
    y = pad
    for heading, group in (("Risks on the diagram" if risky else
                            "Increments on the diagram" if dlv else
                            "Controls and guardrails on the diagram", drawn),
                           (whole, [c for c in tray if c not in drawn])):
        if not group:
            continue
        out_parts.append(f'<text x="{x0:.1f}" y="{y + ts:.1f}" font-size="{ts * 1.05:.1f}" '
                         f'font-weight="700" fill="#5B6474" font-family="{font}">'
                         f'{_esc(heading)}</text>')
        y += lh * 1.5
        for c in group:
            text = c["name"]
            if risky and c.get("source"):
                text += f" (source: {c['source']})"
            if risky:
                text += (f" Mitigated by {', '.join(c['by'])}." if c.get("by")
                         else " No mitigating control listed.")
            if dlv:
                text += "".join(f" {k.capitalize()}: {c[k]}." for k in ("capability", "period")
                                if c.get(k))
            lines = wrap(text)
            out_parts.append(badge(c, x0 + (bw - width(c.get("label") or c["id"])) / 2, y, width(c.get("label") or c["id"])))
            for k, ln in enumerate(lines):
                out_parts.append(f'<text x="{tx:.1f}" y="{y + h * .5 + ts * .36 + k * lh:.1f}" '
                                 f'font-size="{ts:.1f}" fill="#1C2430" font-family="{font}">'
                                 f'{_esc(ln)}</text>')
            y += max(h, len(lines) * lh) + gap * 1.6
        y += lh * 0.6
    out_parts.append(f'<text x="{x0:.1f}" y="{y + ts:.1f}" font-size="{ts * .9:.1f}" '
                     f'fill="#5B6474" font-family="{font}">'
                     + ('Red: catalogued risk  ·  Red, dashed outline: local to this document</text>' if risky
                        else 'Indigo: catalogued increment  ·  Outlined: local to this document</text>' if dlv
                        else 'Dark: catalogued control  ·  Light: local to this document</text>'))
    y += lh + pad

    TW, TH = PX + PW, max(H, y)
    return _write_view(data, out, parts, out_parts, TW, TH, W, H, risky, diagram_path, spec,
                       items, boxes, tray, drawio_mod)


def _write_view(data, out, parts, out_parts, TW, TH, W, H, risky, diagram_path, spec,
                items, boxes, tray, drawio_mod):
    """Write a composed controls or risks view and its render record."""
    from . import palette as palette_mod
    pal = data.pop("_palette", None)
    view = data.pop("_view", None) or {"kind": "risk" if risky else "control"}
    kind = view["kind"]
    what = {"risk": "risks", "delivery": "delivery"}.get(kind, "controls and guardrails")
    if kind == "delivery" and view.get("by"):
        what = f"plateau at the end of {view['by']}"
    elif kind == "delivery" and view.get("period"):
        what = f"delivery in {view['period']}"
    img = data["image"]
    # A badge the diagram places past the structure view's edge, such as one above a port
    # on the top of the boundary, widens the canvas rather than being cut off.
    m = max((b[3] for b in boxes), default=0) * 0.3
    X0 = min([0.0] + [b[0] - m for b in boxes])
    Y0 = min([0.0] + [b[1] - m for b in boxes])
    TW = max([TW] + [b[0] + b[2] + m for b in boxes]) - X0
    TH = max([TH] + [b[1] + b[3] + m for b in boxes]) - Y0
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
           f'width="{TW:.0f}" height="{TH:.0f}" viewBox="{X0:.0f} {Y0:.0f} {TW:.0f} {TH:.0f}">'
           f'<title>{_esc(data["title"])}: {_esc(what)}</title>'
           f'<rect x="{X0:.0f}" y="{Y0:.0f}" width="{TW:.0f}" height="{TH:.0f}" fill="#FFFFFF"/>'
           f'<image x="0" y="0" width="{W}" height="{H}" href="data:{data["mime"]};base64,{img}" '
           f'xlink:href="data:{data["mime"]};base64,{img}"/>'
           + "".join(parts) + "".join(out_parts).replace("__TH__", f"{TH + Y0:.0f}") + "</svg>\n")
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(palette_mod.apply(svg, pal))
    base = drawio_mod.layer_names(diagram_path)[:1]
    render.write_record(diagram_path, out, base + [spec.layer],
                        by={"risk": "model risks-view", "delivery": "model delivery-view"}.get(
                            kind, "model controls-view"))
    res = {"path": os.path.abspath(out), "bytes": os.path.getsize(out),
           "controls": len(items), "kind": kind, "badges": len(boxes), "tray": len(tray)}
    for k in ("period", "by"):
        if view.get(k):
            res[k] = view[k]
    return res


def default_out(doc_path):
    stem = os.path.splitext(os.path.basename(doc_path))[0]
    name = "scenarios.html" if stem == "index" else f"{stem}-scenarios.html"
    return os.path.join(os.path.dirname(doc_path), name)


def write(data, out, accent=None, interval=3.2, palette=None):
    """Write the walkthrough. `accent` defaults to the palette's highlight role."""
    from . import palette as palette_mod
    accent = accent or (palette or {}).get("highlight") or DEFAULT_ACCENT
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", accent or ""):
        raise AnimateError(f"  ! --accent must be a #RRGGBB colour, not {accent!r}")
    img = data.pop("image")
    mime = data.pop("mime", "image/png")
    notes = data.pop("notes", []) + _links(data, out)
    store = "model-animate:" + re.sub(r"[^a-z0-9]+", "-", data["title"].lower()).strip("-")
    html = (_TEMPLATE
            .replace("__TITLE__", _esc(data["title"]))
            .replace("__ACCENT__", accent)
            .replace("__MIME__", mime).replace("__IMG__", img)
            .replace("__W__", str(data["size"][0])).replace("__H__", str(data["size"][1]))
            .replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
            .replace("__STORE__", json.dumps(store))
            .replace("__INTERVAL__", str(int(interval * 1000))))
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(palette_mod.apply(html, palette))
    return {"path": os.path.abspath(out), "bytes": os.path.getsize(out),
            "scenarios": {s["key"]: len(s["steps"]) for s in data["scenarios"]},
            "controls": len(data.get("controls") or []),
            "risks": len(data.get("risks") or []),
            "notes": notes}


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__: walkthrough</title>
<style>
:root{--bg:#F5F6F8;--panel:#FFFFFF;--ink:#1C2430;--muted:#5B6474;--line:#D6DAE1;--accent:__ACCENT__;--pick:#2F4A6D;--shade:rgba(18,24,34,.55)}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#12161D;--panel:#1B212B;--ink:#E6EAF0;--muted:#A2ABBA;--line:#2F3846;--pick:#5C7FAD;--shade:rgba(0,0,0,.6)}}
:root[data-theme="dark"]{--bg:#12161D;--panel:#1B212B;--ink:#E6EAF0;--muted:#A2ABBA;--line:#2F3846;--pick:#5C7FAD;--shade:rgba(0,0,0,.6)}
*{box-sizing:border-box}
[hidden]{display:none !important}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
header{display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between;padding:12px 16px;border-bottom:1px solid var(--line);background:var(--panel)}
h1{font-size:17px;margin:0}
.tabs{display:flex;gap:6px;flex-wrap:wrap}
button{font:inherit;color:var(--ink)}
.tabs button,.ctl button{border:1px solid var(--line);background:var(--panel);border-radius:6px;padding:6px 10px;cursor:pointer}
.tabs button[aria-pressed="true"]{background:var(--pick);color:#fff;border-color:var(--pick)}
main{display:grid;grid-template-columns:minmax(0,1fr) 320px;min-height:calc(100vh - 58px)}
@media (max-width:900px){main{grid-template-columns:1fr}}
.stage{padding:12px}
.canvas{position:relative;width:100%;margin:0 auto;aspect-ratio:__W__/__H__;background:#fff;border:1px solid var(--line);border-radius:6px;overflow:hidden}
.world{position:absolute;inset:0;transform-origin:0 0;transition:transform .7s ease}
.world img,.world svg{position:absolute;inset:0;width:100%;height:100%}
.pop{position:absolute;max-width:340px;background:var(--panel);color:var(--ink);border:2px solid var(--accent);border-radius:8px;padding:10px 12px;box-shadow:0 8px 24px rgba(0,0,0,.25);font-size:13px;pointer-events:none;opacity:0;transform:translateY(6px);transition:opacity .25s,transform .25s}
.pop.on{opacity:1;transform:none}
.pop .n{display:inline-block;background:var(--accent);color:#fff;border-radius:50%;width:22px;height:22px;text-align:center;font-weight:700;line-height:22px;margin-right:6px}
.pop .a{font-weight:600}
.pop .m{color:var(--muted);font-size:12px;margin-top:6px}
aside{border-left:1px solid var(--line);background:var(--panel);padding:14px 16px;display:flex;flex-direction:column;gap:12px}
@media (max-width:900px){aside{border-left:0;border-top:1px solid var(--line)}}
aside h2{font-size:15px;margin:0}
ol{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:4px}
ol li button{display:flex;gap:8px;width:100%;text-align:left;border:1px solid transparent;background:none;border-radius:6px;padding:6px;cursor:pointer}
ol li button:hover{border-color:var(--line)}
ol li button[aria-current="step"]{border-color:var(--accent)}
ol li .k{flex:0 0 22px;height:22px;border-radius:50%;background:var(--line);text-align:center;font-weight:700;font-size:12px;line-height:22px}
ol li button[aria-current="step"] .k,ol li.done .k{background:var(--accent);color:#fff}
.ctl{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.hint{color:var(--muted);font-size:12px}
.back{color:var(--ink);text-decoration:none;border:1px solid var(--line);border-radius:6px;padding:6px 10px;margin-right:8px}
.back:hover,.drill a:hover{border-color:var(--accent)}
.drill{border:1px dashed var(--accent);border-radius:6px;padding:8px 10px}
.drill a{color:var(--ink);font-weight:600;text-decoration:none;border:1px solid var(--line);border-radius:6px;padding:4px 8px;display:inline-block;margin-top:6px}
.chip{color:var(--muted);font-size:12px;margin-left:4px}
.sub{cursor:pointer}
/* Links to a box's own page: hotspots on the view, and names in the steps and the pop-up */
.hot{cursor:pointer}.hot rect{fill-opacity:0}.hot:hover rect,.hot:focus rect{fill-opacity:.12}
.who{font-size:12px;color:var(--muted);margin:0 0 4px 36px}
.who a,.pop .m a,.drill a.page-link{color:var(--pick);text-decoration:underline}
.pop .m a{pointer-events:auto}
.drill a.page-link{border:0;padding:0;margin-left:10px;font-weight:400}
/* BPMN's call-activity marker: a small boxed plus, drawn rather than a glyph so it always renders */
.cam{display:inline-block;position:relative;width:11px;height:11px;border:1.5px solid currentColor;border-radius:2px;margin-right:5px;vertical-align:-1px}
.cam::before,.cam::after{content:"";position:absolute;left:50%;top:50%;background:currentColor;transform:translate(-50%,-50%)}
.cam::before{width:7px;height:1.5px}.cam::after{width:1.5px;height:7px}
.cam.open{color:#8A93A3}
.draw{stroke-dasharray:var(--len);stroke-dashoffset:var(--len);animation:draw .7s ease forwards}
/* Controls: a catalogued control's badge is dark, a local one's white with a light grey outline */
.cb{display:inline-block;flex:0 0 auto;align-self:flex-start;min-width:46px;text-align:center;border-radius:11px;padding:1px 8px;font-size:11px;font-weight:700;line-height:18px;background:#1F2A37;color:#fff;border:1.5px solid #1F2A37}
.cb.local{background:#fff;color:#1F2A37;border-color:#A2ABBA}
.cb.risk{background:#DC2626;color:#fff;border:1.5px solid transparent}
.cb.risk.local{border-color:transparent}
.capp{font-size:12px;color:var(--muted);margin:0 0 4px 62px}
.cbadge{cursor:pointer}
.cbadge a{cursor:pointer}
.tray{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:8px;padding:8px 10px;border:1px dashed var(--line);border-radius:6px;background:var(--panel)}
.tray .cb{cursor:pointer;transition:opacity .2s}
.tray .cb.dim{opacity:.25}
.tray .cb.on{outline:3px solid var(--accent);outline-offset:1px}
@keyframes draw{to{stroke-dashoffset:0}}
.pulse{animation:pulse 1.2s ease-in-out infinite}
@keyframes pulse{50%{stroke-opacity:.35}}
@media (prefers-reduced-motion: reduce){.draw{animation:none;stroke-dashoffset:0}.pulse{animation:none}.pop,.world{transition:none}}
</style>
</head>
<body>
<header>
  <h1><a class="back" id="back" hidden>&#9664; Back to the composite pattern</a>__TITLE__: walkthrough</h1>
  <div class="tabs" role="group" aria-label="Scenario" id="tabs"></div>
</header>
<main>
  <section class="stage">
    <div class="canvas" id="canvas">
      <div class="world" id="world">
        <img alt="Structure view" src="data:__MIME__;base64,__IMG__">
        <svg id="ov" viewBox="0 0 __W__ __H__" aria-hidden="true">
          <defs>
            <marker id="ah" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="__ACCENT__"/></marker>
            <mask id="m"><rect x="0" y="0" width="__W__" height="__H__" fill="#fff"/><g id="holes"></g></mask>
          </defs>
          <rect id="shade" x="0" y="0" width="__W__" height="__H__" fill="var(--shade)" mask="url(#m)" opacity="0"/>
          <g id="hot"></g><g id="done"></g><g id="cur"></g>
        </svg>
      </div>
      <div class="pop" id="pop" role="status" aria-live="polite"></div>
    </div>
    <div class="tray" id="tray" hidden aria-label="System-wide controls"></div>
  </section>
  <aside>
    <h2 id="sname"></h2>
    <div class="ctl" id="ctlbar">
      <button id="prev" aria-label="Previous step">&#9664; Prev</button>
      <button id="next" aria-label="Next step">Next &#9654;</button>
      <button id="play" aria-label="Play">&#9654; Play</button>
      <button id="reset">Restart</button>
      <button id="follow" aria-pressed="true">Zoom to step: on</button>
      <span class="hint" id="hint">Arrow keys step, space plays</span>
    </div>
    <p class="hint" id="chint" hidden>Select a control to see where it applies. Dark badges are catalogued controls, light ones are local to this document.</p>
    <div class="drill" id="drill" hidden></div>
    <ol id="steps"></ol>
  </aside>
</main>
<script>
const D=__DATA__, W=D.size[0], H=D.size[1], K=W/2400, ACC="__ACCENT__", GREY="#8A93A3", NS="http://www.w3.org/2000/svg";
const $=id=>document.getElementById(id);
let si=0, i=-1, timer=null, follow=true, Z={z:1,tx:0,ty:0}, mode="scen", ci=-1;
function el(t,a,p){const e=document.createElementNS(NS,t);for(const k in a)e.setAttribute(k,a[k]);p&&p.appendChild(e);return e;}
const B=id=>{const n=D.nodes[id];return n?{x:n.box[0],y:n.box[1],w:n.box[2],h:n.box[3]}:null;};
const nm=id=>(D.nodes[id]||{}).name||id;
function edgePt(b,tx,ty){const cx=b.x+b.w/2,cy=b.y+b.h/2,dx=tx-cx,dy=ty-cy;if(!dx&&!dy)return[cx,cy];const s=Math.min(dx?(b.w/2)/Math.abs(dx):1e9,dy?(b.h/2)/Math.abs(dy):1e9);return[cx+dx*s,cy+dy*s];}
function arrow(a,b,g,cur,sub){const A=B(a),Bb=B(b);if(!A||!Bb)return[0,0,0,0];let d,cx,cy,mx,my;
  if(a===b){const x0=A.x+A.w*.3,x1=A.x+A.w*.7,y=A.y,h=Math.max(90*K,A.h*.9);d=`M${x0},${y} C${x0},${y-h} ${x1},${y-h} ${x1},${y}`;cx=mx=(x0+x1)/2;cy=y-h*.5;my=y-h*.75;}
  else{const p=edgePt(A,Bb.x+Bb.w/2,Bb.y+Bb.h/2),q=edgePt(Bb,A.x+A.w/2,A.y+A.h/2);
  const dx=q[0]-p[0],dy=q[1]-p[1],len=Math.hypot(dx,dy)||1,bend=Math.min(120*K,len*.18);
  cx=(p[0]+q[0])/2-dy/len*bend;cy=(p[1]+q[1])/2+dx/len*bend;mx=(p[0]+q[0])/4+cx/2;my=(p[1]+q[1])/4+cy/2;d=`M${p[0]},${p[1]} Q${cx},${cy} ${q[0]},${q[1]}`;}
  const at={d,fill:"none",stroke:ACC,"stroke-width":(cur?6:3)*K*(sub?1.3:1),"stroke-opacity":cur?1:.45,"marker-end":"url(#ah)","stroke-linecap":"round"};
  if(sub)at["stroke-dasharray"]=`${18*K} ${8*K} ${3*K} ${8*K}`;
  const path=el("path",at,g);
  if(cur&&!sub){path.style.setProperty("--len",path.getTotalLength());path.classList.add("draw");}
  return[cx,cy,mx,my];}
const BACK=(()=>{try{const b=new URLSearchParams(location.search).get("back");if(!b)return null;const U=self.URL,u=new U(b,location.href);if(!/^(https?|file):$/.test(u.protocol)||u.protocol!==location.protocol||u.origin!==location.origin)return null;return u.href;}catch(e){return null;}})();
function drillTarget(s){const u=s&&s.uses;if(!u||!u.href)return null;const S=D.scenarios[si];
  const back=u.back+(BACK?"?back="+encodeURIComponent(BACK):"")+"#"+encodeURIComponent(S.key+"-"+s.n);
  return u.href+"?back="+encodeURIComponent(back)+"#"+encodeURIComponent(u.key);}
function drill(s){const t=drillTarget(s);if(t){stop();location.assign(t);}}
function marker(x,y,sz,col,g){el("rect",{x:x,y:y,width:sz,height:sz,rx:2*K,fill:"none",stroke:col,"stroke-width":1.8*K,class:"cam"},g);
  el("line",{x1:x+sz*.25,y1:y+sz/2,x2:x+sz*.75,y2:y+sz/2,stroke:col,"stroke-width":1.8*K},g);el("line",{x1:x+sz/2,y1:y+sz*.25,x2:x+sz/2,y2:y+sz*.75,stroke:col,"stroke-width":1.8*K},g);}
function subBadge(s,x0,y0,g){const u=s.uses,live=!!u.href,col=live?"#fff":GREY,t=u.ref,sz=13*K,w=(t.length*8.6+22)*K+sz+6*K,h=28*K;
  const G=el("g",{class:live?"sub":"sub-open"},g);el("rect",{x:x0-w/2,y:y0-h/2,width:w,height:h,rx:14*K,fill:live?ACC:"#fff",stroke:live?ACC:GREY,"stroke-width":2*K,"stroke-dasharray":live?"none":`${5*K} ${4*K}`},G);
  marker(x0-w/2+11*K,y0-sz/2,sz,col,G);
  const t2=el("text",{x:x0+(sz+6*K)/2,y:y0+5*K,"text-anchor":"middle","font-size":14*K,"font-weight":700,fill:col,"font-family":"system-ui,sans-serif"},G);t2.textContent=t;
  const tt=el("title",{},G);tt.textContent=live?"Open the participating pattern "+u.ref:(u.kind==="tbd"?"Open participating pattern, not written yet: ":"No walkthrough to open: ")+u.ref;
  if(live)G.addEventListener("click",()=>drill(s));}
function cam(open){const c=document.createElement("span");c.className=open?"cam open":"cam";c.setAttribute("aria-hidden","true");return c;}
function drillPanel(s){const dp=$("drill");dp.innerHTML="";dp.hidden=!(s&&s.uses);if(dp.hidden)return;const u=s.uses,p=document.createElement("div");
  p.appendChild(cam(!u.href));p.appendChild(document.createTextNode(u.href?`Step ${s.n} runs the participating pattern ${u.ref}.`:u.kind==="tbd"?`Step ${s.n} runs an open participating pattern, ${u.ref}, not written yet.`:`Step ${s.n} runs ${u.ref}, which has no walkthrough to open.`));dp.appendChild(p);
  if(u.href){const a=document.createElement("a");a.setAttribute("href",drillTarget(s));a.textContent="Open "+u.ref+" \u2934";dp.appendChild(a);}
  if(u.page){const a=document.createElement("a");opens(a,u.page);a.className="page-link";a.textContent=u.page.id+" page";a.setAttribute("title",tip(u.page.id+" page",u.page));dp.appendChild(a);}}
function opens(a,t){a.setAttribute("href",t.href);if(t.target!=="same"){a.setAttribute("target","_blank");a.setAttribute("rel","noopener");}}
function tip(name,t){return name+(t.target==="same"?"":" (opens in a new tab)");}
function who(id){const n=D.nodes[id]||{},t=id+" "+nm(id);if(!n.href)return document.createTextNode(t);
  const a=document.createElement("a");opens(a,n);a.textContent=t;a.setAttribute("title",tip(nm(id),n));return a;}
function hotspots(){const g=$("hot");(D.hot||[]).forEach(h=>{const a=el("a",{class:"hot",tabindex:"-1"},g);opens(a,h);
  el("rect",{x:h.box[0],y:h.box[1],width:h.box[2],height:h.box[3],rx:8*K,fill:ACC},a);const t=el("title",{},a);t.textContent=tip(h.name,h);});}
function ring(id,g,strong){const b=B(id);if(b)el("rect",{x:b.x-6*K,y:b.y-6*K,width:b.w+12*K,height:b.h+12*K,rx:10*K,fill:"none",stroke:ACC,"stroke-width":(strong?5:3)*K,class:strong?"pulse":""},g);}
function hole(id){const b=B(id);if(b)el("rect",{x:b.x-8*K,y:b.y-8*K,width:b.w+16*K,height:b.h+16*K,rx:10*K,fill:"#000"},$("holes"));}
function badge(id,n,g,k){const b=B(id);if(!b)return;const x=b.x+14*K+k*30*K,y=b.y+2*K;el("circle",{cx:x,cy:y,r:15*K,fill:ACC,stroke:"#fff","stroke-width":3*K},g);const t=el("text",{x,y:y+5.5*K,"text-anchor":"middle","font-size":16*K,"font-weight":700,fill:"#fff","font-family":"system-ui,sans-serif"},g);t.textContent=n;}
function setZ(z,tx,ty){Z={z,tx,ty};$("world").style.transform=`translate(${tx}px,${ty}px) scale(${z})`;}
function focus(s,mid){const c=$("canvas").getBoundingClientRect(),sc=c.width/W;if(!follow){setZ(1,0,0);return;}
  const bs=[B(s.from),B(s.to)].filter(Boolean),pad=140*K;
  const x0=Math.min(...bs.map(b=>b.x),mid[0])-pad,y0=Math.min(...bs.map(b=>b.y),mid[1])-pad,x1=Math.max(...bs.map(b=>b.x+b.w),mid[0])+pad,y1=Math.max(...bs.map(b=>b.y+b.h),mid[1])+pad+120*K;
  const z=Math.max(1,Math.min(2.6,W/(x1-x0),H/(y1-y0)));
  let tx=c.width/2-((x0+x1)/2)*sc*z,ty=c.height/2-((y0+y1)/2)*sc*z;
  tx=Math.min(0,Math.max(c.width-c.width*z,tx));ty=Math.min(0,Math.max(c.height-c.height*z,ty));setZ(z,tx,ty);}
function showPop(s){const p=$("pop"),E=D.edges[s.edge]||{};
  p.innerHTML='<div><span class="n"></span><span class="a"></span></div><div class="m"></div>';
  p.querySelector(".n").textContent=s.n;p.querySelector(".a").textContent=s.action;
  const det=(E.details||[]).map(d=>d[0]+": "+d[1]).join("  ·  ");
  const m=p.querySelector(".m");m.appendChild(who(s.from));m.appendChild(document.createTextNode(" → "));m.appendChild(who(s.to));
  m.appendChild(document.createTextNode(`${s.edge?"  ·  "+s.edge:""}${E.label?" "+E.label:""}${det?"  ·  "+det:""}${s.uses?"  ·  runs "+s.uses.ref:""}`));
  const c=$("canvas").getBoundingClientRect(),sc=c.width/W,T=(x,y)=>[x*sc*Z.z+Z.tx,y*sc*Z.z+Z.ty];
  const bs=[B(s.from),B(s.to)].filter(Boolean);
  const[ux0,uy0]=T(Math.min(...bs.map(b=>b.x)),Math.min(...bs.map(b=>b.y))),[ux1,uy1]=T(Math.max(...bs.map(b=>b.x+b.w)),Math.max(...bs.map(b=>b.y+b.h)));
  p.classList.remove("on");p.style.left="0px";p.style.top="0px";
  requestAnimationFrame(()=>{const w=p.offsetWidth,h=p.offsetHeight,g=16,cx=(ux0+ux1)/2-w/2,cy=(uy0+uy1)/2-h/2;
    const fits=([x,y])=>x>=8&&y>=8&&x+w<=c.width-8&&y+h<=c.height-8;
    let[x,y]=[[cx,uy1+g],[cx,uy0-h-g],[ux1+g,cy],[ux0-w-g,cy]].find(fits)||[c.width-w-8,c.height-h-8];
    p.style.left=Math.max(8,Math.min(x,c.width-w-8))+"px";p.style.top=Math.max(8,Math.min(y,c.height-h-8))+"px";p.classList.add("on");});}
function render(){const S=D.scenarios[si];$("done").innerHTML="";$("cur").innerHTML="";$("holes").innerHTML="";const used={};
  // Before the first step every step is drawn, faintly, with its number: the scenario at a
  // glance, which is also what a printed page or a deck slide shows.
  S.steps.forEach((s,j)=>{if(i>=0&&j>i)return;const g=j===i?$("cur"):$("done"),k=used[s.from]=(used[s.from]??-1)+1;const mid=arrow(s.from,s.to,g,j===i,!!s.uses);badge(s.from,s.n,g,k);if(s.uses)subBadge(s,mid[2],mid[3],g);
    if(j===i){ring(s.from,g,false);ring(s.to,g,true);hole(s.from);hole(s.to);focus(s,mid);showPop(s);}});
  drillPanel(S.steps[i]);$("shade").setAttribute("opacity",i>=0?1:0);if(i<0){$("pop").classList.remove("on");setZ(1,0,0);}
  document.querySelectorAll("#steps li").forEach((li,j)=>{li.classList.toggle("done",j<i);const b=li.querySelector("button");b.removeAttribute("aria-current");if(j===i)b.setAttribute("aria-current","step");});}
function go(n){i=Math.max(-1,Math.min(D.scenarios[si].steps.length-1,n));render();}
function stop(){clearInterval(timer);timer=null;$("play").innerHTML="&#9654; Play";$("play").setAttribute("aria-label","Play");}
function play(){if(timer){stop();return;}const L=D.scenarios[si].steps.length;if(i>=L-1)go(-1);$("play").innerHTML="&#10074;&#10074; Pause";$("play").setAttribute("aria-label","Pause");go(i+1);timer=setInterval(()=>{if(i>=D.scenarios[si].steps.length-1){stop();return;}go(i+1);},__INTERVAL__);}
function pick(n){stop();mode="scen";ci=-1;$("ctlbar").hidden=false;$("chint").hidden=true;$("tray").hidden=true;si=n;i=-1;document.querySelectorAll("#tabs button").forEach((b,j)=>b.setAttribute("aria-pressed",j===n));
  const S=D.scenarios[n];$("sname").textContent=S.key+" "+S.name;const ol=$("steps");ol.innerHTML="";
  S.steps.forEach((s,j)=>{const li=document.createElement("li"),b=document.createElement("button");b.innerHTML='<span class="k"></span><span></span>';b.firstChild.textContent=s.n;b.lastChild.textContent=s.action;if(s.uses){const c=document.createElement("span");c.className="chip";c.appendChild(cam(!s.uses.href));c.appendChild(document.createTextNode(s.uses.ref));b.lastChild.appendChild(c);}b.onclick=()=>{stop();go(j);};li.appendChild(b);
    if((D.nodes[s.from]||{}).href||(D.nodes[s.to]||{}).href){const w=document.createElement("div");w.className="who";w.appendChild(who(s.from));w.appendChild(document.createTextNode(" → "));w.appendChild(who(s.to));li.appendChild(w);}
    ol.appendChild(li);});
  render();try{localStorage.setItem(__STORE__,S.key);}catch(e){}}
D.scenarios.forEach((S,n)=>{const b=document.createElement("button");b.textContent=S.key+" "+S.name;b.onclick=()=>pick(n);$("tabs").appendChild(b);});
// Controls and guardrails: every badge on the view; selecting one dims the rest and shows
// the boxes it applies to. System-wide badges sit below the structure, outside the view,
// so they are lined up along its foot instead.
let CK="controls",CT=D.controls||[];
const cls=c=>"cb"+(c.risk?" risk":"")+(c.local?" local":"");
function cbadge(c,box,g,dim){const[x,y,w,h]=box,G=el("g",{class:"cbadge",opacity:dim?.22:1},g);
  const host=c.href&&!dim?el("a",{},G):G;if(c.href&&!dim)opens(host,c);
  const ra={x,y,width:w,height:h,rx:h/2,fill:(c.colours&&c.colours.fill)||(c.risk?"#DC2626":(c.local?"#fff":"#1F2A37")),stroke:(c.colours&&c.colours.stroke)||(c.risk?"none":(c.local?"#A2ABBA":"#1F2A37")),"stroke-width":c.risk?0:Math.max(1,h*.07)};
  el("rect",ra,host);
  const t=el("text",{x:x+w/2,y:y+h*.68,"text-anchor":"middle","font-size":h*.5,"font-weight":700,fill:(c.colours&&c.colours.ink)||(c.risk?"#fff":(c.local?"#1F2A37":"#fff")),"font-family":"system-ui,sans-serif"},host);t.textContent=c.label||c.id;
  const tt=el("title",{},host);tt.textContent=c.id+" "+c.name+(c.status?" · "+c.status:"")+(c.href?" (opens its page)":"");
  G.addEventListener("click",e=>{if(!c.href||dim){e.preventDefault();selCtl(CT.indexOf(c));}});}
function renderTray(sel){const t=$("tray"),items=CT.filter(c=>c.tray);t.innerHTML="";t.hidden=!items.length;if(!items.length)return;
  const h=document.createElement("span");h.className="hint";h.textContent="System-wide";t.appendChild(h);
  items.forEach(c=>{const b=document.createElement("span");b.className=cls(c)+(sel&&c!==sel?" dim":"")+(c===sel?" on":"");
    b.textContent=c.label||c.id;b.title=c.id+" "+c.name+(c.status?" · "+c.status:"");if(c.colours){b.style.background=c.colours.fill;b.style.borderColor=c.colours.stroke;b.style.color=c.colours.ink;}b.setAttribute("role","button");b.tabIndex=0;b.onclick=()=>selCtl(CT.indexOf(c));t.appendChild(b);});}
function renderControls(){$("done").innerHTML="";$("cur").innerHTML="";$("holes").innerHTML="";const sel=ci>=0?CT[ci]:null;
  CT.forEach((c,j)=>c.badges.forEach(b=>cbadge(c,b,j===ci?$("cur"):$("done"),!!sel&&j!==ci)));
  renderTray(sel);
  if(sel){sel.targets.forEach(t=>{ring(t,$("cur"),true);hole(t);});sel.ends.forEach(e=>e.forEach(t=>{ring(t,$("cur"),false);hole(t);}));}
  $("shade").setAttribute("opacity",sel?1:0);setZ(1,0,0);ctlPop(sel);
  document.querySelectorAll("#steps li").forEach((li,j)=>{const b=li.querySelector("button");b.removeAttribute("aria-current");if(j===ci)b.setAttribute("aria-current","step");});}
function ctlPop(c){const p=$("pop");if(!c){p.classList.remove("on");return;}
  p.innerHTML='<div><span class="cb"></span> <span class="a"></span></div><div class="m"></div>';
  const b=p.querySelector(".cb");b.textContent=c.id;b.className=cls(c);p.querySelector(".a").textContent=c.name;
  const m=p.querySelector(".m"),what=c.risk?"risk":"control";
  m.appendChild(document.createTextNode((c.local?"Local to this document":"Catalogued "+what)+(c.applies?"  ·  "+(c.risk?"arises at ":"")+c.applies:"")+(c.tray&&!c.targets.length&&!c.ends.length?"  ·  "+(c.risk?"system-wide":"applies system-wide"):"")
    +(c.source?"  ·  source: "+c.source:"")+(c.risk?"  ·  "+(c.by&&c.by.length?"mitigated by "+c.by.join(", "):"no mitigating control listed"):"")+(c.mitigates?"  ·  mitigates "+c.mitigates.join(", "):"")));
  if(c.href){m.appendChild(document.createTextNode("  ·  "));const a=document.createElement("a");opens(a,c);a.textContent=c.id+" page";m.appendChild(a);}
  const cv=$("canvas").getBoundingClientRect();p.classList.remove("on");p.style.left="0px";p.style.top="0px";
  requestAnimationFrame(()=>{p.style.left=Math.max(8,cv.width-p.offsetWidth-8)+"px";p.style.top="8px";p.classList.add("on");});}
function selCtl(j){ci=(j===ci||j<0)?-1:Math.min(j,CT.length-1);renderControls();
  try{history.replaceState(null,"","#"+encodeURIComponent(ci>=0?CT[ci].id:CK));}catch(e){}}
function pickControls(sel,k){stop();if(k)CK=k;CT=D[CK]||[];mode="ctl";i=-1;ci=-1;$("ctlbar").hidden=true;$("drill").hidden=true;$("chint").hidden=false;
  $("chint").textContent=CK==="risks"?"Select a risk to see where it arises and which controls mitigate it.":"Select a control to see where it applies. Dark badges are catalogued controls, light ones are local to this document.";
  const tab=D.scenarios.length+(CK==="risks"&&(D.controls||[]).length?1:0);
  document.querySelectorAll("#tabs button").forEach((b,j)=>b.setAttribute("aria-pressed",j===tab));
  $("sname").textContent=CK==="risks"?"Risks":"Controls and guardrails";const ol=$("steps");ol.innerHTML="";
  CT.forEach((c,j)=>{const li=document.createElement("li"),b=document.createElement("button"),k=document.createElement("span"),t=document.createElement("span");
    k.className=cls(c);k.textContent=c.id;t.textContent=c.name;b.appendChild(k);b.appendChild(t);b.onclick=()=>selCtl(j);li.appendChild(b);
    if(c.applies){const a=document.createElement("div");a.className="capp";a.textContent=c.applies;li.appendChild(a);}ol.appendChild(li);});
  ci=sel??-1;renderControls();}
if((D.controls||[]).length){const b=document.createElement("button");b.textContent="Controls";b.onclick=()=>pickControls(undefined,"controls");$("tabs").appendChild(b);}
if((D.risks||[]).length){const b=document.createElement("button");b.textContent="Risks";b.onclick=()=>pickControls(undefined,"risks");$("tabs").appendChild(b);}
$("follow").onclick=()=>{follow=!follow;$("follow").setAttribute("aria-pressed",follow);$("follow").textContent="Zoom to step: "+(follow?"on":"off");render();};
$("prev").onclick=()=>{stop();go(i-1);};$("next").onclick=()=>{stop();go(i+1);};$("play").onclick=play;$("reset").onclick=()=>{stop();go(-1);};
document.addEventListener("keydown",e=>{if(e.ctrlKey||e.metaKey||e.altKey)return;
  if(mode==="ctl"){if(e.key==="ArrowRight"||e.key==="ArrowDown"){e.preventDefault();selCtl(ci+1);}else if(e.key==="ArrowLeft"||e.key==="ArrowUp"){e.preventDefault();if(ci>0)selCtl(ci-1);}else if(e.key==="Escape"){selCtl(-1);}return;}
  if(e.key==="ArrowRight"){stop();go(i+1);}else if(e.key==="ArrowLeft"){stop();go(i-1);}else if(e.key===" "){e.preventDefault();play();}
  else if(e.key==="d"||e.key==="D"){drill(D.scenarios[si].steps[i]);}else if((e.key==="b"||e.key==="B")&&BACK){location.assign(BACK);}});
window.addEventListener("resize",()=>{if(mode==="ctl")renderControls();else if(i>=0)render();});
function fromHash(){let h="";try{h=decodeURIComponent(location.hash.slice(1));}catch(e){}if(!h)return null;
  for(const k of ["controls","risks"]){const L=D[k]||[];if(h===k&&L.length)return["ctl",-1,k];
    const j=L.findIndex(c=>c.id===h);if(j>=0)return["ctl",j,k];}
  for(let n=0;n<D.scenarios.length;n++){const S=D.scenarios[n],k=S.key;if(h===k)return[n,-1];
    if(h.startsWith(k+"-")){const m=Number(h.slice(k.length+1)),j=S.steps.findIndex(s=>s.n===m);if(j>=0)return[n,j];}}return null;}
function openHash(){const h=fromHash();if(!h)return false;if(h[0]==="ctl"){pickControls(h[1],h[2]);return true;}pick(h[0]);if(h[1]>=0)go(h[1]);return true;}
window.addEventListener("hashchange",openHash);
hotspots();
if(BACK){const a=$("back");a.setAttribute("href",BACK);a.hidden=false;}
{const sub=D.scenarios.some(S=>S.steps.some(s=>s.uses&&s.uses.href));if(sub)$("hint").textContent+=", D opens a participating pattern";if(BACK)$("hint").textContent+=", B goes back";}
let start=0;try{const k=localStorage.getItem(__STORE__);const n=D.scenarios.findIndex(s=>s.key===k);if(n>=0)start=n;}catch(e){}
if(!openHash()){if(D.scenarios.length)pick(start);else pickControls(undefined,(D.controls||[]).length?"controls":"risks");}
</script>
</body>
</html>
"""
