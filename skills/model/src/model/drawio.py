# SPDX-License-Identifier: Apache-2.0
"""draw.io / mxGraph adapter: read a .drawio into a Model, and write one back.

Two facts drive every design choice here.

First, the mxCell id is not a stable key. mxGraphModel.createIds defaults to true,
cellAdded resolves id collisions by generating new ids, and clipboard copy goes through
cloneCells and importCells, so copy, paste, duplicate and moving between pages all
produce fresh ids. Custom attributes are part of the cell's user object and ARE cloned,
so the identifier goes on an <object> wrapper. The consequence: a copy-pasted shape
keeps its identifier and gets a new mxCell id, which is why duplicate detection is
mandatory rather than optional.

Second, scenarios are layers, not pages. A duplicated page regenerates every mxCell id,
so overlay arrows stop referencing the real shapes, and it clones every identifier so a
reader sees each node once per page. Layers keep one set of shapes and one id space.
"""
from __future__ import annotations

import base64
import html
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zlib

from .schema import Model, Node, Edge, Group, Scenario, Step, Control, slug

OBJECT_TAGS = ("object", "UserObject")
# draw.io assigns these its own meaning; they are unavailable as custom properties.
RESERVED = {"id", "label", "placeholders", "tooltip", "link", "linkTarget", "tags", "treeRoot"}
TAG_RE_CHARS = ("<", ">")

# XML attribute names are constrained; anything else is dropped rather than
# written out to produce a file no parser will read.
XML_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")

NODE_W, NODE_H = 220, 80
COL_GAP, ROW_GAP = 120, 48
MARGIN = 80
COMPOSITE_ID = "composite-boundary"
COMPOSITE_STYLE = ("rounded=0;whiteSpace=wrap;html=1;verticalAlign=top;spacingTop=10;"
                   "fillColor=#FFFFFF;strokeColor=#002F6B;"
                   "fontColor=#002F6B;fontSize=16;fontStyle=1;")
PART_STYLE = ("rounded=0;whiteSpace=wrap;html=1;fillColor=#E0EFF2;"
              "strokeColor=#0B909F;fontColor=#1F2A3D;fontSize=12;spacing=6;")
PART_H = 100
# A boundary port's square shows its direction by its fill: a provided port is dark with
# white digits, a required port white with dark digits. Its label carries the name only.
BOUNDARY_PORT_STYLE = ("rounded=0;whiteSpace=wrap;html=1;fillColor=#FFFFFF;"
                       "strokeColor=#002F6B;fontColor=#1F2A3D;fontSize=14;")
PROVIDED_PORT_STYLE = ("rounded=0;whiteSpace=wrap;html=1;fillColor=#000000;"
                       "strokeColor=#002F6B;fontColor=#FFFFFF;fontSize=14;")
BOUNDARY_PORT_STYLES = {"provided": PROVIDED_PORT_STYLE, "required": BOUNDARY_PORT_STYLE}
# Earlier releases' boundary port square, which sync brings to the current one.
LEGACY_BOUNDARY_PORT_STYLES = tuple(s.replace("fontSize=14;", "fontSize=12;")
                                    for s in (BOUNDARY_PORT_STYLE, PROVIDED_PORT_STYLE))
GENERATED_BOUNDARY_PORT_STYLES = tuple(BOUNDARY_PORT_STYLES.values()) + LEGACY_BOUNDARY_PORT_STYLES


def boundary_port_style(direction):
    return BOUNDARY_PORT_STYLES.get(direction, BOUNDARY_PORT_STYLE)


