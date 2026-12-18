# SPDX-License-Identifier: Apache-2.0
"""Markdown adapter: read a Model out of GFM tables, and write those tables back.

The document is the source of truth, so this is the primary adapter. The contract is
declared in config as section headings and column names, which keeps the parser honest:
it reads what the project says it wrote, rather than guessing.

HTML comments are stripped before parsing. Template guidance and example rows live in
comments, and treating them as content is how a template ends up in a model.
"""
from __future__ import annotations

import re

from .schema import Model, Node, Edge, Group, Scenario, Step, Control

COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
FENCE_RE = re.compile(r"^(```|~~~)")
ROW_RE = re.compile(r"^\s*\|(.+)\|\s*$")
SEP_RE = re.compile(r"^\s*\|[\s:|-]+\|\s*$")
LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def _clean(md: str) -> str:
    return COMMENT_RE.sub("", md)


def _cells(line: str) -> list:
    inner = ROW_RE.match(line).group(1)
    return [LINK_RE.sub(r"\1", c).strip().strip("`").strip() for c in inner.split("|")]


def sections(md: str) -> list:
    """(level, title, body) for every heading, ignoring headings inside code fences."""
    lines, out, fenced = md.split("\n"), [], False
    cur = None
    for ln in lines:
        if FENCE_RE.match(ln):
            fenced = not fenced
        h = None if fenced else re.match(r"^(#{1,6})\s+(.*)$", ln)
        if h:
            if cur:
                out.append(cur)
            cur = [len(h.group(1)), h.group(2).strip(), []]
        elif cur:
            cur[2].append(ln)
    if cur:
        out.append(cur)
    return [(lv, t, "\n".join(b)) for lv, t, b in out]


def tables(body: str) -> list:
    """Every GFM table in a block, as a list of dicts keyed by header text."""
    out, rows, header = [], [], None
    for ln in body.split("\n"):
        if ROW_RE.match(ln):
            if SEP_RE.match(ln):
                continue
            c = _cells(ln)
            if header is None:
                header = c
            else:
                rows.append(dict(zip(header, c)))
        else:
            if header and rows:
                out.append(rows)
            header, rows = None, []
    if header and rows:
        out.append(rows)
    return out


def _names(col) -> list:
    """A bound column's header names: `Connection|Interface` is either, first preferred."""
    return [c.strip() for c in str(col or "").split("|") if c.strip()]


def _head(col) -> str:
    """The header `emit` writes for a bound column: its first name."""
    names = _names(col)
    return names[0] if names else ""


def _get(row: dict, col: str) -> str:
    low = {k.lower(): v for k, v in row.items()}
    for c in _names(col):
        if c in row:
            return row[c]
        if c.lower() in low:
            return low[c.lower()]
    return ""


def _ident(text: str, spec, cfg=None) -> str:
    """The identifier in a cell: the configured pattern if there is one, else the
    first token. `ABB-906 Identity Provider` yields `ABB-906` either way.

    A local identifier is accepted alongside the table's own pattern when it leads the
    cell, so `01 Prototype, realising ABB-909` yields `01`; otherwise the leftmost match of the
    table's pattern wins.
    """
    text = (text or "").strip()
    local = cfg.local_re if cfg is not None else None
    if local:
        m = local.search(text)
        if m:
            return m.group(0).strip()
    rx = spec.id_re
    if rx:
        m = rx.search(text)
        return m.group(0) if m else ""
    return text.split()[0] if text else ""


def _unmatched(m, section, text):
    """Record a cell that held something no identifier rule matched.

    Dropping the row silently was the old behaviour, and it is the worst available: a
    table written with the wrong prefix produced an empty model and no finding.
    """
    m.attrs.setdefault("unmatched", []).append({"section": section, "text": text})


