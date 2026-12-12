<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Composite structure of a building block

Part of the `model` skill; [SKILL.md](../SKILL.md) summarises it.

For a document that models one block's internal parts, declare:

```yaml
model:
  diagram: components.drawio
  kind: composite-structure
```

Bind a node table such as `Composition`, with `Part` as both id and label and `Description`
as description, and use the workspace's local identifiers (for example `01 Topics`). The Ports table supplies boundary
ports, with `Port`, `Direction` (`provided` or `required`) and `Name` or `Protocol`.
The tables own parts and ports; the diagram owns part layout. `emit` creates one marked
plain boundary box on the structure layer with the part names and descriptions in simple boxes.
Each boundary port is a numbered square with its name beside it; the square's fill shows its
direction, dark with white digits for a provided port and white for a required one, so the
label never carries it. A square in a generated style is restyled by `sync` when its direction
changes, and a label an earlier release wrote as `Name (direction)` is brought to the name. `sync`
preserves part positions, places added parts below existing children, keeps ports at their
boundary side, and expands the boundary as needed. A provided port sits on the left and a required
one on the right; an author may move a port to another side by setting its `side` attribute
(`left`, `right`, `top`, `bottom`), and its label then sits outside that side. A label an author
moves or resizes keeps its place while it stays on its port's side; `sync` puts it back only when it
crosses to the wrong side. Run `validate` after either
side changes, then `render` the structure SVG and its render record.

A scenario's Actor or Target may be a boundary port as well as a part (`P01 Agent invocation`),
for a walkthrough that enters and leaves through the ports. `emit` and `sync` attach that step's
overlay arrow to the port's square and place each badge at its absolute position, and `animate`
highlights the port. Declared `Start:` and `Finish:` lines still name parts only.

An optional `Internal Connections` table, which may only appear as a subsection of `Composition`
(`validate` reports `internal_connections` otherwise), draws connections inside the boundary, with
`Connection`, `From`, `To`, `Label` and `Kind` columns: `From` and `To` name a part (`01`) or a boundary
port (`P01`), and the arrow points in the direction of flow. Kind `flow` (or empty) is solid teal,
`request` two-headed, and `secondary` dashed grey for configuration or influence. `emit`, `sync` and
`validate` treat them as edges; the diagram owns their routing. A label the author has broken across
lines, or spaced differently, is the same label and is kept.

A composite structure carries its own key, one row under the boundary and its bottom port labels: a part,
each port direction drawn and each kind of internal connection drawn. Its labels come from `[style]`
`key_part`, `key_port_provided`, `key_port_required` and `key_composite_edge_<kind>`; `sync` rebuilds it,
and a hand-made `legend-` key or `key = "none"` replaces it as for any diagram.

The `composite_boundary`, `composite_part` and `composite_port` error rules check one boundary on the
structure layer, presence on both sides, part descriptions, parentage and geometric containment, and port
directions, fills, labels and boundary placement. Other model rules still check duplicate identifiers. This view does not
validate UML port delegation or infer connections that are not in the table. Controls and risks are drawn as
badges on the parts, boundary ports and internal connections their cells name; a cell that names only features,
lifecycle or prose puts its badge in the system-wide tray. External services must not be presented as owned parts.
