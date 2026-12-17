# SPDX-License-Identifier: Apache-2.0
"""Controls and guardrails: a table in the document, badges on one overlay layer.

A control applies to boxes and lines, and the overlay shows where: a badge carrying the
control's id on each box or line it applies to, and one in a system-wide tray below the
structure for a control that names none. It is the same idea as a threat-model overlay,
such as the OWASP agentic threats drawn on a reference architecture.

Identifiers work as they do for boxes. A catalogued control matches the binding's
`id_pattern`, is checked against the catalogues declared with `entity = "control"`, links
to its page through the [[links]] rules, and is drawn as a solid badge. A local control
matches `local_pattern`, is scoped to its document, is never catalogued or linked, and is
drawn as a white badge outlined in light grey so a reader can tell the two apart.

Ownership follows the rest of the skill: the document owns which controls exist and what
each applies to; the diagram owns where each badge sits. So sync adds a badge for a new
pair, removes one whose pair has gone, and leaves the geometry of every surviving badge
alone, which is what lets an author arrange them by hand.

Each badge carries its control id (in `id_attr`, or `local_attr` for a local one) and the
id of what it applies to (`applies_attr`, empty in the tray). Validation compares those
pairs with the document's in both directions, and reports a badge drawn away from the box
it claims, the overlay equivalent of an arrow re-pointed without its data following.
"""
from __future__ import annotations

from .schema import slug

# Not `lyr-…`: sync treats every layer with that prefix as a scenario overlay it rebuilds.
LAYER_ID = "controls-layer"
BADGE_H = 22
BADGE_GAP = 4
TRAY_GAP = 48
# How far a badge's centre may sit from the box it applies to before it is reported.
NEAR = 48

STYLE = ("rounded=1;arcSize=50;whiteSpace=wrap;html=1;fillColor=#1F2A37;strokeColor=#1F2A37;"
         "fontColor=#FFFFFF;fontSize=11;fontStyle=1;align=center;verticalAlign=middle;")
LOCAL_STYLE = ("rounded=1;arcSize=50;whiteSpace=wrap;html=1;fillColor=#FFFFFF;"
               "strokeColor=#A2ABBA;fontColor=#1F2A37;fontSize=11;"
               "fontStyle=1;align=center;verticalAlign=middle;")
# Risks: a solid red pill with white text and no outline, so a risk never passes for a
# control. A local risk is drawn the same; its LR- identifier says it is local.
RISK_RED, RISK_LOCAL_EDGE = "#DC2626", "#7F1D1D"
RISK_STYLE = (f"rounded=1;arcSize=50;whiteSpace=wrap;html=1;fillColor={RISK_RED};"
              "strokeColor=none;fontColor=#FFFFFF;fontSize=11;"
              "fontStyle=1;align=center;verticalAlign=middle;")
RISK_LOCAL_STYLE = RISK_STYLE
RISK_LAYER_ID = "risks-layer"
# Delivery increments: a square-cornered indigo tag, so an increment reads as work rather
# than as a control or a risk. A local increment is drawn white with an indigo outline.
DELIVERY_INDIGO = "#4F46E5"
DELIVERY_STYLE = (f"rounded=1;arcSize=20;whiteSpace=wrap;html=1;fillColor={DELIVERY_INDIGO};"
                  f"strokeColor={DELIVERY_INDIGO};fontColor=#FFFFFF;fontSize=11;"
                  "fontStyle=1;align=center;verticalAlign=middle;")
DELIVERY_LOCAL_STYLE = (f"rounded=1;arcSize=20;whiteSpace=wrap;html=1;fillColor=#FFFFFF;"
                        f"strokeColor={DELIVERY_INDIGO};fontColor={DELIVERY_INDIGO};fontSize=11;"
                        "fontStyle=1;align=center;verticalAlign=middle;")
DELIVERY_LAYER_ID = "delivery-layer"
# Where each overlay's badges sit, so one never lands on another's: controls along a
# box's foot, risks down its right side, delivery down its left side.
LANES = {"control": 0, "risk": 1, "delivery": 2}


def specs(cfg) -> list:
    """The overlay kinds a binding has: controls, then risks, then delivery."""
    return [cfg.controls, cfg.risks, cfg.delivery]


def lane(spec) -> int:
    return LANES.get(spec.kind, 0)


def badge_styles(spec) -> tuple:
    """(catalogued, local) default badge styles for an overlay kind."""
    if spec.kind == "risk":
        return RISK_STYLE, RISK_LOCAL_STYLE
    if spec.kind == "delivery":
        return DELIVERY_STYLE, DELIVERY_LOCAL_STYLE
    return STYLE, LOCAL_STYLE