def front_matter(raw: str):
    """(meta, body). Flat `key: value` pairs, plus one level of nested mapping.

    Enough for `model:` with `diagram:` beneath it, without a YAML dependency. Lists and
    deeper nesting are carried as their raw text rather than guessed at.
    """
    fm = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", raw, re.S)
    if not fm:
        return {}, raw
    meta, parent = {}, None
    for ln in fm.group(1).splitlines():
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        indented = ln[:1] in (" ", "\t")
        if ":" not in ln:
            continue
        k, v = ln.split(":", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if not indented:
            if v:
                meta[k], parent = v, None
            else:
                meta[k], parent = {}, k
        elif parent is not None and isinstance(meta.get(parent), dict) and not k.startswith("-"):
            meta[parent][k] = v
    return meta, raw[fm.end():]


def read_meta(path) -> dict:
    """Front matter only, for callers that need to know what a document declares."""
    with open(path, encoding="utf-8-sig") as fh:
        return front_matter(fh.read())[0]


def _label(text: str, ident: str) -> str:
    t = (text or "").strip()
    return t[len(ident):].strip(" :-") if ident and t.startswith(ident) else t


def read(path, cfg) -> Model:
    with open(path, encoding="utf-8-sig") as fh:
        meta, raw = front_matter(fh.read())
    body = _clean(raw)

    m = Model(source=str(path), name=str(meta.get("title", "")),
              version=str(meta.get("version", "")))
    if isinstance(meta.get("model"), dict):
        m.attrs["model"] = meta["model"]
    secs = sections(body)
    groups = {}
    # Internal Connections are optional, and belong only inside the parts section (Internals or Composition):
    # each one found is recorded with where it sits, for the internal_connections rule.
    parts_sections = {spec.section.strip().lower() for spec in cfg.tables if spec.entity == "node"}
    found = []
    for i, (lv, title, _b) in enumerate(secs):
        if title.strip().lower() != "internal connections":
            continue
        parent = next((t for plv, t, _ in reversed(secs[:i]) if plv < lv), "")
        found.append({"level": lv, "parent": parent.strip(),
                      "in_parts": parent.strip().lower() in parts_sections})
    if found:
        m.attrs["internal_connections"] = found

    for spec in cfg.tables:
        for lv, title, sbody in secs:
            if title.strip().lower() != spec.section.strip().lower():
                continue
            for rows in tables(sbody):
                for row in rows:
                    if spec.entity == "node":
                        raw_id = _get(row, spec.columns.get("id", "id"))
                        nid = _ident(raw_id, spec, cfg)
                        if not nid:
                            if raw_id.strip():
                                _unmatched(m, spec.section, raw_id.strip())
                            continue
                        lab = _get(row, spec.columns.get("label", spec.columns.get("id", "id")))
                        # The group is a free label, not an identifier, so the id
                        # pattern must not be applied to it.
                        grp = (_get(row, spec.columns["group"]).strip()
                               if spec.columns.get("group") else "")
                        if grp:
                            groups.setdefault(grp, Group(id=grp, label=grp))
                        attrs = _rest(row, spec)
                        if m.attrs.get("model", {}).get("kind") == "composite-structure":
                            attrs["description"] = _get(row, spec.columns.get("description", "Description"))
                        m.nodes.append(Node(
                            id=nid, label=_label(lab, nid), group=grp,
                            kind=_get(row, spec.columns.get("kind", "")),
                            attrs=attrs,
                        ))
                    else:
                        cells = {r: _get(row, spec.columns.get(r, "id" if r == "id" else ""))
                                 for r in ("id", "source", "target")}
                        got = {r: _ident(v, spec, cfg) for r, v in cells.items()}
                        eid, src, tgt = got["id"], got["source"], got["target"]
                        if not (src or tgt or eid):
                            continue
                        for r in ("source", "target"):
                            if cells[r].strip() and not got[r]:
                                _unmatched(m, spec.section, cells[r].strip())
                        ports = {r: _port(_get(row, spec.column(r)))
                                 for r in ("source_port", "target_port")}
                        m.edges.append(Edge(
                            id=eid, source=src, target=tgt,
                            label=_get(row, spec.columns.get("label", "")),
                            kind=_get(row, spec.columns.get("kind", "")),
                            source_port=ports["source_port"], target_port=ports["target_port"],
                            attrs=_rest(row, spec),
                        ))

    m.groups = [groups[k] for k in sorted(groups)]
    m.scenarios = _read_scenarios(secs, cfg)
    if m.attrs.get("model", {}).get("kind") == "composite-structure":
        ports = []
        for _lv, title, body in secs:
            if title.strip().lower() in ("ports", "integration points"):
                for rows in tables(body):
                    for row in rows:
                        ident = _get(row, "Integration point|Port").strip()
                        if ident:
                            direction = _get(row, "Direction").strip()
                            # Shown to readers as offered and needed; the diagram keeps provided and required.
                            direction = {"offered": "provided", "needed": "required"}.get(direction.lower(), direction)
                            ports.append({"id": ident, "direction": direction,
                                          "name": (_get(row, "Name").strip()
                                                   or _get(row, "Protocol").strip())})
        m.attrs["boundary_ports"] = ports
        # Internal connections: From and To name a part (`01`) or a boundary port (`P01`),
        # and the arrow points in the direction of flow.
        for _lv, title, body in secs:
            if title.strip().lower() == "internal connections":
                for rows in tables(body):
                    for row in rows:
                        ident = _first_token(_get(row, "Connection"))
                        if not ident:
                            continue
                        m.edges.append(Edge(
                            id=ident, source=_first_token(_get(row, "From")),
                            target=_first_token(_get(row, "To")),
                            label=_get(row, "Label").strip(), kind=_get(row, "Kind").strip()))
    # Controls and risks name parts, connections and, in a composite structure, its
    # boundary ports; a feature, lifecycle or prose names nothing drawn, so system-wide.
    ports = {p["id"] for p in m.attrs.get("boundary_ports", [])}
    m.controls = _read_controls(secs, cfg, m, cfg.controls, ports)
    m.risks = _read_controls(secs, cfg, m, cfg.risks, ports)
    m.delivery = _read_controls(secs, cfg, m, cfg.delivery, ports)
    mapping = _read_mapping(secs, cfg)
    if mapping:
        m.attrs["mapping"] = mapping
    return m


def _read_mapping(secs, cfg) -> list:
    """Rows of the mapping table, as {local, maps_to, relationship, text}.

    `maps_to` is the first identifier in the cell, catalogue or not, so a row can say
    `ABB-909 RAG Pipeline` and the name rides along as prose.
    """
    spec = cfg.mapping
    cols = spec.columns
    out = []
    for _lv, title, body in secs:
        if title.strip().lower() != spec.section.strip().lower():
            continue
        for rows in tables(body):
            for row in rows:
                local = _first_token(_get(row, cols["id"]))
                if not local:
                    continue
                target = _get(row, cols["maps_to"]).strip()
                out.append({
                    "local": local,
                    "maps_to": _first_token(target) if target and target.lower() not in
                               ("-", "none", "n/a", "gap") else "",
                    "relationship": _get(row, cols["relationship"]).strip().lower(),
                    "text": target,
                })
    return out


TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]*")
SEGMENT_RE = re.compile(r"[,;/]|\band\b|\bor\b", re.I)