def _luminance(colour):
    m = re.fullmatch(r"#?([0-9A-Fa-f]{6})", (colour or "").strip())
    if not m:
        return None
    r, g, b = (int(m.group(1)[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def port_fill_shows_direction(style, direction):
    """Whether a port square's fill reads as its direction: dark for provided, light for
    required. A fill that is not a plain hex colour is not judged."""
    fill = dict(p.split("=", 1) for p in (style or "").split(";") if "=" in p).get("fillColor", "#FFFFFF")
    lum = _luminance(fill)
    if lum is None:
        return True
    return lum < 0.5 if direction == "provided" else lum >= 0.5
BOUNDARY_PORT_W, BOUNDARY_PORT_H, BOUNDARY_PORT_STEP = 32, 32, 50
BOUNDARY_PORT_LABEL_W, BOUNDARY_PORT_LABEL_H = 230, 42


def boundary_port_number(ident):
    """The number drawn inside a port square, always at least two digits: `P07` -> `07`,
    `P03.1` -> `03.1`, and the legacy `I<N>` form `I3` -> `03`."""
    m = re.fullmatch(r"[PI]([0-9]+)((?:\.[0-9]+)*)", ident)
    return m.group(1).zfill(2) + m.group(2) if m else ident


def boundary_port_label(port):
    """The text beside a port's square: its name. Direction is shown by the square's fill."""
    return (port.get("name") or "").strip()


PORT_SIDES = ("left", "right", "top", "bottom")


def port_side(direction, side=""):
    """The boundary side a port sits on: its `side` attribute when the author set one,
    else left for a provided port and right for a required one."""
    side = (side or "").strip().lower()
    if side in PORT_SIDES:
        return side
    return "left" if direction == "provided" else "right"


def port_label_geometry(side):
    """(x, y) of a port's label relative to its square: outside the boundary, beside a
    left or right port and above or below a top or bottom one."""
    if side == "left":
        return -BOUNDARY_PORT_LABEL_W - 8, -5
    if side == "right":
        return BOUNDARY_PORT_W + 8, -5
    x = -(BOUNDARY_PORT_LABEL_W - BOUNDARY_PORT_W) // 2
    return x, (-BOUNDARY_PORT_LABEL_H - 4 if side == "top" else BOUNDARY_PORT_H + 4)


def boundary_port_label_style(direction, side=""):
    side = port_side(direction, side)
    align = {"left": "right", "right": "left"}.get(side, "center")
    return (f"text;html=1;whiteSpace=wrap;align={align};verticalAlign=middle;"
            "strokeColor=none;fillColor=none;fontColor=#1F2A3D;fontSize=14;")


def composite_part_label(node):
    name = html.escape(node.label or node.id)
    description = node.attrs.get("description", "")
    return f"<b>{name}</b><br>{html.escape(description)}" if description else f"<b>{name}</b>"


# A composite structure's internal connection, arrowed in the direction of flow: solid teal
# for runtime flow, two-headed for a request and its response, dashed grey for configuration
# or influence (kind `secondary`).
COMPOSITE_EDGE_STYLE = ("edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;endArrow=block;endFill=1;"
                        "strokeColor=#0F766E;strokeWidth=1.5;fontSize=14;fontColor=#0F766E;"
                        "labelBackgroundColor=#FFFFFF;")
COMPOSITE_EDGE_STYLES = {
    "": COMPOSITE_EDGE_STYLE,
    "flow": COMPOSITE_EDGE_STYLE,
    "request": COMPOSITE_EDGE_STYLE + "startArrow=block;startFill=1;",
    "secondary": ("edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;dashed=1;endArrow=open;endFill=0;"
                  "strokeColor=#94A3B8;strokeWidth=1.5;fontSize=14;fontColor=#64748B;"
                  "labelBackgroundColor=#FFFFFF;"),
}
# The same styles as earlier releases generated them (labels at 11), so sync still knows
# them as generated and brings them to the current ones.
LEGACY_COMPOSITE_EDGE_STYLES = tuple(s.replace("fontSize=14;", "fontSize=11;") for s in COMPOSITE_EDGE_STYLES.values())


def composite_edge_style(e) -> str:
    return COMPOSITE_EDGE_STYLES.get((e.kind or "").strip().lower(), COMPOSITE_EDGE_STYLE)


BADGE = 30
# A participation step: one arrow standing for a whole participating pattern's flow,
# so it is drawn heavier and dash-dotted, and labelled with BPMN's call-activity marker
# and what it runs, `[+] 3: PAT-905 S1`. The marker is plain ASCII because a boxed-plus
# glyph falls back to an empty box in draw.io's export fonts.
FLOW_USES_STYLE = ("edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;dashed=1;"
                   "dashPattern=12 4 2 4;strokeWidth=3;strokeColor=#C25B54;"
                   "fontColor=#C25B54;fontSize=14;fontStyle=1;labelBackgroundColor=#FFFFFF;")
CALL_MARKER = "[+]"


def uses_label(step, uses) -> str:
    return f"{CALL_MARKER} {step}: {uses}"


# The participating patterns of a composite pattern, each drawn as a dashed region around
# the boxes it binds to: UML's collaboration use. One layer, recomputed by sync from the
# boxes' positions; the regions are not containers and may overlap.
REGIONS_LAYER = "Participating patterns"
REGIONS_LAYER_ID = "lyr-participants"
REGION_PAD, REGION_STEP, REGION_LABEL = 24, 14, 22
# A thin outline with its title above it, so the titles of overlapping regions do not
# cross each other's borders.
REGION_STYLE = ("rounded=1;arcSize=4;whiteSpace=wrap;html=1;fillColor=none;strokeColor=#B4A5E0;"
                "strokeWidth=1;fontColor=#B4A5E0;fontSize=14;fontStyle=1;verticalLabelPosition=top;"
                "verticalAlign=bottom;labelPosition=center;align=left;spacingLeft=8;spacingBottom=2;"
                "pointerEvents=0;")


def participants(m, cfg=None) -> list:
    """(participant, kind, pattern id, composite boxes) per distinct participating
    pattern of a model, in order of first appearance: the pattern id, or `TBD <name>`
    for an open one. The boxes are the Actor and Target of every step that runs it and
    the composite side of every binding."""
    from .markdown import parse_uses
    out = {}
    for sc in m.scenarios:
        for st in sc.steps:
            if not st.uses:
                continue
            val, kind, pid = parse_uses(st.uses, cfg)[:3]
            if kind == "ref":
                key = pid
            elif kind == "tbd":
                key = val
            else:
                continue
            entry = out.setdefault(key, [key, kind, pid, []])
            for b in [st.actor, st.target] + list((st.binding or {}).values()):
                if b and b not in entry[3]:
                    entry[3].append(b)
    return [tuple(v) for v in out.values()]


def participant_names(m, cfg=None) -> dict:
    """Pattern id -> its title, for every participating pattern that resolves."""
    names = {}
    src = m.source or ""
    if not src.lower().endswith((".md", ".markdown", ".mdx")):
        return names
    try:
        from . import config as config_mod
        from .composition import Resolver
        r = Resolver(cfg if cfg is not None and cfg.path else config_mod.load(None, near=src))
        for key, kind, pid, _boxes in participants(m, cfg):
            if kind == "ref":
                paths, _where = r.find(pid, src)
                if paths:
                    names[pid] = r.load(paths[0]).title
    except (OSError, SystemExit, ValueError):
        pass
    return names


def regions(m, boxes, names=None, cfg=None) -> list:
    """The region of each participating pattern: {participant, label, x, y, w, h}.

    `boxes` maps a node id to its absolute (x, y, w, h). Each region encloses the
    composite boxes bound to its participating pattern with padding that grows with the
    region's index, so two regions round the same boxes stay distinguishable, and a
    little more at the top for the label.
    """
    names = names or {}
    out = []
    for i, (key, kind, pid, ids) in enumerate(participants(m, cfg)):
        got = [boxes[b] for b in ids if b in boxes]
        if not got:
            continue
        pad = REGION_PAD + i * REGION_STEP
        x0 = min(b[0] for b in got) - pad
        y0 = min(b[1] for b in got) - pad - REGION_LABEL
        x1 = max(b[0] + b[2] for b in got) + pad
        y1 = max(b[1] + b[3] for b in got) + pad
        if kind == "tbd":
            label = "Open: " + key[4:].strip() if len(key) > 4 else "Open participating pattern"
        else:
            label = f"{pid} {names.get(pid, '')}".strip()
        out.append({"participant": key, "label": label, "x": round(x0), "y": round(y0),
                    "w": round(x1 - x0), "h": round(y1 - y0)})
    return out


def node_label(n, cfg) -> str:
    """The label a box is drawn with: its identifier above its name for a catalogued box
    when `label_ids` is on, else its name. A box with no name shows its identifier."""
    name = n.label or ""
    if not name:
        return n.id
    if getattr(cfg, "label_ids", False) and n.id and not cfg.is_local(n.id) and name != n.id:
        return f"{n.id}\n{name}"
    return name


def link_attrs(cfg, ident, page_dir) -> dict:
    """draw.io's own `link` and `linkTarget` for a box a [[links]] rule resolves, so the
    box is clickable in draw.io and in its exports; {} when no rule resolves it."""
    from . import links
    link = links.resolve(cfg, ident, page_dir)
    if link is None or not link.href:
        return {}
    return {"link": link.href, "linkTarget": "_self" if link.target == "same" else "_blank"}


# ----------------------------------------------------------------- styles and key
#
# A box is drawn by its abstraction, so a reader sees at a glance which boxes are chosen
# products and which are roles still awaiting one: physical solid, logical dashed, local
# (conceptual) lightly filled. A binding sets `node` and may set `node_physical`,
# `node_logical` and `node_conceptual` in [style]; unset, each is derived from `node`.
#
# Every generated diagram carries a key: one row along the bottom, under everything else,
# with one swatch for each kind of box drawn, and for connections, ports and participating
# patterns when there are any. Its cells carry `model_key`, so sync rebuilds them and moves
# the row to stay at the bottom. A diagram with a hand-made key (cells whose id starts
# `legend-`) keeps its own. `[style] key = "none"` draws none.

# The house style, from the RA-017 exemplar: a runtime box teal, a chosen product (SBB)
# orange, a role still awaiting one (ABB) the same orange dashed, a box outside the
# pattern's scope grey; connections straight, heavy and arrowed at the provider, their
# labels on the page colour so a label laid over its own line stays legible; a
# secondary flow (identity, account link, audit) dashed grey. Every key can be set in the
# binding's [style]; these are what an unset key falls back to.
_BOX = "rounded=1;whiteSpace=wrap;html=1;fontStyle=1;align=center;verticalAlign=middle;"
DEFAULT_NODE_STYLE = _BOX + "fillColor=#E0EFF2;strokeColor=#0B909F;fontColor=#1F2A3D;fontSize=15;"
STYLE_DEFAULTS = {
    "node": DEFAULT_NODE_STYLE,
    "node_physical": _BOX + "fillColor=#FFF4E5;strokeColor=#ED6B06;fontColor=#1F2A3D;fontSize=14;",
    "node_logical": _BOX + "fillColor=#FFF4E5;strokeColor=#ED6B06;dashed=1;dashPattern=6 4;fontColor=#1F2A3D;fontSize=14;",
    "node_conceptual": DEFAULT_NODE_STYLE,
    "node_external": _BOX + "fillColor=#F1F5F9;strokeColor=#5A5A5A;fontColor=#1F2A3D;fontSize=15;",
    "edge": ("edgeStyle=none;html=1;strokeColor=#002F6B;strokeWidth=3;startArrow=block;endArrow=none;"
             "fontSize=14;labelBackgroundColor=#F8FAFC;fontColor=#334155;"),
    "edge_secondary": ("edgeStyle=none;html=1;dashed=1;strokeColor=#5A5A5A;strokeWidth=2;startArrow=block;"
                       "endArrow=none;fontSize=14;labelBackgroundColor=#F8FAFC;fontColor=#334155;"),
    "background": "#F8FAFC",
}
KEY_ATTR = "model_key"
KEY_LABELS = {"physical": "SBB, chosen product", "logical": "ABB, no SBB selected yet",
              "conceptual": "Local building block", "external": "Outside this pattern", "": "Building block"}
KEY_ORDER = ("", "conceptual", "physical", "logical", "external")


def style_value(style, key):
    """A [style] key from the binding, else the house default."""
    return (style or {}).get(key) or STYLE_DEFAULTS.get(key, "")


def edge_style(e, style=None):
    """A connection's style: `edge_<kind>` for a connection with a kind, else `edge`."""
    kind = (getattr(e, "kind", "") or "").strip().lower()
    return (style_value(style, f"edge_{kind}") if kind else "") or style_value(style, "edge")
KEY_GAP, KEY_H, KEY_SWATCH = 40, 44, 34


def _with(style: str, **kv) -> str:
    parts = [p for p in style.split(";") if p and p.split("=", 1)[0] not in kv]
    return ";".join(parts + [f"{k}={v}" for k, v in kv.items()]) + ";"


def group_key(group) -> str:
    """A group's name as a [style] key suffix: `Shared control` is `shared_control`."""
    return slug(group).replace("-", "_")


def box_style(n, cfg, style=None, levels=None):
    """(style, level) for one box.

    A box whose group the binding styles (`node_group_<group>`) takes that group's colours,
    so a repository can colour by role, runtime against shared control say, and its
    abstraction still shows: a logical box in the group is drawn dashed. Any other box
    takes its abstraction's style (`node_physical`, `node_logical`, `node_conceptual`), or
    `node_external` for a box outside the pattern's scope, each falling back to the house
    default."""
    from .validate import node_level
    style = style if style is not None else cfg.style
    level = node_level(n, cfg, levels)
    if level is None:
        level = "external"
    level = level or ""
    if n.group:
        own = (style or {}).get(f"node_group_{group_key(n.group)}")
        if own:
            if level == "logical":
                return _with(own, dashed="1", dashPattern="6 4"), f"group:{n.group}:logical"
            return own, f"group:{n.group}"
    return (style_value(style, f"node_{level}") if level else "") or style_value(style, "node"), level


def key_cells(m, cfg, x, y, style=None, levels=None, ports=None, regions=False) -> list:
    """The key's cells as dicts {id, style, value, x, y, w, h}, laid out in one row from
    (x, y). Empty when the binding turns the key off or nothing is drawn."""
    style = style if style is not None else cfg.style
    if str(style.get("key", "row")).lower() == "none" or not m.nodes:
        return []
    used = {}
    for n in m.nodes:
        s, level = box_style(n, cfg, style, levels)
        used.setdefault(level, s)
    # Role groups first, as a reader meets them; then the abstractions; then the dashed
    # variant of a group, which reads as "no SBB selected yet".
    groups = [lvl for lvl in used if lvl.startswith("group:") and not lvl.endswith(":logical")]
    order = groups + [lvl for lvl in KEY_ORDER if lvl in used and lvl != "external"] + \
        [lvl for lvl in used if lvl.endswith(":logical")] + (["external"] if "external" in used else [])
    def label_for(lvl):
        if lvl.startswith("group:"):
            g = lvl[6:]
            if g.endswith(":logical"):
                return (style.get(f"key_group_{group_key(g[:-len(':logical')])}_logical")
                        or style.get("key_logical", KEY_LABELS["logical"]))
            return style.get(f"key_group_{group_key(g)}", g)
        return style.get(f"key_{lvl or 'other'}", KEY_LABELS.get(lvl, lvl))
    entries, shown = [], set()
    for lvl in order:
        swatch, label = _with(used[lvl], fontSize="1"), label_for(lvl)
        if (_with(swatch), label) in shown:
            continue                    # two kinds drawn and named alike are one entry
        shown.add((_with(swatch), label))
        entries.append((f"node-{slug(lvl) if lvl else 'other'}", swatch, label))
    kinds = []
    for e in m.edges:
        k = (e.kind or "").strip().lower()
        if k not in kinds:
            kinds.append(k)
    for k in kinds:
        es = edge_style(type("E", (), {"kind": k})(), style)
        kv = dict(p.split("=", 1) for p in es.split(";") if "=" in p)
        line = (f"shape=line;html=1;strokeWidth={kv.get('strokeWidth', '2')};"
                f"strokeColor={kv.get('strokeColor', '#3A4654')};"
                + ("dashed=1;" if kv.get("dashed") == "1" else ""))
        entries.append((f"connection-{slug(k) if k else 'main'}", line,
                        style.get(f"key_edge_{k}" if k else "key_connection",
                                  k.replace("_", " ").capitalize() if k else "Connection")))
    if ports if ports is not None else any(e.source_port or e.target_port for e in m.edges):
        entries.append(("port-provided", port_end_style("source", style),
                        style.get("key_port_provided", "Offered integration point")))
        entries.append(("port", port_end_style("target", style),
                        style.get("key_port_required", "Needed integration point")))
    if regions:
        rs = style_value({"region": REGION_STYLE, **(style or {})}, "region")
        entries.append(("region", _with(rs, fontSize="1", verticalLabelPosition="middle"),
                        style.get("key_region", "Reference architecture or pattern")))
    cells, cx = [], x + 16
    text = "text;html=1;align=left;verticalAlign=middle;fontSize=13;fontColor=#5A5A5A;"
    cells.append({"id": "key-title", "style": text + "fontStyle=1;fontColor=#202A36;",
                  "value": "KEY", "x": cx, "y": y + 10, "w": 40, "h": 24})
    cx += 56
    for key, swatch_style, label in entries:
        is_port = key.startswith("port")
        cells.append({"id": f"key-swatch-{key}", "style": swatch_style,
                      "value": "01" if is_port else "",
                      "x": cx + (20 - PORT_W) // 2 if is_port else cx,
                      "y": y + 12 + (20 - PORT_H) // 2 if is_port else y + 12,
                      "w": PORT_W if is_port else KEY_SWATCH, "h": PORT_H if is_port else 20})
        if key.startswith("connection"):
            colour = dict(p.split("=", 1) for p in swatch_style.split(";") if "=" in p).get("strokeColor", "#3A4654")
            cells.append({"id": f"key-arrow-{key}", "style": f"triangle;html=1;direction=east;fillColor={colour};strokeColor=none;",
                          "value": "", "x": cx + KEY_SWATCH, "y": y + 16, "w": 10, "h": 12})
            cx += 10
        width = 12 + 7 * len(label)
        cells.append({"id": f"key-label-{key}", "style": text, "value": label,
                      "x": cx + KEY_SWATCH + 8, "y": y + 10, "w": width, "h": 24})
        cx += KEY_SWATCH + 8 + width + 24
    cells.insert(0, {"id": "key-panel", "style": "rounded=1;whiteSpace=wrap;html=1;fillColor=#FFFFFF;"
                                                  "strokeColor=#DEDEDE;",
                     "value": "", "x": x, "y": y, "w": cx - x, "h": KEY_H})
    return cells


# A composite structure's key: what a part, a provided and a required port, and each kind of
# internal connection drawn look like. Labels come from [style] key_part, key_port_provided,
# key_port_required and key_composite_edge_<kind> (request, flow, secondary).
COMPOSITE_KEY_LABELS = {
    "part": "Part",
    "port_provided": "Provided port",
    "port_required": "Required port",
    "request": "Call and its response",
    "flow": "One-way runtime flow",
    "secondary": "Declared binding, not a call",
}


def composite_key_top(boundary_bottom) -> int:
    """The key's top: under the boundary and the labels of any port on its bottom side."""
    return int(boundary_bottom + BOUNDARY_PORT_H // 2 + 4 + BOUNDARY_PORT_LABEL_H + KEY_GAP // 2)


def composite_key_cells(m, cfg, x, y, style=None) -> list:
    style = style if style is not None else (cfg.style or {})
    if str(style.get("key", "row")).lower() == "none":
        return []
    label = lambda k, default_key: style.get(k, COMPOSITE_KEY_LABELS[default_key])
    text = "text;html=1;align=left;verticalAlign=middle;fontSize=13;fontColor=#5A5A5A;"
    entries = [("part", _with(PART_STYLE, fontSize="1"), "", label("key_part", "part"), 34)]
    directions = {p.get("direction") for p in m.attrs.get("boundary_ports", [])}
    for d in ("provided", "required"):
        if d in directions:
            entries.append((f"port-{d}", _with(boundary_port_style(d), fontSize="10", fontStyle="1"),
                            "01" if d == "provided" else "02", label(f"key_port_{d}", f"port_{d}"), 20))
    kinds = []
    for e in m.edges:
        k = (e.kind or "").strip().lower() or "flow"
        if k in COMPOSITE_EDGE_STYLES and k not in kinds:
            kinds.append(k)
    for k in sorted(kinds, key=("request", "flow", "secondary").index):
        es = dict(p.split("=", 1) for p in COMPOSITE_EDGE_STYLES[k].split(";") if "=" in p)
        line = (f"shape=line;html=1;strokeWidth={es.get('strokeWidth', '1.5')};"
                f"strokeColor={es.get('strokeColor')};" + ("dashed=1;" if es.get("dashed") == "1" else ""))
        entries.append((f"connection-{k}", line, "", label(f"key_composite_edge_{k}", k), 34))
    cells, cx = [], x + 16
    cells.append({"id": "key-title", "style": text + "fontStyle=1;fontColor=#202A36;",
                  "value": "KEY", "x": cx, "y": y + 10, "w": 40, "h": 24})
    cx += 56
    for key, swatch, value, text_label, w in entries:
        cells.append({"id": f"key-swatch-{key}", "style": swatch, "value": value,
                      "x": cx, "y": y + 12, "w": w, "h": 20})
        if key.startswith("connection"):
            colour = dict(p.split("=", 1) for p in swatch.split(";") if "=" in p).get("strokeColor")
            arrow = f"triangle;html=1;fillColor={colour};strokeColor=none;"
            cells.append({"id": f"key-arrow-{key}", "style": arrow + "direction=east;",
                          "value": "", "x": cx + w, "y": y + 16, "w": 10, "h": 12})
            if key == "connection-request":
                cells.append({"id": f"key-arrow-start-{key}", "style": arrow + "direction=west;",
                              "value": "", "x": cx - 10, "y": y + 16, "w": 10, "h": 12})
            cx += 10
        width = 12 + 7 * len(text_label)
        cells.append({"id": f"key-label-{key}", "style": text, "value": text_label,
                      "x": cx + w + 8, "y": y + 10, "w": width, "h": 24})
        cx += w + 8 + width + 24
    cells.insert(0, {"id": "key-panel", "style": "rounded=1;whiteSpace=wrap;html=1;fillColor=#FFFFFF;"
                                                  "strokeColor=#DEDEDE;",
                     "value": "", "x": x, "y": y, "w": cx - x, "h": KEY_H})
    return cells


def key_xml(cells, parent="1") -> list:
    """XML for the key's cells. Each is wrapped in an <object>, where draw.io keeps the
    `model_key` attribute when someone saves the diagram."""
    return [f'        <object id="{_esc(c["id"])}" label="{_esc(c["value"])}" {KEY_ATTR}="1">\n'
            f'          <mxCell style="{_esc(c["style"])}" vertex="1" parent="{parent}">\n'
            f'            <mxGeometry x="{c["x"]}" y="{c["y"]}" width="{c["w"]}" height="{c["h"]}" as="geometry" />\n'
            f'          </mxCell>\n'
            f'        </object>' for c in cells]


def region_cell_id(participant) -> str:
    return "region-" + slug(participant)


def badge_extra(spec, item) -> dict:
    """Attributes a badge carries beyond its id and target: a delivery increment's period
    and capability, so a view can pick a period from the diagram alone."""
    if spec.kind != "delivery":
        return {}
    return {k: item.attrs[k] for k in ("period", "capability") if item.attrs.get(k)}


def badge_xml(cfg, p, name, page_dir, spec=None, status="", extra=None) -> str:
    """One control or risk badge as an <object>: its id in the attribute its kind belongs
    in, what it applies to, its name (and status, when the table has one) as the tooltip,
    a link for a catalogued one, its label as the binding displays it and its colours by
    status."""
    from . import controls as controls_mod
    spec = spec or cfg.controls
    cid = p["control"]
    lk = {} if spec.is_local(cid) else link_attrs(cfg, cid, page_dir)
    linked = "".join(f' {k}="{_esc(v)}"' for k, v in lk.items())
    extra = extra or {}
    note = " · ".join(v for v in (extra.get("capability", ""), extra.get("period", "")) if v)
    tip = f' tooltip="{_esc(badge_tooltip(cid, name, " · ".join(v for v in (status, note) if v)))}"'
    more = "".join(f' {k}="{_esc(v)}"' for k, v in extra.items())
    return (f'<object id="{_esc(controls_mod.cell_id(cid, p["target"], spec))}" label="{_esc(spec.display(cid))}" '
            f'{spec.attr_for(cid)}="{_esc(cid)}" {spec.applies_attr}="{_esc(p["target"])}"'
            f'{more}{tip}{linked}><mxCell style="{controls_mod.style_for(cfg, cid, spec, status)}" vertex="1" '
            f'parent="{spec.layer_id}"><mxGeometry x="{p["x"]}" y="{p["y"]}" '
            f'width="{p["w"]}" height="{p["h"]}" as="geometry" /></mxCell></object>')


def badge_tooltip(cid, name, status="") -> str:
    return f"{cid} {name}".strip() + (f" · {status}" if status else "")


# ------------------------------------------------------------------------ reading

def _inflate(text: str) -> str:
    """Base64, then raw DEFLATE (wbits=-15, no zlib header), then URL decode."""
    return urllib.parse.unquote(zlib.decompress(base64.b64decode(text), -15).decode("utf-8"))


def _strip_html(s):
    out, depth = [], 0
    for ch in str(s or ""):
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(ch)
    return "".join(out).strip()


def iter_pages(path):
    """Yield (index, page_id, page_name, mxGraphModel) for every page, either encoding."""
    for i, diagram in enumerate(ET.parse(path).getroot().findall("diagram")):
        model = diagram.find("mxGraphModel")
        if model is None:                       # compressed page
            payload = (diagram.text or "").strip()
            if not payload:
                continue
            model = ET.fromstring(_inflate(payload))
        yield i, diagram.get("id"), diagram.get("name"), model


class _Cell:
    __slots__ = ("id", "label", "style", "parent", "kind", "source", "target", "attrs", "geom")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))


def _parse_page(model) -> dict:
    """Flatten a page's <root> into {mxCell id: _Cell}, unwrapping object/UserObject."""
    cells = {}
    for child in model.find("root"):
        if child.tag in OBJECT_TAGS:
            mx = child.find("mxCell")
            if mx is None:
                continue
            cid, label = child.get("id"), child.get("label")
            attrs = {k: v for k, v in child.attrib.items() if k not in RESERVED}
        elif child.tag == "mxCell":
            mx, cid, label, attrs = child, child.get("id"), child.get("value"), {}
        else:
            continue

        if mx.get("edge") == "1":
            kind = "edge"
        elif mx.get("vertex") == "1":
            kind = "vertex"
        elif mx.get("parent") == "0":
            kind = "layer"
        else:
            kind = "other"

        g = mx.find("mxGeometry")
        cells[cid] = _Cell(
            id=cid, label=label, style=mx.get("style", ""), parent=mx.get("parent"),
            kind=kind, source=mx.get("source"), target=mx.get("target"), attrs=attrs,
            geom={k: g.get(k) for k in ("x", "y", "width", "height")} if g is not None else None,
        )
    return cells


def _layers(cells) -> list:
    return [c for c in cells.values() if c.kind == "layer"]


def overlays_on_wrong_layer(items, layer_names, cfg) -> list:
    """Overlay elements drawn straight onto a layer that is not theirs, as an editor leaves
    them when a selection spanning layers is moved or pasted: a scenario step on the
    structure, a control or risk badge off its layer, a participating pattern's region
    elsewhere. `items` is (cell id, parent id, attrs) for every cell; `layer_names` is
    {layer id: name}. Returns (cell id, what, layer it is on, layer id it belongs on, its
    name), for each element whose own layer exists."""
    by_name = {name: lid for lid, name in layer_names.items()}
    from . import controls as controls_mod
    overlays = controls_mod.specs(cfg)
    out = []
    for cid, parent, attrs in items:
        if parent not in layer_names:
            continue                             # inside a shape or a group: not a layer's child
        if attrs.get("scenario"):
            key = attrs["scenario"]
            want = next((n for n in layer_names.values() if n == key or n.startswith(key + " ")), None)
            what = f"step of {key}"
        elif any(attrs.get(o.local_attr) or attrs.get(o.id_attr) for o in overlays):
            o = next(o for o in overlays if attrs.get(o.local_attr) or attrs.get(o.id_attr))
            noun = "delivery increment" if o.kind == "delivery" else o.kind
            want, what = o.layer, f"{noun} badge"
        elif attrs.get("participant"):
            want, what = REGIONS_LAYER, "participating pattern region"
        else:
            continue
        if want in by_name and layer_names[parent] != want:
            out.append((cid, what, layer_names[parent], by_name[want], want))
    return out


def _owning_layer(cells, cell):
    seen, cur = set(), cell
    while cur is not None and cur.parent not in (None, "0"):
        if cur.id in seen:
            return None                          # cycle guard
        seen.add(cur.id)
        cur = cells.get(cur.parent)
    return cur


def _abs_boxes(cells) -> dict:
    """{cell id: (x, y, w, h)} for every vertex, made absolute through its containers."""
    out = {}

    def geo(c):
        try:
            return tuple(float((c.geom or {}).get(k) or 0) for k in ("x", "y", "width", "height"))
        except ValueError:
            return None

    def resolve(cid, seen=()):
        if cid in out:
            return out[cid]
        c = cells.get(cid)
        g = geo(c) if c is not None and c.kind == "vertex" else None
        if g is None:
            return None
        x, y, w, h = g
        p = cells.get(c.parent)
        if p is not None and p.kind == "vertex" and p.id not in seen:
            pg = resolve(p.id, seen + (cid,))
            if pg:
                x, y = x + pg[0], y + pg[1]
        out[cid] = (x, y, w, h)
        return out[cid]

    for cid, c in cells.items():
        if c.kind == "vertex":
            resolve(cid)
    return out


def read(path, cfg) -> Model:
    """Build a Model from the first page of a .drawio.

    The first layer is the structure; every other layer is a scenario overlay, matched
    to a scenario by the `scenario` attribute on its elements, falling back to the
    layer name.
    """
    m = Model(source=str(path))
    pages = list(iter_pages(path))
    if not pages:
        return m
    _, _, pname, page = pages[0]
    m.name = pname or ""
    cells = _parse_page(page)
    layers = _layers(cells)
    base_id = layers[0].id if layers else "1"
    boundaries = [c.id for c in cells.values() if c.attrs.get("composite_boundary") == "1"]
    m.attrs["composite_boundaries"] = boundaries
    m.attrs["composite_base_id"] = base_id
    m.attrs["composite_boundary_on_base"] = {
        c.id: c.kind == "vertex" and c.parent == base_id
        for c in cells.values() if c.attrs.get("composite_boundary") == "1"
    }
    m.attrs["composite_boundary_style"] = {
        c.id: c.style for c in cells.values() if c.attrs.get("composite_boundary") == "1"
    }
    m.attrs["composite_boxes"] = _abs_boxes(cells)
    # A port square belongs to a box: one on a layer, or in a group an author made to move
    # it with its box, has no box to resolve its lines to.
    m.attrs["detached_ports"] = [(c.id, c.attrs[BOX_PORT]) for c in cells.values()
                                 if c.attrs.get(BOX_PORT) and not (
                                     cells.get(c.parent) is not None and _first(cells[c.parent].attrs, cfg.node_attrs))]
    m.attrs["overlays_on_wrong_layer"] = overlays_on_wrong_layer(
        [(c.id, c.parent, c.attrs) for c in cells.values()], {l.id: l.label for l in layers}, cfg)
    m.attrs["composite_geometry_valid"] = {
        c.id: bool(c.geom and c.geom.get("width") and c.geom.get("height"))
        for c in cells.values() if c.kind == "vertex"
    }
    m.attrs["boundary_ports"] = [
        {"id": c.attrs["boundary_port"], "direction": c.attrs.get("direction", ""),
         "side": port_side(c.attrs.get("direction", ""), c.attrs.get("side", "")),
         "label": _strip_html(c.label), "parent": c.parent, "mxcell_id": c.id, "style": c.style}
        for c in cells.values() if c.attrs.get("boundary_port")
    ]
    m.attrs["boundary_port_labels"] = [
        {"id": c.attrs["boundary_port_label"],
         "label": html.unescape(_strip_html(re.sub(r"<br\s*/?>|</?(?:div|p)>", " ",
                                                   c.label, flags=re.I))),
         "parent": c.parent, "mxcell_id": c.id}
        for c in cells.values() if c.attrs.get("boundary_port_label")
    ]

    id_attrs = cfg.node_attrs
    edge_attr = cfg.edge_id_attr
    seen_groups = {}
    ctl = cfg.controls
    ctl_attrs = (ctl.local_attr, ctl.id_attr)
    overlay_attrs = ctl_attrs + (cfg.risks.local_attr, cfg.risks.id_attr,
                                 cfg.delivery.local_attr, cfg.delivery.id_attr)

    def end_of(cell):
        """The identifier a line's end names: its box, the box a port square sits on, or a
        composite structure's boundary port."""
        if cell is None:
            return ""
        if cell.attrs.get(BOX_PORT):
            box = cells.get(cell.parent)
            return _first(box.attrs, id_attrs) if box is not None else ""
        return _first(cell.attrs, id_attrs) or cell.attrs.get("boundary_port", "")

    for c in cells.values():
        layer = _owning_layer(cells, c)
        on_base = layer is not None and layer.id == base_id
        scen = c.attrs.get("scenario")

        if c.kind == "vertex" and _first(c.attrs, overlay_attrs):
            continue                             # a control or risk badge: read below

        if c.kind == "vertex" and (c.attrs.get(PORT_OF) or c.attrs.get(BOX_PORT)):
            continue                             # a port square, on a connector's end or a box's edge

        if c.kind == "vertex" and on_base and not scen:
            nid = _first(c.attrs, id_attrs)
            if not nid or is_copy(c.attrs):
                continue                         # a band, a legend, an annotation, or a copy of a box
            grp = c.attrs.get(cfg.group_attr, "")
            if grp and grp not in seen_groups:
                seen_groups[grp] = Group(id=grp, label=grp)
            m.nodes.append(Node(
                id=nid, label=_strip_html(c.label), group=grp,
                kind=c.attrs.get(cfg.kind_attr, ""),
                attrs={"mxcell_id": c.id, "id_attr": _which(c.attrs, id_attrs),
                       "composite_parent": c.parent, "composite_style": c.style,
                       "composite_label": c.label,
                       **_extra(c.attrs, id_attrs, cfg)},
            ))

        elif c.kind == "vertex" and c.attrs.get("participant"):
            # A participating pattern's region, on its own layer.
            m.attrs.setdefault("regions", []).append(
                {"participant": c.attrs["participant"], "label": _strip_html(c.label)})

        elif c.kind == "edge" and on_base and not scen:
            s, t = cells.get(c.source), cells.get(c.target)
            # A composite structure's internal connection may end at a boundary port.
            m.edges.append(Edge(
                id=c.attrs.get(edge_attr, ""),
                source=end_of(s) if s else (c.source or ""),
                target=end_of(t) if t else (c.target or ""),
                label=_strip_html(c.label),
                kind=c.attrs.get(cfg.kind_attr, ""),
                source_port=c.attrs.get("source_port", ""),
                target_port=c.attrs.get("target_port", ""),
                attrs={"mxcell_id": c.id, **_extra(c.attrs, id_attrs, cfg)},
            ))

    # Scenario overlays, grouped by the scenario key on each element.
    buckets = {}
    for c in cells.values():
        scen = c.attrs.get("scenario")
        if not scen:
            continue
        layer = _owning_layer(cells, c)
        buckets.setdefault(scen, {"name": _strip_html(layer.label) if layer else scen, "items": []})
        buckets[scen]["items"].append((c, cells))

    for key in sorted(buckets):
        sc = Scenario(key=key, name=buckets[key]["name"])
        for c, cs in buckets[key]["items"]:
            if c.kind != "edge":
                continue                         # badges carry no information the arrow lacks
            s, t = cs.get(c.source), cs.get(c.target)
            try:
                n = int(c.attrs.get("step", ""))
            except ValueError:
                n = 0
            sc.steps.append(Step(
                step=n,
                actor=end_of(s) if s else "",
                target=end_of(t) if t else "",
                action=_unnumber(_strip_html(c.label)),
                edge=c.attrs.get(edge_attr, ""),
                uses=c.attrs.get("uses", ""),
                attrs={k: v for k, v in c.attrs.items()
                       if k in ("from_abb", "to_abb", "from", "to")},
            ))
        sc.steps.sort(key=lambda s: s.step)
        m.scenarios.append(sc)

    # Control and risk badges, one per (control or risk, what it applies to). The model
    # carries one Control per id with every target it is drawn on; the badges themselves,
    # with the attribute that held the id and where each sits, are kept for validation.
    boxes = _abs_boxes(cells)
    node_box = {n.id: boxes[n.attrs["mxcell_id"]] for n in m.nodes
                if n.attrs.get("mxcell_id") in boxes}
    for p in m.attrs["boundary_ports"]:
        if p["mxcell_id"] in boxes:
            node_box.setdefault(p["id"], boxes[p["mxcell_id"]])
    any_badges = False
    from . import controls as controls_mod
    for spec in controls_mod.specs(cfg):
        attrs = (spec.local_attr, spec.id_attr)
        by_id, badges = {}, []
        for c in cells.values():
            if c.kind != "vertex":
                continue
            cid = _first(c.attrs, attrs)
            if not cid:
                continue
            target = c.attrs.get(spec.applies_attr, "")
            b = boxes.get(c.id)
            badges.append({"control": cid, "target": target, "attr": _which(c.attrs, attrs),
                           "cell": c.id, "box": b,
                           "centre": (b[0] + b[2] / 2, b[1] + b[3] / 2) if b else None})
            entry = by_id.setdefault(cid, Control(id=cid))
            if target and target not in entry.applies:
                entry.applies.append(target)
            if c.attrs.get("period") and "period" not in entry.attrs:
                entry.attrs["period"] = c.attrs["period"]
        items = [by_id[k] for k in sorted(by_id)]
        m.set_overlay(spec.kind, items)
        if badges:
            m.attrs[f"{spec.kind}_badges"] = badges
            any_badges = True
    if any_badges:
        m.attrs["boxes"] = node_box

    m.groups = [seen_groups[k] for k in sorted(seen_groups)]
    return m


def _unnumber(s: str) -> str:
    """Drop a leading "3: ", or "[+] 3: " on a participation step, that the writer adds
    for legibility on the canvas."""
    if s.startswith(CALL_MARKER + " "):
        s = s[len(CALL_MARKER) + 1:]
    head, sep, rest = s.partition(":")
    return rest.strip() if sep and head.strip().isdigit() else s


def _first(attrs, names):
    for n in names:
        if attrs.get(n):
            return attrs[n]
    return ""


def _which(attrs, names):
    """The attribute that supplied the identifier, so a local id filed under abb_id is
    visible to validation rather than quietly accepted."""
    return next((n for n in names if attrs.get(n)), "")


def _extra(attrs, id_attrs, cfg):
    skip = set(id_attrs) | {cfg.group_attr, cfg.kind_attr, cfg.edge_id_attr, "scenario", "step",
                            "source_port", "target_port"}
    return {k: v for k, v in attrs.items() if k not in skip}


# A connector's port: a square straddling the edge of the box where the line attaches,
# with the port's number inside (`P02.1` -> `02.1`). As for a boundary port, its fill
# shows its direction: the provider's end of the line (its source) is dark, the
# consumer's end (its target) white. It carries `port_of` (the connector's cell id) and
# `port_end` (source or target), so sync can find and update it and every reader can tell
# it from a box.
PORT_OF = "port_of"
# A port square is the smallest box that holds its number: no padding, 16 high and 6 wide
# per character plus 6, so `01` is 18 x 16.
PORT_H = 16
PORT_W = 18
PORT_SPACING = "spacing=0;spacingTop=0;spacingBottom=0;spacingLeft=0;spacingRight=0;"


def port_size(label):
    """(width, height) of the port square that holds `label`."""
    return 6 * max(len(label or ""), 1) + 6, PORT_H


PORT_STYLE = ("rounded=0;" + PORT_SPACING + "whiteSpace=wrap;html=1;resizable=0;points=[];fillColor=#FFFFFF;"
              "strokeColor=#002F6B;fontColor=#1F2A3D;fontSize=12;fontStyle=1;")
PROVIDED_PORT_END_STYLE = ("rounded=0;" + PORT_SPACING + "whiteSpace=wrap;html=1;resizable=0;points=[];"
                           "fillColor=#002F6B;strokeColor=#002F6B;fontColor=#FFFFFF;fontSize=12;fontStyle=1;")
# Earlier releases drew a port as a text label near the line's end, which sync brings to
# the square.
LEGACY_PORT_STYLE = ("edgeLabel;html=1;align=center;verticalAlign=middle;resizable=0;points=[];"
                     "fontSize=14;fontStyle=1;fontColor=#3A4654;labelBackgroundColor=#FFFFFF;")
PORT_X = {"source": "-1", "target": "1"}


def port_end_style(end, style=None):
    """The square's style for one end of a connector: provided at the source, required at
    the target. `[style] port_provided` and `port` override them."""
    style = style or {}
    if end == "source":
        return style.get("port_provided", PROVIDED_PORT_END_STYLE)
    return style.get("port", PORT_STYLE)


def is_legacy_port_style(style):
    """Whether a port cell is still the text label an earlier release drew."""
    return (style or "").startswith("edgeLabel;")


# A connection's port on an ordinary box: one square per (box, port), a child of the box,
# straddling the side of it that faces the boxes the port connects to, with the port's
# number inside. Every line through that port attaches to the square, not to the box, as
# a line meets a port in UML composite structure. It carries `box_port` (the port id) and
# `direction` (provided or required); its box is its parent cell.
BOX_PORT = "box_port"

# A copy of a box: a second shape carrying the same identifier, drawn so a crowded diagram
# reads better, with `copy="1"` on its object. It is one building block drawn twice: readers
# take the box from its original and resolve a line or port square on a copy to the same
# box, so a copy is never reported as a duplicate.
COPY = "copy"


def is_copy(attrs) -> bool:
    return str((attrs or {}).get(COPY, "")).strip().lower() in ("1", "true", "yes")


def box_port_cell_id(box_cell: str, port: str) -> str:
    return f"{box_cell}-port-{re.sub(r'[^A-Za-z0-9_.-]', '_', port)}"


def box_port_sides(box, towards):
    """Where each of a box's ports sits: {port: (x, y)} relative to the box, for a box
    (x, y, w, h) and {port: [(cx, cy), ...]}, the centres of the boxes each port joins.
    A port goes on the side facing the mean of those centres, and ports sharing a side are
    spread along it in the order of what they face, so their lines do not cross."""
    bx, by, bw, bh = box
    cx, cy = bx + bw / 2, by + bh / 2
    by_side = {}
    for port, centres in towards.items():
        tx = sum(c[0] for c in centres) / len(centres)
        ty = sum(c[1] for c in centres) / len(centres)
        dx, dy = tx - cx, ty - cy
        if abs(dx) / max(bw, 1) >= abs(dy) / max(bh, 1):
            side = "right" if dx >= 0 else "left"
        else:
            side = "bottom" if dy >= 0 else "top"
        by_side.setdefault(side, []).append((port, tx, ty))
    out = {}
    for side, items in by_side.items():
        items.sort(key=lambda t: (t[2], t[1]) if side in ("left", "right") else (t[1], t[2]))
        n = len(items)
        for i, (port, _tx, _ty) in enumerate(items):
            f = (i + 1) / (n + 1)
            pw, ph = port_size(boundary_port_number(port))
            if side == "right":
                x, y = bw - pw / 2, f * bh - ph / 2
            elif side == "left":
                x, y = -pw / 2, f * bh - ph / 2
            elif side == "bottom":
                x, y = f * bw - pw / 2, bh - ph / 2
            else:
                x, y = f * bw - pw / 2, -ph / 2
            out[port] = (round(x), round(y))
    return out


def box_ports_wanted(m, cfg, cell_of=None):
    """{(box id, port): direction} for every connection end that names a port, with the
    centres it faces worked out by the caller. The provider's port is provided, the
    consumer's required."""
    out = {}
    for e in m.edges:
        if e.source_port:
            out.setdefault((e.source, e.source_port), {"direction": "provided", "peers": []})["peers"].append(e.target)
        if e.target_port:
            out.setdefault((e.target, e.target_port), {"direction": "required", "peers": []})["peers"].append(e.source)
    return out


def box_port_xml(cell_id, box_cell, port, direction, x, y, style=None) -> list:
    end = "source" if direction == "provided" else "target"
    pw, ph = port_size(boundary_port_number(port))
    return [
        f'        <object id="{_esc(cell_id)}" label="{_esc(boundary_port_number(port))}" '
        f'{BOX_PORT}="{_esc(port)}" direction="{direction}">',
        f'          <mxCell style="{_esc(port_end_style(end, style))}" vertex="1" parent="{_esc(box_cell)}">',
        f'            <mxGeometry x="{x}" y="{y}" width="{pw}" height="{ph}" as="geometry" />',
        "          </mxCell>",
        "        </object>",
    ]


def port_cells(edge_cell_id: str, e, style=None) -> list:
    """XML for the port squares of one connector, one per end that names a port."""
    if isinstance(style, str):
        style = {"port": style}
    out = []
    for end, port in (("source", e.source_port), ("target", e.target_port)):
        if not port:
            continue
        pid = f"{edge_cell_id}-port-{end}"
        pw, ph = port_size(boundary_port_number(port))
        out.append(f'        <object id="{_esc(pid)}" label="{_esc(boundary_port_number(port))}" '
                   f'{PORT_OF}="{_esc(edge_cell_id)}" port_end="{end}">')
        out.append(f'          <mxCell style="{_esc(port_end_style(end, style))}" vertex="1" connectable="0" '
                   f'parent="{_esc(edge_cell_id)}">')
        out.append(f'            <mxGeometry x="{PORT_X[end]}" width="{pw}" height="{ph}" '
                   'relative="1" as="geometry">')
        out.append(f'              <mxPoint x="{-pw // 2}" y="{-ph // 2}" as="offset" />')
        out.append("            </mxGeometry>")
        out.append("          </mxCell>")
        out.append("        </object>")
    return out


# ------------------------------------------------------------------------ writing

def _esc(s):
    # A raw newline in an attribute is read back as a space, so it is written as draw.io
    # writes one: a character reference.
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;").replace("\n", "&#xa;"))


def _layout(m: Model) -> dict:
    """Deterministic grid: one column per group, nodes stacked within it.

    Mechanical rather than pretty, and that is the intent. The point of generation is
    that every box and arrow exists with the right identifier; arranging them is human
    judgement, and `sync` is what preserves that arrangement afterwards.
    """
    order, cols = [], {}
    for n in m.nodes:
        cols.setdefault(n.group or "", []).append(n)
        if (n.group or "") not in order:
            order.append(n.group or "")
    pos = {}
    x = MARGIN
    for g in order:
        y = MARGIN + (60 if g else 0)
        for n in cols[g]:
            pos[n.id] = (x, y)
            y += NODE_H + ROW_GAP
        x += NODE_W + COL_GAP
    return pos


def write(m: Model, path, cfg, style=None) -> None:
    """Emit a complete .drawio: structure on the base layer, one layer per scenario."""
    style = style or {}
    composite = m.attrs.get("model", {}).get("kind") == "composite-structure"
    pos = ({n.id: (40 + (i % 3) * 280, 60 + (i // 3) * 120)
            for i, n in enumerate(m.nodes)} if composite else _layout(m))
    out = []
    out.append('<mxfile host="model-skill" type="device" compressed="false">')
    out.append(f'  <diagram id="p-{slug(m.name) or "model"}" name="{_esc(m.name or "Model")}">')
    bg = (style or {}).get("background") or STYLE_DEFAULTS["background"]
    out.append('    <mxGraphModel dx="1422" dy="798" grid="0" gridSize="10" guides="1" '
               'tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" '
               f'pageWidth="1920" pageHeight="1080" background="{_esc(bg)}" math="0" shadow="0">')
    out.append("      <root>")
    out.append('        <mxCell id="0" />')
    out.append('        <mxCell id="1" value="Structure" parent="0" />')
    areas = regions(m, {n: (x, y, NODE_W, NODE_H) for n, (x, y) in pos.items()},
                    participant_names(m, cfg), cfg)
    if areas:
        out.append(f'        <mxCell id="{REGIONS_LAYER_ID}" value="{REGIONS_LAYER}" parent="0" />')
    from . import controls as controls_mod
    for spec in controls_mod.specs(cfg):
        if m.overlay(spec.kind):
            out.append(f'        <mxCell id="{spec.layer_id}" value="{_esc(spec.layer)}" '
                       f'parent="0" visible="0" />')
    for sc in m.scenarios:
        out.append(f'        <mxCell id="lyr-{_esc(sc.key)}" '
                   f'value="{_esc(sc.key + " " + (sc.name or ""))}" parent="0" visible="0" />')
    boundary_height = 0
    # A composite structure's scenario steps may start or end at a boundary port; overlay
    # arrows then attach to the port's square, and badges sit at absolute positions.
    port_cell, badge_at = {}, dict(pos)
    if composite:
        badge_at = {n: (240 + x, 50 + y) for n, (x, y) in pos.items()}
        rows = max(1, (len(m.nodes) + 2) // 3)
        ports = m.attrs.get("boundary_ports", [])
        side_count = max((sum(p["direction"] == side for p in ports)
                          for side in ("provided", "required")), default=0)
        boundary_height = max(rows * 120 + 70, 60 + side_count * BOUNDARY_PORT_STEP)
        out.append(f'        <object id="{COMPOSITE_ID}" label="{_esc(m.name)}" composite_boundary="1">')
        out.append(f'          <mxCell style="{COMPOSITE_STYLE}" vertex="1" parent="1">')
        out.append(f'            <mxGeometry x="240" y="50" width="880" height="{boundary_height}" as="geometry" />')
        out.append("          </mxCell>")
        out.append("        </object>")
        sides = {"provided": 0, "required": 0}
        for port in ports:
            direction = port["direction"]
            if direction not in sides:
                raise ValueError(f"boundary port {port['id']} has invalid direction: {direction}")
            y = 52 + sides[direction] * BOUNDARY_PORT_STEP
            sides[direction] += 1
            x = -BOUNDARY_PORT_W // 2 if direction == "provided" else 880 - BOUNDARY_PORT_W // 2
            label = boundary_port_number(port["id"])
            port_cell[port["id"]] = f'boundary-port-{port["id"]}'
            badge_at.setdefault(port["id"], (240 + x, 50 + y))
            out.append(f'        <object id="boundary-port-{_esc(port["id"])}" '
                       f'label="{_esc(label)}" boundary_port="{_esc(port["id"])}" direction="{direction}">')
            out.append(f'          <mxCell style="{boundary_port_style(direction)}" vertex="1" parent="{COMPOSITE_ID}">')
            out.append(f'            <mxGeometry x="{x}" y="{y}" width="{BOUNDARY_PORT_W}" '
                       f'height="{BOUNDARY_PORT_H}" as="geometry" />')
            out.append("          </mxCell>")
            out.append("        </object>")
            label_x, label_y = port_label_geometry(port_side(direction))
            out.append(f'        <object id="boundary-port-label-{_esc(port["id"])}" '
                       f'label="{_esc(boundary_port_label(port))}" boundary_port_label="{_esc(port["id"])}">')
            out.append(f'          <mxCell style="{boundary_port_label_style(direction)}" vertex="1" '
                       f'parent="boundary-port-{_esc(port["id"])}">')
            out.append(f'            <mxGeometry x="{label_x}" y="{label_y}" width="{BOUNDARY_PORT_LABEL_W}" '
                       f'height="{BOUNDARY_PORT_LABEL_H}" as="geometry" />')
            out.append("          </mxCell>")
            out.append("        </object>")

    node_style = style_value(style, "node")
    badge_style = style.get("badge", "ellipse;whiteSpace=wrap;html=1;fillColor=#C25B54;"
                                     "strokeColor=none;fontColor=#FFFFFF;fontSize=14;fontStyle=1;")
    flow_style = style.get("flow", "edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;dashed=1;"
                                   "strokeWidth=2;strokeColor=#C25B54;fontColor=#C25B54;fontSize=14;")
    uses_style = style.get("flow_uses", FLOW_USES_STYLE)

    # Structure. id and the identifier attribute are set to the same value on purpose:
    # a copy-pasted shape keeps the attribute and gets a random id, which is how
    # accidental duplication becomes detectable.
    levels = None
    try:
        from .validate import catalogue_levels
        levels = catalogue_levels(cfg)
    except Exception:
        levels = {}
    for n in m.nodes:
        x, y = pos.get(n.id, (MARGIN, MARGIN))
        extra = "".join(f' {k}="{_esc(v)}"' for k, v in sorted(n.attrs.items())
                        if k not in ("mxcell_id", "id_attr", "description") and isinstance(v, str)
                        and XML_NAME_RE.match(k))
        grp = f' {cfg.group_attr}="{_esc(n.group)}"' if n.group else ""
        kind = f' {cfg.kind_attr}="{_esc(n.kind)}"' if n.kind else ""
        label = composite_part_label(n) if composite else node_label(n, cfg)
        lk = link_attrs(cfg, n.id, os.path.dirname(os.path.abspath(path)))
        linked = "".join(f' {k}="{_esc(v)}"' for k, v in lk.items())
        out.append(f'        <object id="{_esc(cfg.cell_id_for(n.id))}" label="{_esc(label)}" '
                   f'{cfg.attr_for(n.id)}="{_esc(n.id)}"{grp}{kind}{extra}{linked}>')
        shape_style = PART_STYLE if composite else box_style(n, cfg, {"node": node_style, **style}, levels)[0]
        parent = COMPOSITE_ID if composite else "1"
        out.append(f'          <mxCell style="{_esc(shape_style)}" '
                   f'vertex="1" parent="{parent}">')
        out.append(f'            <mxGeometry x="{x}" y="{y}" width="{NODE_W}" '
                   f'height="{PART_H if composite else NODE_H}" as="geometry" />')
        out.append("          </mxCell>")
        out.append("        </object>")

    # A connection's ports, on ordinary boxes: one square per (box, port), on the side
    # facing what it joins. A line through a port attaches to its square.
    end_cell = {}
    if not composite:
        wanted = box_ports_wanted(m, cfg)
        centre = {n.id: (pos.get(n.id, (MARGIN, MARGIN))[0] + NODE_W / 2,
                         pos.get(n.id, (MARGIN, MARGIN))[1] + NODE_H / 2) for n in m.nodes}
        per_box = {}
        for (box, port), w in wanted.items():
            per_box.setdefault(box, {})[port] = [centre[p] for p in w["peers"] if p in centre] or [centre.get(box, (0, 0))]
        for box, towards in per_box.items():
            if box not in centre:
                continue
            x0, y0 = pos.get(box, (MARGIN, MARGIN))
            places = box_port_sides((x0, y0, NODE_W, NODE_H), towards)
            box_cell = cfg.cell_id_for(box)
            for port, (px, py) in places.items():
                cid = box_port_cell_id(box_cell, port)
                end_cell[(box, port)] = cid
                out += box_port_xml(cid, box_cell, port, wanted[(box, port)]["direction"], px, py, style)

    for i, e in enumerate(m.edges):
        eid = e.id or f"e{i + 1}"
        attr = f' {cfg.edge_id_attr}="{_esc(e.id)}"' if e.id else ""
        attr += "".join(f' {k}="{_esc(v)}"' for k, v in (("source_port", e.source_port),
                                                         ("target_port", e.target_port)) if v)
        out.append(f'        <object id="{_esc(eid)}" label="{_esc(e.label)}"{attr}>')
        es = composite_edge_style(e) if composite else edge_style(e, style)
        src = (end_cell.get((e.source, e.source_port)) if e.source_port else None) \
            or port_cell.get(e.source) or cfg.cell_id_for(e.source)
        tgt = (end_cell.get((e.target, e.target_port)) if e.target_port else None) \
            or port_cell.get(e.target) or cfg.cell_id_for(e.target)
        out.append(f'          <mxCell style="{_esc(es)}" edge="1" parent="1" '
                   f'source="{_esc(src)}" target="{_esc(tgt)}">')
        out.append('            <mxGeometry relative="1" as="geometry" />')
        out.append("          </mxCell>")
        out.append("        </object>")
        if composite:
            out += port_cells(eid, e, style)

    # Overlays. Arrows point at the real structure shapes, so the overlay is part of
    # the graph rather than a picture laid on top of it.
    for sc in m.scenarios:
        lyr = f"lyr-{sc.key}"
        # Several steps commonly act from the same node. Badges must fan out along its
        # top edge, or the later ones sit exactly on the earlier ones and the reader
        # sees one step where there are four.
        used_on = {}
        for st in sc.steps:
            if st.actor and st.actor in badge_at:
                bx, by = badge_at[st.actor]
                k = used_on.get(st.actor, 0)
                used_on[st.actor] = k + 1
                x = bx - BADGE // 2 + k * (BADGE + 6)
                out.append(f'        <object id="{_esc(sc.key)}-badge-{st.step}" '
                           f'label="{st.step}" scenario="{_esc(sc.key)}" step="{st.step}">')
                out.append(f'          <mxCell style="{badge_style}" vertex="1" parent="{lyr}">')
                out.append(f'            <mxGeometry x="{x}" y="{by - BADGE // 2}" '
                           f'width="{BADGE}" height="{BADGE}" as="geometry" />')
                out.append("          </mxCell>")
                out.append("        </object>")
            if st.actor and st.target:
                eid = f' {cfg.edge_id_attr}="{_esc(st.edge)}"' if st.edge else ""
                uses = f' uses="{_esc(st.uses)}"' if st.uses else ""
                label = uses_label(st.step, st.uses) if st.uses else str(st.step)
                out.append(f'        <object id="{_esc(sc.key)}-flow-{st.step}" '
                           f'label="{_esc(label)}" scenario="{_esc(sc.key)}" '
                           f'step="{st.step}"{eid}{uses} from="{_esc(st.actor)}" '
                           f'to="{_esc(st.target)}">')
                out.append(f'          <mxCell style="{uses_style if st.uses else flow_style}" '
                           f'edge="1" parent="{lyr}" '
                           f'source="{_esc(port_cell.get(st.actor) or cfg.cell_id_for(st.actor))}" '
                           f'target="{_esc(port_cell.get(st.target) or cfg.cell_id_for(st.target))}">')
                out.append('            <mxGeometry relative="1" as="geometry" />')
                out.append("          </mxCell>")
                out.append("        </object>")

    region_style = style.get("region", REGION_STYLE)
    for a in areas:
        out.append(f'        <object id="{_esc(region_cell_id(a["participant"]))}" '
                   f'label="{_esc(a["label"])}" participant="{_esc(a["participant"])}">')
        out.append(f'          <mxCell style="{region_style}" vertex="1" parent="{REGIONS_LAYER_ID}">')
        out.append(f'            <mxGeometry x="{a["x"]}" y="{a["y"]}" width="{a["w"]}" '
                   f'height="{a["h"]}" as="geometry" />')
        out.append("          </mxCell>")
        out.append("        </object>")

    if composite:
        boxes = {n: (240 + x, 50 + y, NODE_W, PART_H) for n, (x, y) in pos.items()}
        for pid, (x, y) in badge_at.items():
            if pid not in boxes:
                boxes[pid] = (x, y, BOUNDARY_PORT_W, BOUNDARY_PORT_H)
    else:
        boxes = {n: (x, y, NODE_W, NODE_H) for n, (x, y) in pos.items()}
    ends = {e.id: (e.source, e.target) for e in m.edges if e.id}
    page_dir = os.path.dirname(os.path.abspath(path))
    for spec in controls_mod.specs(cfg):
        items = m.overlay(spec.kind)
        if not items:
            continue
        pairs = [(c.id, a) for c in items for a in (c.applies or [""])]
        names = {c.id: c.name for c in items}
        statuses = {c.id: c.attrs.get("status", "") for c in items}
        extras = {c.id: badge_extra(spec, c) for c in items}
        sides = {p["id"]: port_side(p["direction"]) for p in m.attrs.get("boundary_ports", [])}
        for p in controls_mod.placements(pairs, boxes, ends, lane=controls_mod.lane(spec), sides=sides,
                                         label_of=spec.display):
            out.append("        " + badge_xml(cfg, p, names.get(p["control"], ""), page_dir, spec,
                                              statuses.get(p["control"], ""),
                                              extras.get(p["control"])))

    # The key, one row under everything drawn, regions included.
    spans = ([(240, 50 + boundary_height)] if composite else
             [(x, y + NODE_H) for x, y in pos.values()] + [(a["x"], a["y"] + a["h"]) for a in areas])
    if spans and not composite:
        left = min(s[0] for s in spans)
        bottom = max(s[1] for s in spans) + KEY_GAP
        out += key_xml(key_cells(m, cfg, left, bottom, {"node": node_style, **style}, levels,
                                 regions=bool(areas)))
    elif composite:
        out += key_xml(composite_key_cells(m, cfg, 240, composite_key_top(50 + boundary_height)))

    out.append("      </root>")
    out.append("    </mxGraphModel>")
    out.append("  </diagram>")
    out.append("</mxfile>")
    from . import palette as palette_mod
    text = palette_mod.apply("\n".join(out) + "\n", getattr(cfg, "palette", None))
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def layer_names(path) -> list:
    """Layer names of the first page, in document order. The index is what -l takes."""
    for _i, _pid, _pname, page in iter_pages(path):
        cells = _parse_page(page)
        return [(_strip_html(c.label) or c.id) for c in _layers(cells)]
    return []