def badge_width(text: str) -> int:
    return max(48, 7 * len(str(text or "")) + 18)


def style_for(cfg, cid: str, spec=None, status: str = "") -> str:
    spec = spec or cfg.controls
    local = spec.is_local(cid)
    key = f"{spec.kind}_local" if local else spec.kind
    cat, loc = badge_styles(spec)
    base = cfg.style.get(key, loc if local else cat)
    return merge_style(base, spec.status_style(status))


def merge_style(base: str, over: str) -> str:
    """`base` with each key=value of `over` replacing or added to it, order kept."""
    if not over:
        return base
    parts = [p for p in base.split(";") if p]
    keys = [p.split("=", 1)[0] for p in parts]
    for p in (q for q in over.split(";") if q):
        k = p.split("=", 1)[0]
        if k in keys:
            parts[keys.index(k)] = p
        else:
            parts.append(p)
            keys.append(k)
    return ";".join(parts) + ";"


def style_colours(style: str) -> dict:
    """fill, stroke and ink from a draw.io style, for views drawn without draw.io."""
    kv = dict(p.split("=", 1) for p in (style or "").split(";") if "=" in p)
    return {"fill": kv.get("fillColor", ""), "stroke": kv.get("strokeColor", ""), "ink": kv.get("fontColor", "")}


def cell_id(cid: str, target: str, spec=None) -> str:
    prefix = spec.cell_prefix if spec is not None else "ctl"
    return f"{prefix}-{slug(cid)}-{slug(target) if target else 'system'}"


def is_layer_id(lid, spec=None) -> bool:
    return lid == (spec.layer_id if spec is not None else LAYER_ID)