def control_id(text: str, spec) -> str:
    """The control id leading a Control cell, local or catalogued, or ""."""
    for rx in (spec.local_re, spec.id_re):
        if rx is not None:
            mm = rx.match(text or "")
            if mm:
                return mm.group(0).strip()
    return ""


def applies_to(text: str, m, cfg, extra=None) -> list:
    """The boxes and lines an applies-to cell names, in order, among any prose.

    A catalogued id counts wherever it appears, so `Kong gateway (SBB-018.2)` names
    SBB-018.2. A local node id is a plain number in most bindings, so it counts only where
    it leads a comma- or semicolon-separated part of the cell, never inside prose such as
    `OAuth 2.0`. `extra` adds ids that count wherever they appear, such as a composite
    structure's boundary ports.
    """
    nodes, edges = m.node_ids(), m.edge_ids() | set(extra or ())
    text = text or ""
    found = []                                   # (position, id)

    def take(pos, tok):
        tok = tok.rstrip(".,;:)")
        if tok and (tok in nodes or tok in edges):
            found.append((pos, tok))

    for mm in TOKEN_RE.finditer(text):
        if not cfg.is_local(mm.group(0).rstrip(".,;:)")):
            take(mm.start(), mm.group(0))
    if cfg.has_local:
        pos = 0
        for part in SEGMENT_RE.split(text):
            at = text.find(part, pos)
            pos = at + len(part) if at >= 0 else pos
            lead = re.match(r"[\s(`*_]*", part).end()
            first = TOKEN_RE.match(part, lead)
            if first and cfg.is_local(first.group(0).rstrip(".,;:)")):
                take((at if at >= 0 else 0) + lead, first.group(0))
    out = []
    for _pos, tok in sorted(found):
        if tok not in out:
            out.append(tok)
    return out


