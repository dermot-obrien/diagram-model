# SPDX-License-Identifier: Apache-2.0
"""Configuration: how this project's documents and diagrams express a model.

Everything domain-specific lives here rather than in code. Identifier patterns, table
headings, column names, catalogue files and rule severities are all declared, which is
what lets the same tool serve an architecture pattern, a network topology or a process
flow without knowing which it is looking at.

The defaults are deliberately conventional, so a document that uses obvious headings
and column names works with no config at all.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from . import palette as palette_mod

try:
    import tomllib
except ModuleNotFoundError:                      # Python < 3.11
    tomllib = None

# Searched in order at each ancestor directory. `.agents/skill-bindings.toml` is the
# preferred name: one file binds the whole skill suite to the host repository's layout,
# and `.agents/` is the one directory convention with genuine cross-vendor adoption.
# `model.toml` is kept as an alias so existing repositories keep working.
CONFIG_NAMES = (
    os.path.join(".agents", "skill-bindings.toml"),
    "skill-bindings.toml",
    "model.toml",
    ".model.toml",
)

SEVERITIES = ("error", "warn", "off")

# Bump the major when an existing key changes meaning or is removed. The reader refuses
# a major it does not know, because there is no version-skew defence anywhere in the
# skills ecosystem and a silently misread binding is worse than a stopped run.
BINDINGS_MAJOR = 1
BINDINGS_VERSION = "1.0"

DEFAULT_RULES = {
    "node_missing_id": "error",       # a shape on the structure layer with no identifier
    "node_duplicate_id": "error",     # the same identifier twice, i.e. a copy-paste
    "overlay_layer": "error",
    "port_detached": "error",         # a box's port square dropped onto the layer by an editor         # a scenario step, badge or region on a layer not its own
    "node_id_mismatch": "warn",       # mxCell id differs from the identifier attribute
    "edge_missing_id": "warn",        # a connector with no identifier
    "edge_unlabelled": "warn",        # a connector that does not say what flows
    "edge_dangling": "error",         # a connector with a free end
    "edge_unknown_endpoint": "error", # an endpoint that is not an identified node
    "step_missing_fields": "error",   # an overlay element with no scenario or step
    "step_not_contiguous": "error",   # step numbers with a gap or a duplicate
    "step_endpoint_mismatch": "error",# asserted endpoints disagree with the real ones
    "catalogue_unreadable": "error",  # a declared catalogue is missing, unreadable or empty
    "not_in_catalogue": "error",      # an identifier absent from the declared catalogue
    "doc_not_in_diagram": "warn",     # the document claims it, the diagram lacks it
    "diagram_not_in_doc": "warn",     # the diagram shows it, the document omits it
    "composite_boundary": "error",
    "composite_part": "error",
    "composite_port": "error",
    "internal_connections": "error",  # an Internal Connections table outside Composition, in a
                                      # document with no parts, or not a composite structure
    "id_unmatched": "error",          # a table cell holds text no identifier rule matches
    "id_attr_mismatch": "error",      # a local id in a catalogue attribute, or the reverse
    "mapping_missing": "off",         # a local node with no mapping row; a local id is
                                      # unmapped by definition, so on only where a
                                      # repository keeps mappings
    "mapping_unknown_local": "error", # a mapping row for a local id that is not a node
    "mapping_invalid": "error",       # a relationship outside the vocabulary, or one that
                                      # contradicts its target (gap with a target, etc.)
    "mapping_not_in_catalogue": "error",  # a mapping target absent from the catalogue
    "mapping_duplicates_node": "warn",    # a local node realises a block drawn beside it
    # Composing patterns: a participation step, whose Uses cell runs another pattern's scenario.
    "uses_invalid": "error",    # a Uses cell that is neither `<ID> <KEY>` nor `TBD <name>`
    "uses_step_endpoints": "error",  # a Uses step without an Actor or a Target
    "participant_missing": "error",   # no document for the pattern a Uses cell names
    "participant_scenario_missing": "error",# the participating pattern has no such scenario
    "participant_ambiguous": "warn",        # more than one document claims the id
    "composition_cycle": "error",           # a pattern reaching itself through Uses
    "participant_join": "warn",             # the entry or exit box cannot be matched
    "participant_open": "warn",             # an open participating pattern, `TBD`
    "participant_unapproved": "error",      # an approved pattern over an unapproved one
    "participant_binding": "error",         # a role binding naming a box that is not there,
                                            # or one box twice on a side
    "link_unresolved": "warn",        # a link rule matches an id but its page is not found
    "scenario_start_finish": "error", # a declared Start or Finish the steps do not bear out
    "step_uses_mismatch": "warn",     # the document's Uses differs from the diagram's
    # Pattern types, [suite.pattern.types.<name>]: see pattern_types.py.
    "pattern_type_unknown": "error",  # a declared pattern_type that is not a bound type
    "pattern_type_series": "warn",    # a type's document numbered in another series
    "pattern_type_physical": "warn",  # more or fewer physical boxes than the type allows
    "implements_missing": "warn",     # front matter implements an id with no document
    # Controls and guardrails, [markdown.controls]: see controls.py.
    "control_unmatched": "warn",      # a controls row whose Control cell leads with no id
    "control_duplicate_id": "error",  # the same control twice in the document
    "control_not_in_catalogue": "error",  # a catalogued control absent from its catalogue
    "control_attr_mismatch": "error", # a local control id held as a catalogued one, or the reverse
    "control_unknown_target": "error",# a badge applied to something that is not a box or line
    "control_not_in_diagram": "warn", # the document applies a control the diagram does not show
    "control_not_in_doc": "warn",     # a badge for a control, or a target, the document lacks
    "control_misplaced": "warn",      # a badge drawn away from the box it says it applies to
    # Risks, [markdown.risks]: the same overlay as controls, with the risk rules beside it.
    "risk_unmatched": "warn",
    "risk_duplicate_id": "error",
    "risk_not_in_catalogue": "error",
    "risk_attr_mismatch": "error",
    "risk_unknown_target": "error",
    "risk_not_in_diagram": "warn",
    "risk_not_in_doc": "warn",
    "risk_misplaced": "warn",
    "risk_unmitigated": "warn",       # a listed risk no control's Mitigates names
    "control_mitigates_unknown": "warn",  # Mitigates names a risk the Risks table lacks
    "control_without_risk": "warn",   # a control mitigating no listed risk; only checked
                                      # when the document has a Risks table
    "risk_controls_mismatch": "warn",  # a risk's Controls cell differs from the controls
                                       # whose Mitigates name it
    # Delivery, [markdown.delivery]: the capability increments that move what is drawn,
    # the same overlay as controls on a layer of its own.
    "delivery_unmatched": "warn",
    "delivery_duplicate_id": "error",
    "delivery_not_in_catalogue": "error",
    "delivery_attr_mismatch": "error",
    "delivery_unknown_target": "error",
    "delivery_not_in_diagram": "warn",
    "delivery_not_in_doc": "warn",
    "delivery_misplaced": "warn",
    # Ports, the Provider Port and Consumer Port columns of an edge table.
    "port_direction": "warn",         # one box's port both provided and consumed
    "port_mismatch": "warn",          # the document's port differs from the diagram's
}

# Edge-table columns for the ports at each end, read when a table binds no column of its
# own for the role. The provider is the edge's source and the consumer its target.
# Shown to readers as integration points; the Port headers are still read.
DEFAULT_PORT_COLUMNS = {"source_port": "Provider integration point|Provider Port",
                        "target_port": "Consumer integration point|Consumer Port"}
EDGE_ROLES = ("id", "source", "target", "label", "source_port", "target_port")

# A pattern's identifier, as a Uses cell names it: `PAT-905 S1`.
DEFAULT_PATTERN_ID = r"[A-Z]{2,5}-[0-9]{3}"
# Front matter `status` values that count as approved for the composition's approval gate.
DEFAULT_APPROVED = ("Final", "Approved", "Active", "Published")

# How a local element relates to the catalogue entry it maps to.
MAPPING_RELATIONSHIPS = ("realises", "partial", "gap")


@dataclass
class TableSpec:
    section: str
    entity: str                        # node | edge
    columns: dict = field(default_factory=dict)
    id_pattern: str = ""
    # The order `emit` writes the bound columns in, by role (id, source, target, label,
    # source_port, target_port); empty for the default. Reading matches columns by header,
    # never by position.
    order: list = field(default_factory=list)

    @property
    def id_re(self):
        return re.compile(self.id_pattern) if self.id_pattern else None

    def column(self, role: str) -> str:
        """The header for a role, with the port roles defaulted for an edge table."""
        if role in self.columns:
            return self.columns[role]
        if self.entity == "edge":
            return DEFAULT_PORT_COLUMNS.get(role, "")
        return ""


@dataclass
class ScenarioSpec:
    section: str = "Scenarios"
    heading_pattern: str = r"^(S\d+)\b[\s:.-]*(.*)$"
    # A column may name alternatives, `Connection|Interface`: the first a row has is read,
    # and the first is what `emit` writes.
    columns: dict = field(default_factory=lambda: {
        "step": "Step", "actor": "Actor", "action": "Action", "edge": "Connection|Interface",
        "target": "Target", "uses": "Uses",
    })


@dataclass
class ControlSpec:
    """The controls-and-guardrails table, and how its badges are drawn.

    A control's id is alone in its Control cell, `LC-01`, and its statement in Description;
    a table that leads the Control cell with the id and follows it with the statement,
    `LC-01 Tokens never leave the gateway`, is read too. It is catalogued when it matches
    `id_pattern`, and local when it matches `local_pattern`, scoped to the document like
    a local node. The applies-to cell names the boxes and lines it applies to by their
    ids, among any prose; naming none applies it system-wide. A table none of whose rows
    leads with an id is not read, so a document with an unnumbered controls table is
    left alone.
    """
    section: str = "Controls"
    id_pattern: str = r"C-[A-Z]*[0-9]{3}"
    local_pattern: str = r"LC-[0-9]{2,3}"
    columns: dict = field(default_factory=lambda: {
        "id": "Control", "name": "Description|Control", "applies": "Applies To",
        "mitigates": "Mitigates",
    })
    layer: str = "Controls"
    # draw.io attributes on each badge: the control id (catalogued or local, as for
    # nodes), and the box or line id it applies to, empty for a system-wide badge.
    id_attr: str = "control_id"
    local_attr: str = "local_control_id"
    applies_attr: str = "applies_to"
    # What the overlay holds: "control" or "risk". It names the rules, the catalogue
    # entity, the badge cell ids and the style keys.
    kind: str = "control"
    layer_id: str = "controls-layer"
    cell_prefix: str = "ctl"
    # What a badge shows: its id with `label_strip`, a regex matched at the start, removed,
    # so SEC:GSC-001 is drawn GSC-001. The id attribute, the tooltip and the link keep it.
    label_strip: str = ""
    # A badge's colours from the row's status cell (columns.status): the first key the
    # status contains, case-insensitively, gives the style fragment (fillColor,
    # strokeColor, fontColor) that replaces the badge's own. No match keeps the default.
    status_styles: dict = field(default_factory=dict)

    def display(self, ident) -> str:
        s = str(ident or "")
        return re.sub(r"^(?:" + self.label_strip + r")", "", s) if self.label_strip else s

    def status_style(self, status) -> str:
        t = str(status or "").upper()
        if not t:
            return ""
        return next((v for k, v in self.status_styles.items() if k.upper() in t), "")

    @property
    def id_re(self):
        return re.compile(r"^\s*(?:" + self.id_pattern + r")(?![A-Za-z0-9])") if self.id_pattern else None

    @property
    def local_re(self):
        return re.compile(r"^\s*(?:" + self.local_pattern + r")(?![A-Za-z0-9])") if self.local_pattern else None

    def is_local(self, ident: str) -> bool:
        return bool(self.local_pattern and ident and re.fullmatch(self.local_pattern, str(ident)))

    def attr_for(self, ident: str) -> str:
        return self.local_attr if self.is_local(ident) else self.id_attr

    def ids_in(self, text: str) -> list:
        """Every id of this kind named anywhere in a cell, in order: `LR-01, LR-03`."""
        pats = [p for p in (self.local_pattern, self.id_pattern) if p]
        if not pats or not text:
            return []
        rx = re.compile(r"(?<![A-Za-z0-9-])(?:" + "|".join(pats) + r")(?![A-Za-z0-9])")
        out = []
        for mm in rx.finditer(text):
            if mm.group(0) not in out:
                out.append(mm.group(0))
        return out


@dataclass
class RiskSpec(ControlSpec):
    """The risks table: inherent risks and where they arise, drawn like controls on a
    layer of their own. A risk is local by default, `LR-01`, citing its catalogued threat
    or risk in Source; a binding may set `id_pattern` and an `entity = "risk"` catalogue
    for catalogued risk ids."""
    section: str = "Risks"
    id_pattern: str = ""
    local_pattern: str = r"LR-[0-9]{2,3}"
    columns: dict = field(default_factory=lambda: {
        "id": "Risk", "name": "Description|Risk", "applies": "Arises at", "source": "Source",
        "controls": "Controls|Mitigated by",
    })
    layer: str = "Risks"
    id_attr: str = "risk_id"
    local_attr: str = "local_risk_id"
    applies_attr: str = "applies_to"
    kind: str = "risk"
    layer_id: str = "risks-layer"
    cell_prefix: str = "risk"


@dataclass
class DeliverySpec(ControlSpec):
    """The delivery table: the increments of delivery work that move what the diagram
    draws, each a mark on a Delivery layer of its own, labelled with the increment id. An
    increment is catalogued, `CI-001`, or local, `LD-01`. Its Moves cell names the boxes
    and lines it changes; a table with no Moves column, or a row naming none, puts the
    mark in the system-wide tray. Capability and Period are kept as text: the period is
    what the delivery view filters on, so one diagram gives a view per period and, read
    to the end of a period, the plateau. A table none of whose rows leads with an id,
    such as one that says `none yet`, is not read, so no layer is drawn."""
    section: str = "Delivery"
    id_pattern: str = r"CI-[0-9]{3}"
    local_pattern: str = r"LD-[0-9]{2,3}"
    columns: dict = field(default_factory=lambda: {
        "id": "Increment", "name": "What it moves|Description",
        "applies": "Moves|Applies To", "capability": "Capability", "period": "Period",
    })
    layer: str = "Delivery"
    id_attr: str = "increment_id"
    local_attr: str = "local_increment_id"
    applies_attr: str = "applies_to"
    kind: str = "delivery"
    layer_id: str = "delivery-layer"
    cell_prefix: str = "dlv"


@dataclass
class MappingSpec:
    """The table that maps local identifiers onto catalogue entries.

    Local ids exist so a document and its diagram can agree before the catalogue has an
    entry for every box. The mapping keeps that from becoming a second, unlinked
    vocabulary: every local node says what it realises, what it partly covers, or that
    it is a gap.
    """
    section: str = "Catalogue Mapping"
    columns: dict = field(default_factory=lambda: {
        "id": "Local ID", "maps_to": "Maps To", "relationship": "Relationship",
    })


LINK_TARGETS = ("new", "same")


@dataclass
class LinkRule:
    """How an identifier becomes a link to its page. `match` is a full-match regex on the
    id; `locate` an optional glob, relative to the binding file, with `{id}` substituted,
    whose first match supplies `{located}` and `{rel}`; `href` the template; `target`
    "new" or "same", or "" to take `[model] link_target`."""
    match: str
    href: str
    locate: str = ""
    target: str = ""

    @property
    def match_re(self):
        return re.compile(self.match)


@dataclass
class Catalogue:
    path: str
    column: str
    # How abstract an identifier from this catalogue is: "logical" for a catalogue of
    # technology-neutral building blocks, "physical" for one of products. Empty means the
    # catalogue says nothing about abstraction, and its identifiers are left out of it.
    level: str = ""
    # What the catalogue lists: "node" (boxes, the default) or "control" (controls and
    # guardrails). A box is checked against node catalogues, a control against control
    # catalogues, so one register never vouches for the other's identifiers.
    entity: str = "node"


CATALOGUE_ENTITIES = ("node", "control", "risk", "delivery")


# Abstraction levels a node can contribute, from most to least abstract.
LEVELS = ("conceptual", "logical", "physical")
# Node kinds, as written in a table's kind column, that say something about abstraction.
# External nodes are outside the model's scope and contribute nothing.
KIND_LEVELS = {
    "local": "conceptual", "conceptual": "conceptual",
    "logical": "logical",
    "product": "physical", "physical": "physical",
    "external": None, "context": None,
}


@dataclass
class PatternType:
    """One kind of pattern a repository names: see pattern_types.py."""
    label: str = ""
    id_series: str = ""
    physical: str = ""     # none, some, most, all; empty allows any mix


@dataclass
class Config:
    # draw.io attribute names
    # Not "id": draw.io owns that attribute on an <object>, so an identifier held there
    # could be neither written beside the cell id nor read back.
    node_id_attrs: tuple = ("node_id",)
    edge_id_attr: str = "edge_id"
    group_attr: str = "group"
    # A catalogued box is labelled with its identifier above its name, `SBB-018.2` then
    # `Kong MCP Gateway`, so a reader of the picture can look it up. Local ids are not shown.
    label_ids: bool = True
    kind_attr: str = "kind"
    # Local identifiers, for elements with no catalogue entry yet. Either a pattern, such as
    # '[0-9]{1,3}' for plain numbers, or a reserved prefix followed by two or three digits.
    # Both empty means the project has none, and every identifier is held to the catalogue.
    local_pattern: str = ""
    local_prefix: str = ""
    local_attr: str = "local_id"
    # markdown contract
    tables: list = field(default_factory=list)
    scenarios: ScenarioSpec = field(default_factory=ScenarioSpec)
    controls: ControlSpec = field(default_factory=ControlSpec)
    risks: RiskSpec = field(default_factory=RiskSpec)
    delivery: DeliverySpec = field(default_factory=DeliverySpec)
    mapping: MappingSpec = field(default_factory=MappingSpec)
    # composing patterns: where participating patterns are found, what their ids look like, and
    # which front matter statuses count as approved
    patterns_root: str = ""
    patterns_root_from: str = ""   # which binding supplied it, for doctor and messages
    register: str = ""             # a CSV of ids and their paths, read before any folder
    register_from: str = ""
    pattern_id: str = DEFAULT_PATTERN_ID
    approved_statuses: tuple = DEFAULT_APPROVED
    pattern_types: dict = field(default_factory=dict)   # name -> PatternType
    # validation
    catalogues: list = field(default_factory=list)
    # links from a declared identifier to its page: [model] link_site and link_target, and
    # the [[links]] rules, tried in order
    link_site: str = ""
    link_target: str = "new"
    links: list = field(default_factory=list)
    rules: dict = field(default_factory=lambda: dict(DEFAULT_RULES))
    # draw.io styling, passed through to the writer
    style: dict = field(default_factory=dict)
    # The colour of each role a generated diagram is drawn in (palette.py).
    palette: dict = field(default_factory=lambda: palette_mod.default())
    # Bindings for other skills in the suite, as declared sections. Untouched by this
    # skill; `model doctor` reports them and each skill reads its own.
    suite: dict = field(default_factory=dict)
    path: str = ""                 # the config file this came from, "" if defaults
    version: str = BINDINGS_VERSION
    root: str = "."

    def severity(self, rule: str) -> str:
        return self.rules.get(rule, DEFAULT_RULES.get(rule, "warn"))

    # ------------------------------------------------------------ local identifiers

    @property
    def local_token(self):
        """The regex for one local id: `local_pattern`, else the prefix and two or three
        digits, else None when the project has no local ids."""
        if self.local_pattern:
            return self.local_pattern
        if self.local_prefix:
            return re.escape(self.local_prefix) + r"[0-9]{2,3}"
        return None

    @property
    def has_local(self) -> bool:
        return bool(self.local_token)

    @property
    def local_re(self):
        """A local id leading a table cell: `01 Gateway`, or `LOC-01 Gateway` with a prefix.

        It must lead. A plain number anywhere else in a cell is part of a name, as in
        `Office Suite 365`, and reading it as an identifier would be a silent error.
        """
        tok = self.local_token
        if not tok:
            return None
        return re.compile(r"^\s*(?:" + tok + r")(?![A-Za-z0-9.-])")

    def is_local(self, ident: str) -> bool:
        tok = self.local_token
        return bool(tok and ident and re.fullmatch(tok, str(ident)))

    def cell_id_for(self, ident: str) -> str:
        """The draw.io cell id a node is drawn with.

        A catalogued node's cell id is its identifier. A local one is namespaced, because
        a plain number would collide with draw.io's own cells: `0` is the root and `1` the
        first layer, so a local node `1` must never be cell `1`.
        """
        return f"local-{ident}" if self.is_local(ident) else ident

    @property
    def node_attrs(self) -> tuple:
        """Every draw.io attribute that may carry a node identifier, local one included."""
        attrs = tuple(self.node_id_attrs)
        if self.has_local and self.local_attr not in attrs:
            attrs += (self.local_attr,)
        return attrs

    def attr_for(self, ident: str) -> str:
        """The draw.io attribute an identifier belongs in.

        A local id goes in `local_attr`. Otherwise the first attribute whose stem names
        the id's prefix wins, so `SBB-911.1` goes in `sbb_id` rather than `abb_id`, and
        anything unrecognised falls back to the first declared attribute.
        """
        if self.is_local(ident):
            return self.local_attr
        head = str(ident or "").split("-", 1)[0].lower()
        for a in self.node_id_attrs:
            if a.lower().rsplit("_id", 1)[0] == head:
                return a
        return self.node_id_attrs[0]

    def resolve(self, p: str) -> str:
        """Relative paths anchor to the directory holding the config file.

        Never to the process working directory. A binding means the same thing wherever
        it is run from, which is the rule ESLint and Terraform both had to learn the
        hard way, and the reason absolute paths do not belong in a committed config.
        """
        return p if os.path.isabs(p) else os.path.normpath(os.path.join(self.root, p))


def default_config() -> Config:
    """Works on a document using conventional headings, with no config file present."""
    return Config(tables=[
        TableSpec(section="Nodes", entity="node",
                  columns={"id": "Node", "label": "Node", "group": "Group"}),
        TableSpec(section="Components", entity="node",
                  columns={"id": "Component", "label": "Component", "group": "Group"}),
        TableSpec(section="Edges", entity="edge",
                  columns={"id": "Edge", "source": "From", "target": "To", "label": "Purpose"}),
        # A connection is a consumer using a provider's interface, so the consumer comes
        # first. Interfaces is the earlier name for the same table, still read.
        TableSpec(section="Connections", entity="edge",
                  columns={"id": "Connection", "source": "Provider", "target": "Consumer",
                           "label": "Purpose"},
                  order=["id", "target", "source", "label"]),
        TableSpec(section="Interfaces", entity="edge",
                  columns={"id": "Interface", "source": "Provider", "target": "Consumer",
                           "label": "Purpose"},
                  order=["id", "target", "source", "label"]),
    ])


def find(start: str):
    """Nearest config file, searching upward. Returns a path or None."""
    d = os.path.abspath(start if os.path.isdir(start) else os.path.dirname(start) or ".")
    while True:
        for n in CONFIG_NAMES:
            p = os.path.join(d, n)
            if os.path.exists(p):
                return p
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def load(path: str | None, near: str | None = None) -> Config:
    path = path or (find(near) if near else None)
    if not path:
        return default_config()
    if tomllib is None:
        raise SystemExit("  ! reading a config file needs Python 3.11 or newer (tomllib)")
    try:
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
    except tomllib.TOMLDecodeError as ex:
        # A regex in a TOML basic string is the usual cause: "\b" is an invalid escape.
        # Single-quoted literal strings do not process escapes and are what regexes want.
        raise SystemExit(
            f"  ! {path} is not valid TOML: {ex}\n"
            f"    A regex belongs in a single-quoted TOML literal string, which does "
            f"not process escapes.\n"
            f"    Write  pattern = '^(S[0-9]+)\\b'  rather than a double-quoted string.")

    cfg = Config(root=os.path.dirname(os.path.abspath(path)), path=os.path.abspath(path))

    declared = str(raw.get("bindingsVersion", "") or "").strip()
    if declared:
        cfg.version = declared
        try:
            major = int(declared.split(".")[0])
        except ValueError:
            raise SystemExit(f"  ! {path}: bindingsVersion '{declared}' is not a version")
        if major != BINDINGS_MAJOR:
            raise SystemExit(
                f"  ! {path}: bindingsVersion {declared} but this skill understands "
                f"{BINDINGS_MAJOR}.x.\n"
                f"    Refusing rather than guessing: a silently misread binding is worse "
                f"than a stopped run.")

    # Anything under [suite] belongs to other skills. Carried, never interpreted here.
    cfg.suite = raw.get("suite", {}) or {}

    m = raw.get("model", {})
    cfg.node_id_attrs = tuple(m.get("node_id_attrs", cfg.node_id_attrs))
    cfg.edge_id_attr = m.get("edge_id_attr", cfg.edge_id_attr)
    cfg.group_attr = m.get("group_attr", cfg.group_attr)
    cfg.label_ids = bool(m.get("label_ids", cfg.label_ids))
    cfg.kind_attr = m.get("kind_attr", cfg.kind_attr)
    cfg.local_prefix = str(m.get("local_prefix", cfg.local_prefix) or "")
    cfg.local_pattern = str(m.get("local_pattern", cfg.local_pattern) or "")
    if cfg.local_pattern:
        try:
            re.compile(cfg.local_pattern)
        except re.error as ex:
            raise SystemExit(f"  ! {path}: local_pattern is not a valid regex: {ex}")
    cfg.local_attr = m.get("local_attr", cfg.local_attr)
    # Composing patterns. [model] wins; [suite.pattern] is read as a fallback, so a
    # repository that binds only the pattern skill need say it once.
    pat = cfg.suite.get("pattern", {}) if isinstance(cfg.suite.get("pattern"), dict) else {}
    for src, val in (("model.patterns_root", m.get("patterns_root")),
                     ("suite.pattern.patternsRoot", pat.get("patternsRoot")),
                     ("suite.pattern.outputDir", pat.get("outputDir"))):
        if val:
            cfg.patterns_root, cfg.patterns_root_from = str(val), src
            break
    for src, val in (("model.register", m.get("register")),
                     ("suite.pattern.register", pat.get("register"))):
        if val:
            cfg.register, cfg.register_from = str(val), src
            break
    cfg.pattern_id = str(m.get("pattern_id") or cfg.pattern_id)
    try:
        re.compile(cfg.pattern_id)
    except re.error as ex:
        raise SystemExit(f"  ! {path}: pattern_id is not a valid regex: {ex}")
    from .pattern_types import PHYSICAL
    for name, t in (pat.get("types") or {}).items():
        if not isinstance(t, dict):
            raise SystemExit(f"  ! {path}: [suite.pattern.types.{name}] must be a table")
        physical = str(t.get("physical", "") or "")
        if physical and physical not in PHYSICAL:
            raise SystemExit(f"  ! {path}: [suite.pattern.types.{name}] physical is "
                             f"'{physical}'; expected one of {', '.join(PHYSICAL)}")
        cfg.pattern_types[str(name)] = PatternType(
            label=str(t.get("label", "") or ""), id_series=str(t.get("idSeries", "") or ""),
            physical=physical)
    approved = m.get("approved_statuses", pat.get("approvedStatuses"))
    if approved is not None:
        if isinstance(approved, str):
            approved = [a.strip() for a in approved.split(",")]
        cfg.approved_statuses = tuple(str(a) for a in approved if str(a).strip())

    md = raw.get("markdown", {})
    cfg.tables = [TableSpec(section=t["section"], entity=t.get("entity", "node"),
                            columns=t.get("columns", {}), id_pattern=t.get("id_pattern", ""),
                            order=list(t.get("order", []) or []))
                  for t in md.get("tables", [])]
    for t in cfg.tables:
        bad = [r for r in t.order if r not in EDGE_ROLES]
        if bad:
            raise SystemExit(f"  ! {path}: [[markdown.tables]] '{t.section}' order names "
                             f"{', '.join(bad)}; expected {', '.join(EDGE_ROLES)}")
    if not cfg.tables:
        cfg.tables = default_config().tables
    if "scenarios" in md:
        s = md["scenarios"]
        cfg.scenarios = ScenarioSpec(
            section=s.get("section", "Scenarios"),
            heading_pattern=s.get("heading_pattern", ScenarioSpec.heading_pattern),
            columns={**ScenarioSpec().columns, **s.get("columns", {})},
        )
    if "mapping" in md:
        mp = md["mapping"]
        cfg.mapping = MappingSpec(
            section=mp.get("section", MappingSpec.section),
            columns={**MappingSpec().columns, **mp.get("columns", {})},
        )
    for name, cls in (("controls", ControlSpec), ("risks", RiskSpec), ("delivery", DeliverySpec)):
        if name not in md:
            continue
        c = md[name]
        d = cls()
        spec = cls(
            section=c.get("section", d.section),
            id_pattern=c.get("id_pattern", d.id_pattern),
            local_pattern=c.get("local_pattern", d.local_pattern),
            columns={**d.columns, **c.get("columns", {})},
            layer=c.get("layer", d.layer),
            id_attr=c.get("id_attr", d.id_attr),
            local_attr=c.get("local_attr", d.local_attr),
            applies_attr=c.get("applies_attr", d.applies_attr),
            label_strip=c.get("label_strip", d.label_strip),
            status_styles=dict(c.get("status_styles", {}) or {}),
        )
        setattr(cfg, name, spec)
        for key in ("id_pattern", "local_pattern", "label_strip"):
            try:
                re.compile(getattr(spec, key) or "")
            except re.error as ex:
                raise SystemExit(f"  ! {path}: [markdown.{name}] {key} is not a valid regex: {ex}")

    cfg.catalogues = [Catalogue(path=c["path"], column=c["column"], level=c.get("level", ""),
                                entity=c.get("entity", "node"))
                      for c in raw.get("catalogues", [])]
    for c in cfg.catalogues:
        if c.level and c.level not in LEVELS:
            raise SystemExit(f"  ! catalogue {c.path} has level '{c.level}'; expected one of {LEVELS}")
        if c.entity not in CATALOGUE_ENTITIES:
            raise SystemExit(f"  ! catalogue {c.path} has entity '{c.entity}'; expected one of "
                             f"{CATALOGUE_ENTITIES}")

    for k, v in (raw.get("rules") or {}).items():
        if v not in SEVERITIES:
            raise SystemExit(f"  ! rule '{k}' has severity '{v}'; expected one of {SEVERITIES}")
        cfg.rules[k] = v

    cfg.link_site = str(m.get("link_site", "") or "")
    cfg.link_target = str(m.get("link_target", "new") or "new")
    if cfg.link_target not in LINK_TARGETS:
        raise SystemExit(f"  ! {path}: [model] link_target is '{cfg.link_target}'; expected "
                         f"one of {', '.join(LINK_TARGETS)}")
    for i, r in enumerate(raw.get("links", []) or [], 1):
        if not isinstance(r, dict) or not r.get("match") or not r.get("href"):
            raise SystemExit(f"  ! {path}: [[links]] entry {i} needs match and href")
        try:
            re.compile(str(r["match"]))
        except re.error as ex:
            raise SystemExit(f"  ! {path}: [[links]] entry {i} match is not a valid regex: {ex}")
        target = str(r.get("target", "") or "")
        if target and target not in LINK_TARGETS:
            raise SystemExit(f"  ! {path}: [[links]] entry {i} target is '{target}'; expected "
                             f"one of {', '.join(LINK_TARGETS)}")
        cfg.links.append(LinkRule(match=str(r["match"]), href=str(r["href"]),
                                  locate=str(r.get("locate", "") or ""), target=target))

    cfg.style = palette_mod.style_roles(raw.get("style", {}), path)
    cfg.palette = palette_mod.resolve(raw.get("palette", {}), cfg.root, path)
    return cfg
