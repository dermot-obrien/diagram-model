<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Ports

Part of the `model` skill; [SKILL.md](../SKILL.md) summarises it.

A line may attach to a named port on the box at either end, as in UML composite structure: an interface the box provides, or one it requires. Add a `Provider Port` and a `Consumer Port` column to the edge table, beside the box each belongs to; either may be empty where the line attaches to the box as a whole. The cell's first token is the port, so `I3 token exchange` reads as `I3`.

| Connection | Consumer | Consumer Port | Provider | Provider Port | Purpose |
|---|---|---|---|---|---|
| IF-04 | SBB-018.2 Kong MCP Gateway | I5 | ABB-024 Identity Provider | I3 | validate + exchange |

The columns are read whatever the table binds; a table may bind its own headers for the roles `source_port` and `target_port`, which are the provider's and the consumer's in a Connections table, and may place them in `order`. `emit` and `sync` carry each port as an attribute on the connector, `source_port` and `target_port`, and draw it as a small label near that end, a cell marked `port_of` that no reader takes for a box; a label someone moved keeps its place. `validate` reports a port the document and diagram disagree on (`port_mismatch`) and a box's port named as provided on one line and required on another (`port_direction`).

A port is drawn as the smallest square that holds its number, with no padding: the number is at least two digits, so `P1`, `I3` and `P07` show as `01`, `03` and `07`, and `P03.1` as `03.1`; the square is 16 high and 6 wide per character plus 6, so `01` is 18 by 16, and its style sets `spacing=0`. The key's port swatches are drawn the same size. `sync` and `restyle` renumber an existing port and shrink or grow its square to fit, keeping its centre where it was, so a diagram drawn by an earlier release comes to the same size on its next run. Boundary ports on a composite structure use the same numbering but keep their 32 by 32 squares.

A crowded diagram may draw a box more than once, or a port more than once on a box, so its lines need not cross the page. Mark each extra shape of a box `copy="1"` on its object; it keeps the box's identifier, and readers take the box from the original and resolve a line or port square on a copy to the same box, so `validate` does not report it as `node_duplicate_id`. A port may have several squares, on the box and on its copies; `sync` keeps every one, renumbers and restyles them together, leaves a line on whichever square it ends at, and attaches a new line to the first. A copy without the marker is still reported as a likely copy-paste.

Editors drop things on the wrong layer. draw.io keeps a child inside its parent only when the parent is a container, which boxes and the composite boundary are not, so moving a port square or a part takes it out onto the layer; and moving or pasting a selection that spans layers can leave a scenario step, a control or risk badge or a region on the structure layer. An author may also group a box with its port squares, or parts together, so they move as one; a port square in a group has no box either. `validate` reports a port square off its box, on the layer or in a group (`port_detached`) and an overlay off its own layer (`overlay_layer`), and `sync` dissolves any group holding modelled shapes and puts each shape back where it belongs, keeping the place it was moved to: a port square onto the box or copy whose edge it straddles, a part into the composite boundary, an overlay onto its scenario, Controls, Risks or Participating patterns layer.

Ports are what make a box replaceable. The lines attach to the port, not the box, so renaming the box to the identifier of one that realises it keeps every line in place, provided the new box keeps the old one's port identifiers.