def _read_controls(secs, cfg, m, spec=None, extra=None) -> list:
    """Rows of the controls-and-guardrails tables, or of the risks tables, as Controls.

    A table is read only when at least one of its rows leads its id cell with an id,
    so an unnumbered table is left alone rather than reported row by row. Within
    a table that is read, a row with no id is recorded for `<kind>_unmatched`. A control's
    Mitigates cell names the risks it mitigates; a risk's Source cell is kept as text.
    """
    spec = spec or cfg.controls
    if not spec.section:
        return []
    cols = spec.columns
    out = []
    for _lv, title, body in secs:
        if title.strip().lower() != spec.section.strip().lower():
            continue
        for rows in tables(body):
            ids = [control_id(_get(row, cols["id"]), spec) for row in rows]
            if not any(ids):
                continue
            for row, cid in zip(rows, ids):
                cell = _get(row, cols["id"]).strip()
                if not cid:
                    if cell:
                        m.attrs.setdefault(f"{spec.kind}s_unmatched", []).append(cell)
                    continue
                name_cell = _get(row, cols.get("name", cols["id"]))
                attrs = {"applies_text": _get(row, cols.get("applies", ""))}
                for key in ("source", "capability", "period"):
                    if cols.get(key):
                        attrs[key] = re.sub(r"[*`]", "", _get(row, cols[key])).strip() \
                            if key != "source" else _get(row, cols[key]).strip()
                if cols.get("status"):
                    attrs["status"] = re.sub(r"[*`]", "", _get(row, cols["status"])).strip()
                if cols.get("controls") and spec.kind == "risk":
                    text = _get(row, cols["controls"])
                    if text.strip():
                        attrs["controls_text"] = text.strip()
                    attrs["controls"] = cfg.controls.ids_in(text)
                mitigates = []
                if cols.get("mitigates"):
                    text = _get(row, cols["mitigates"])
                    attrs["mitigates_text"] = text.strip()
                    mitigates = cfg.risks.ids_in(text)
                out.append(Control(
                    id=cid, name=_label(name_cell, cid),
                    applies=applies_to(_get(row, cols.get("applies", "")), m, cfg, extra),
                    mitigates=mitigates, attrs=attrs,
                ))
    return out


def _attr_key(header: str) -> str:
    """A spare column header becomes an attribute key, and draw.io writes keys as XML
    attribute names, so "Role in this architecture" has to become role_in_this_architecture."""
    k = re.sub(r"[^A-Za-z0-9]+", "_", str(header or "")).strip("_").lower()
    return k if k and not k[0].isdigit() else f"x_{k}" if k else ""


def _rest(row: dict, spec) -> dict:
    used = {n.lower() for v in spec.columns.values() for n in _names(v)}
    if spec.entity == "edge":
        used |= {n.lower() for r in ("source_port", "target_port") for n in _names(spec.column(r))}
    out = {}
    for k, v in row.items():
        if k.lower() in used or not v:
            continue
        key = _attr_key(k)
        if key:
            out[key] = v
    return out


def _port(text: str) -> str:
    """A port cell's identifier: its first token, so `I3 token exchange` yields `I3`."""
    t = re.sub(r"[`*_]", "", (text or "")).strip()
    return t.split()[0] if t and t not in ("-", "—") else ""