def placements(pairs, boxes, edge_ends, taken=None, tray_from=None, extent=None,
               top=False, sides=None, label_of=None, lane=None) -> list:
    """Where each new badge goes: [{control, target, x, y, w, h}].

    `pairs` are (control, target) in the order wanted; `boxes` maps a node id to its
    absolute (x, y, w, h); `edge_ends` maps an edge id to its (source, target) node ids;
    `taken` counts the badges already on each target, so a new one fans out beside them;
    `tray_from` is where the system-wide tray continues, past any badges already in it;
    `extent` is (left, bottom) of everything on the structure layer, bands and
    annotations included, so the tray clears them; it defaults to the boxes' own.

    On a box, badges sit along its bottom edge from the right, wrapping upwards when the
    box is full. On a line, they stack at the midpoint between its two boxes' centres. A
    system-wide badge goes in a tray below everything, left to right. A pair whose target
    cannot be placed is skipped, and validation names it.

    `top` puts the badges down a box's right side instead, and above a line's midpoint, so
    a second overlay (risks) does not sit on the first (controls). A target narrower than
    its badge, such as a boundary port's square, has its badges stacked below it, or above
    it with `top`, or, for a port on the top or bottom side (`sides` maps a target to
    its side), beside it along the boundary; its system-wide tray is a row below the first's.

    `lane` names the overlay by its place: 0 as above, 1 as `top`, and 2, the third
    overlay (delivery), down a box's left side, to the left of a line's midpoint, beside a
    narrow target on the side away from the second, and in a third tray row.
    """
    if lane is None:
        lane = 1 if top else 0
    top = lane == 1
    third = lane == 2
    taken = dict(taken or {})
    out = []
    if extent:
        left, bottom = extent
    elif boxes:
        left = min(b[0] for b in boxes.values())
        bottom = max(b[1] + b[3] for b in boxes.values())
    else:
        left, bottom = 40, 40
    tray_x = tray_from if tray_from is not None else left
    for cid, target in pairs:
        w = badge_width(label_of(cid) if label_of else cid)
        if not target:
            # The second overlay's tray is a row below the first's.
            ty = bottom + TRAY_GAP + lane * (BADGE_H + 2 * BADGE_GAP)
            out.append({"control": cid, "target": "", "x": round(tray_x),
                        "y": round(ty), "w": w, "h": BADGE_H})
            tray_x += w + BADGE_GAP
            continue
        k = taken.get(target, 0)
        taken[target] = k + 1
        if target in boxes:
            bx, by, bw, bh = boxes[target]
            side = (sides or {}).get(target, "")
            if third and bw < w + 8:
                # The third overlay's badges on a narrow target, such as a boundary port,
                # stack away from the box: below a port on the top or bottom side, else
                # outside a port on the left or right side, else below it.
                step = BADGE_H + BADGE_GAP
                if side in ("left", "right"):
                    x = bx - 4 - w - k * (w + BADGE_GAP) if side == "left" else bx + bw + 4 + k * (w + BADGE_GAP)
                    y = by + bh / 2 - BADGE_H / 2
                else:
                    x = bx + bw / 2 - w / 2
                    y = by + bh + 2 + k * step if side != "bottom" else by - 2 - (k + 1) * step + BADGE_GAP
            elif third:
                # Down a box's left side from its top corner, just outside it.
                step = BADGE_H + BADGE_GAP
                per_col = max(1, int((bh - 4) // step))
                col, row = divmod(k, per_col)
                x = bx - 3 - w - col * (w + BADGE_GAP)
                y = by - BADGE_H // 2 + row * step
            elif bw < w + 8 and side in ("top", "bottom"):
                # A port on the top or bottom side has its label above or below it, so
                # its badges run along the boundary: the second overlay's to the left.
                step = w + BADGE_GAP
                x = bx - 4 - w - k * step if top else bx + bw + 4 + k * step
                y = by + bh / 2 - BADGE_H / 2
            elif bw < w + 8 and side in ("left", "right"):
                # A port on the left or right side has its label outside, so its badges
                # run inward in a row: the second overlay's above the port's centre line,
                # the first's below it, leaving the line that meets the port clear.
                step = w + BADGE_GAP
                x = bx + bw + 4 + k * step if side == "left" else bx - 4 - w - k * step
                y = by + bh / 2 - BADGE_H - 1 if top else by + bh / 2 + 1
            elif bw < w + 8:
                x = bx + bw / 2 - w / 2
                step = BADGE_H + BADGE_GAP
                y = by - 2 - (k + 1) * step + BADGE_GAP if top else by + bh + 2 + k * step
            elif top:
                # The second overlay's badges stack down a box's right side from its top
                # corner, just outside it, clear of the scenario badges along its top edge
                # and of a line meeting the side's middle.
                step = BADGE_H + BADGE_GAP
                per_col = max(1, int((bh - 4) // step))
                col, row = divmod(k, per_col)
                x = bx + bw + 3 + col * (w + BADGE_GAP)
                y = by - BADGE_H // 2 + row * step
            else:
                per_row = max(1, int((bw - 8) // (w + BADGE_GAP)))
                row, col = divmod(k, per_row)
                x = bx + bw - 4 - (col + 1) * w - col * BADGE_GAP
                y = by + bh - BADGE_H // 2 - row * (BADGE_H + BADGE_GAP)
        elif target in edge_ends and all(e in boxes for e in edge_ends[target]):
            (sx, sy, sw, sh), (tx, ty, tw, th) = (boxes[e] for e in edge_ends[target])
            cx = (sx + sw / 2 + tx + tw / 2) / 2
            cy = (sy + sh / 2 + ty + th / 2) / 2
            step = BADGE_H + BADGE_GAP
            if third:
                # Left of the midpoint, clear of the first overlay's badges stacked on it.
                y = cy - BADGE_H / 2 + k * step
                x = cx - 40 - BADGE_GAP - w
            else:
                y = cy - BADGE_H / 2 - (k + 1) * step if top else cy - BADGE_H / 2 + k * step
                x = cx - w / 2
        else:
            continue
        out.append({"control": cid, "target": target, "x": round(x), "y": round(y),
                    "w": w, "h": BADGE_H})
    return out


def _distance(px, py, box) -> float:
    x, y, w, h = box
    dx = max(x - px, 0, px - (x + w))
    dy = max(y - py, 0, py - (y + h))
    return (dx * dx + dy * dy) ** 0.5


# ----------------------------------------------------------------------- validation

def findings(doc, cfg, diagram=None) -> list:
    """Every controls and risks rule that applies: each table on its own, the controls'
    Mitigates against the risks, and, with a diagram, the badges against the tables."""
    out = []
    for spec in specs(cfg):
        out += _overlay_findings(doc, cfg, diagram, spec)
    out += mitigation_findings(doc, cfg)
    return out


def mitigation_findings(doc, cfg) -> list:
    """Controls mitigate risks: every listed risk wants a control whose Mitigates names
    it, every Mitigates id a listed risk, and, where the document lists risks, every
    control at least one of them."""
    from .validate import _add
    out = []
    risks = {r.id for r in doc.risks}
    named = set()
    for c in doc.controls:
        for rid in c.mitigates:
            named.add(rid)
            if rid not in risks:
                _add(out, cfg, "control_mitigates_unknown",
                     f"{c.id} mitigates {rid}, which is not in {cfg.risks.section}", c.id)
        if risks and not (set(c.mitigates) & risks):
            _add(out, cfg, "control_without_risk",
                 f"{c.id} mitigates none of the risks in {cfg.risks.section}; name the risk "
                 f"it mitigates in its Mitigates cell, or list the risk", c.id)
    by = {}
    for c in doc.controls:
        for rid in c.mitigates:
            by.setdefault(rid, []).append(c.id)
    for r in doc.risks:
        if "controls" in r.attrs and set(r.attrs["controls"]) != set(by.get(r.id, [])):
            said, have = set(r.attrs["controls"]), set(by.get(r.id, []))
            gaps = []
            if said - have:
                gaps.append("names " + ", ".join(sorted(said - have)) + ", whose Mitigates omit it")
            if have - said:
                gaps.append("omits " + ", ".join(sorted(have - said)) + ", whose Mitigates name it")
            _add(out, cfg, "risk_controls_mismatch",
                 f"{r.id}'s Controls cell " + " and ".join(gaps), r.id)
        if r.id not in named:
            _add(out, cfg, "risk_unmitigated",
                 f"{r.id} is mitigated by no control in {cfg.controls.section}; name it in a "
                 f"control's Mitigates cell, or record it as a gap", r.id)
    return out


def _targets(diagram) -> set:
    """What a badge may apply to: boxes, lines and a composite structure's ports."""
    return (diagram.node_ids() | diagram.edge_ids()
            | {p["id"] for p in diagram.attrs.get("boundary_ports", [])})


def _overlay_findings(doc, cfg, diagram, spec) -> list:
    from .validate import _add, load_catalogue
    out = []
    kind = spec.kind
    items = doc.overlay(kind)
    example = {"risk": "LR-01", "delivery": "LD-01"}.get(kind, "LC-01")
    noun = "increment" if kind == "delivery" else kind

    for cell in doc.attrs.get(f"{kind}s_unmatched", []):
        _add(out, cfg, f"{kind}_unmatched",
             f"'{cell[:60]}' in {spec.section} leads with no {noun} id, so the row was not "
             f"read; lead it with a catalogued id or a local one such as {example}", spec.section)
    seen = set()
    for c in items:
        if c.id in seen:
            _add(out, cfg, f"{kind}_duplicate_id", f"{c.id} appears twice in {spec.section}", c.id)
        seen.add(c.id)

    if any(cat.entity == kind for cat in cfg.catalogues):
        known, problems = load_catalogue(cfg, entity=kind)
        for cat, msg in problems:
            _add(out, cfg, "catalogue_unreadable", msg, cat.path)
        if known:
            for c in items:
                if not spec.is_local(c.id) and c.id not in known:
                    _add(out, cfg, f"{kind}_not_in_catalogue",
                         f"{c.id} is not in the {noun}s catalogue", c.id)

    if diagram is None:
        return out

    badges = diagram.attrs.get(f"{kind}_badges", [])
    targets = _targets(diagram)
    boxes = diagram.attrs.get("boxes", {})
    # Badges fan out from their target, so the reach allowed grows with how many share it.
    per_target = {}
    for b in badges:
        per_target[b["target"]] = per_target.get(b["target"], 0) + 1
    for b in badges:
        cid, target, held = b["control"], b["target"], b["attr"]
        where = f"{cid} on {target or 'system-wide'}"
        if held != spec.attr_for(cid):
            _add(out, cfg, f"{kind}_attr_mismatch",
                 f"{cid} is held in '{held}' but belongs in '{spec.attr_for(cid)}'; a local "
                 f"{noun} must never pass for a catalogued one, nor the reverse", where)
        if target and target not in targets:
            _add(out, cfg, f"{kind}_unknown_target",
                 f"the badge for {cid} applies to '{target}', which is not a box or line on "
                 f"the diagram", where)
        elif target in boxes and b.get("centre"):
            reach = NEAR + (per_target.get(target, 1) - 1) * (badge_width(cid) + BADGE_GAP)
            if _distance(*b["centre"], boxes[target]) > reach:
                _add(out, cfg, f"{kind}_misplaced",
                     f"the badge for {cid} says it applies to {target} but is drawn away from "
                     f"it; move it back, or run model sync", where)

    want = {(c.id, a) for c in items for a in (c.applies or [""])}
    drawn = {(b["control"], b["target"]) for b in badges}
    for cid, target in sorted(want - drawn):
        _add(out, cfg, f"{kind}_not_in_diagram",
             f"{cid} applies to {target or 'the whole system'} in the document but has no "
             f"badge there on the {spec.layer} layer; run model sync", cid)
    for cid, target in sorted(drawn - want):
        _add(out, cfg, f"{kind}_not_in_doc",
             f"a badge for {cid} on {target or 'the system-wide tray'} is on the diagram but "
             f"the document does not apply it there; run model sync", cid)
    return out