def _read_scenarios(secs, cfg) -> list:
    spec = cfg.scenarios
    rx = re.compile(spec.heading_pattern)
    out, inside, depth = [], False, 0
    for lv, title, body in secs:
        if title.strip().lower() == spec.section.strip().lower():
            inside, depth = True, lv
            continue
        if inside and lv <= depth:
            inside = False
        if not inside:
            continue
        mm = rx.match(title.strip())
        if not mm:
            continue
        sc = Scenario(key=mm.group(1), name=(mm.group(2) or "").strip(),
                      **_start_finish(body))
        for rows in tables(body):
            for row in rows:
                try:
                    n = int(re.sub(r"\D", "", _get(row, spec.columns["step"])) or 0)
                except ValueError:
                    n = 0
                if not n:
                    continue
                parsed = (parse_uses(_get(row, spec.columns.get("uses", "")), cfg)
                          if spec.columns.get("uses") else ("", "", "", "", "", []))
                st = Step(
                    step=n,
                    actor=_first_token(_get(row, spec.columns["actor"])),
                    action=_get(row, spec.columns["action"]),
                    edge=_first_token(_get(row, spec.columns.get("edge", ""))),
                    target=_first_token(_get(row, spec.columns.get("target", ""))),
                    uses=parsed[0],
                    binding=dict(parsed[5]),
                )
                # A box bound twice on one side cannot be held in the mapping; keep the
                # evidence so validation can name it.
                for side, ids in (("participant", [a for a, _ in parsed[5]]),
                                  ("composite", [b for _, b in parsed[5]])):
                    twice = sorted({i for i in ids if ids.count(i) > 1})
                    if twice:
                        st.attrs.setdefault("binding_repeats", {})[side] = twice
                sc.steps.append(st)
        sc.steps.sort(key=lambda s: s.step)
        if sc.steps:
            out.append(sc)
    return out


TBD_RE = re.compile(r"^TBD\b[\s:.-]*(.*)$", re.I)
# A box id inside a binding: a catalogue id such as ABB-011, SBB-011.1 or ent:SBB-011, or a local one.
BIND_ID = r"[A-Za-z0-9][A-Za-z0-9._:-]*"
BIND_GROUP_RE = re.compile(r"^\s*\(([^()]*=[^()]*)\)")
BIND_PAIR_RE = re.compile(r"^\s*(" + BIND_ID + r")\s*=\s*(" + BIND_ID + r")\s*$")


def _binding(group: str):
    """`02=ABB-011, 04=ABB-024` as [(participant box, composite box)], or None if any
    part is not an `id=id` pair."""
    pairs = []
    for part in group.split(","):
        m = BIND_PAIR_RE.match(part)
        if not m:
            return None
        pairs.append((m.group(1), m.group(2)))
    return pairs


def parse_uses(text: str, cfg) -> tuple:
    """A Uses cell as (normalised value, kind, pattern id, scenario key, name, binding).

    `PAT-905 S1 payment capture` is ("PAT-905 S1", "ref", "PAT-905", "S1", "", []):
    trailing text is prose and dropped. A parenthesised group of `id=id` pairs directly
    after the key is the role binding, participating box to composite box:
    `PAT-005 S1 (02=ABB-011, 04=ABB-024)` gives [("02", "ABB-011"), ("04", "ABB-024")].
    `TBD fraud scoring` is ("TBD fraud scoring", "tbd", "", "", "fraud scoring", []). An
    empty cell is ("", "", ...). Anything else keeps its text and is "invalid", so
    validation can name it rather than the row being read as no participation: that
    includes a group after the key that holds `=` but is not all `id=id` pairs, and a
    TBD carrying a binding, since an open participating pattern has no boxes to bind.
    """
    t = re.sub(r"\s+", " ", (text or "").strip().strip("`").strip())
    if not t or t in ("-", "\u2013", "\u2014"):
        return "", "", "", "", "", []
    m = TBD_RE.match(t)
    if m:
        name = m.group(1).strip()
        if re.search(r"\([^()]*=[^()]*\)", name):
            return t, "invalid", "", "", "", []
        return (f"TBD {name}".strip(), "tbd", "", "", name, [])
    pid = getattr(cfg, "pattern_id", "") or r"[A-Z]{2,5}-[0-9]{3}"
    m = re.match(r"^(" + pid + r")(?![A-Za-z0-9])[\s:,-]*([A-Za-z0-9_]+)?", t)
    if m and m.group(2):
        pairs = []
        g = BIND_GROUP_RE.match(t[m.end():])
        if g:
            pairs = _binding(g.group(1))
            if pairs is None:
                return t, "invalid", "", "", "", []
        return f"{m.group(1)} {m.group(2)}", "ref", m.group(1), m.group(2), "", pairs
    return t, "invalid", "", "", "", []


START_FINISH_RE = re.compile(r"^\s*(?:[*_]{0,2})(Start|Finish)(?:[*_]{0,2})\s*:\s*(?:[*_]{0,2})\s*(\S.*)$",
                             re.I)


def _start_finish(body: str) -> dict:
    """`Start: <box>` and `Finish: <box>` lines under a scenario heading, before its steps
    table, as {"start": id, "finish": id}. The box is its id, optionally followed by its
    name, as a step's Actor is written."""
    out = {}
    for ln in body.split("\n"):
        if ROW_RE.match(ln):
            break
        m = START_FINISH_RE.match(ln)
        if m:
            key = m.group(1).lower()
            val = LINK_RE.sub(r"\1", m.group(2)).strip().strip("`*_ ")
            out.setdefault(key, _first_token(val).strip("`*_"))
    return out


def _first_token(s: str) -> str:
    s = (s or "").strip()
    return s.split()[0] if s else ""


# ------------------------------------------------------------------------ writing

def write(m: Model, path, cfg) -> None:
    """Emit the model as Markdown tables, using the configured contract."""
    parts = [f"# {m.name or 'Model'}", ""]
    for spec in cfg.tables:
        if spec.entity == "node" and m.nodes:
            cols = [spec.columns.get("id", "Node"), spec.columns.get("label", "Label")]
            if spec.columns.get("group"):
                cols.append(spec.columns["group"])
            parts += [f"## {spec.section}", "", _row(cols), _sep(cols)]
            for n in m.nodes:
                vals = [f"{n.id} {n.label}".strip(), n.label]
                if spec.columns.get("group"):
                    vals.append(n.group)
                parts.append(_row(vals[:len(cols)]))
            parts.append("")
            break
    for spec in cfg.tables:
        if spec.entity == "edge" and m.edges:
            heads = {"id": spec.columns.get("id", "Edge"), "source": spec.columns.get("source", "From"),
                     "target": spec.columns.get("target", "To"),
                     "label": spec.columns.get("label", "Purpose"),
                     "source_port": spec.column("source_port"),
                     "target_port": spec.column("target_port")}
            order = list(spec.order or ["id", "source", "target", "label"])
            if any(e.source_port or e.target_port for e in m.edges):
                # Each port follows the box it belongs to.
                for role, box in (("source_port", "source"), ("target_port", "target")):
                    if role not in order:
                        order.insert(order.index(box) + 1 if box in order else len(order), role)
            cols = [_head(heads[r]) for r in order]
            parts += [f"## {spec.section}", "", _row(cols), _sep(cols)]
            for e in m.edges:
                vals = {"id": e.id, "source": e.source, "target": e.target, "label": e.label,
                        "source_port": e.source_port, "target_port": e.target_port}
                parts.append(_row([vals[r] for r in order]))
            parts.append("")
            break
    if m.scenarios:
        sc_cols = [_head(cfg.scenarios.columns["step"]), _head(cfg.scenarios.columns["actor"]),
                   _head(cfg.scenarios.columns["action"]),
                   _head(cfg.scenarios.columns.get("edge", "Edge"))]
        composed = any(st.uses for sc in m.scenarios for st in sc.steps)
        if composed:
            sc_cols += [_head(cfg.scenarios.columns.get("target")) or "Target",
                        _head(cfg.scenarios.columns.get("uses")) or "Uses"]
        parts += [f"## {cfg.scenarios.section}", ""]
        for sc in m.scenarios:
            parts += [f"### {sc.key} {sc.name}".rstrip(), ""]
            parts += [f"{k.capitalize()}: {v}" for k, v in (("start", sc.start),
                                                             ("finish", sc.finish)) if v]
            if sc.start or sc.finish:
                parts.append("")
            parts += [_row(sc_cols), _sep(sc_cols)]
            for st in sc.steps:
                vals = [str(st.step), st.actor, st.action, st.edge]
                if composed:
                    bound = ", ".join(f"{a}={b}" for a, b in (st.binding or {}).items())
                    vals += [st.target, f"{st.uses} ({bound})" if bound else st.uses]
                parts.append(_row(vals))
            parts.append("")
    has_risks = bool(m.risks)
    if m.risks:
        rc = cfg.risks.columns
        idh, nameh = _head(rc["id"]), _head(rc.get("name")) or _head(rc["id"])
        ctl = bool(rc.get("controls")) and any("controls" in c.attrs for c in m.risks)
        cols = ([idh] + ([nameh] if nameh != idh else []) + [_head(rc.get("applies")) or "Arises at"]
                + ([_head(rc["source"])] if rc.get("source") else [])
                + ([_head(rc["controls"])] if ctl else []))
        parts += [f"## {cfg.risks.section}", "", _row(cols), _sep(cols)]
        for c in m.risks:
            first = [c.id, c.name] if nameh != idh else [f"{c.id} {c.name}".strip()]
            parts.append(_row(first + [", ".join(c.applies)]
                              + ([c.attrs.get("source", "")] if rc.get("source") else [])
                              + ([", ".join(c.attrs.get("controls", []))] if ctl else [])))
        parts.append("")
    if m.controls:
        cc = cfg.controls.columns
        idh, nameh = _head(cc["id"]), _head(cc.get("name")) or _head(cc["id"])
        cols = [idh] + ([nameh] if nameh != idh else []) + [_head(cc.get("applies")) or "Applies To"]
        mit = has_risks and cc.get("mitigates")
        if mit:
            cols.append(_head(cc["mitigates"]))
        parts += [f"## {cfg.controls.section}", "", _row(cols), _sep(cols)]
        for c in m.controls:
            first = [c.id, c.name] if nameh != idh else [f"{c.id} {c.name}".strip()]
            parts.append(_row(first + [", ".join(c.applies)] + ([", ".join(c.mitigates)] if mit else [])))
        parts.append("")
    if m.delivery:
        dc = cfg.delivery.columns
        idh, nameh = _head(dc["id"]), _head(dc.get("name")) or _head(dc["id"])
        extra = [k for k in ("capability", "period") if dc.get(k)
                 and any(c.attrs.get(k) for c in m.delivery)]
        moves = bool(dc.get("applies")) and any(c.applies for c in m.delivery)
        cols = ([idh] + [_head(dc[k]) for k in extra[:1]] + ([nameh] if nameh != idh else [])
                + ([_head(dc["applies"])] if moves else []) + [_head(dc[k]) for k in extra[1:]])
        parts += [f"## {cfg.delivery.section}", "", _row(cols), _sep(cols)]
        for c in m.delivery:
            first = ([c.id] + [c.attrs.get(k, "") for k in extra[:1]]
                     + ([c.name] if nameh != idh else []))
            if nameh == idh:
                first[0] = f"{c.id} {c.name}".strip()
            parts.append(_row(first + ([", ".join(c.applies)] if moves else [])
                              + [c.attrs.get(k, "") for k in extra[1:]]))
        parts.append("")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(parts).rstrip() + "\n")


def _row(vals):
    return "| " + " | ".join(str(v or "") for v in vals) + " |"


def _sep(cols):
    return "|" + "|".join("---" for _ in cols) + "|"
