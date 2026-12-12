<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# House style, identifiers and the key

Part of the `model` skill; [SKILL.md](../SKILL.md) summarises it.

What a generated diagram carries without being asked:

- **Identifiers on the boxes.** A catalogued box is labelled with its identifier above its name, `SBB-018.2` then `Kong MCP Gateway`, so a reader of the picture can look it up; a local box shows its name. `[model] label_ids = false` turns this off. `sync` adds the identifier line to a box whose label is still the bare generated name, and never rewrites an author's own label.
- **The house style.** Unless the binding's `[style]` says otherwise: a runtime or local box teal, a physical box (a chosen product) orange, a logical box (a role awaiting one) the same orange dashed, a box outside the model's scope (kind `external` or `context`) grey; connections straight, heavy, navy and arrowed at the provider, with 14pt labels on no background; a connection whose Kind is `secondary` dashed grey; 12pt port labels; participating patterns' regions as a thin lavender outline titled above it; control badges as pills; a pale page background. The keys are `node`, `node_conceptual`, `node_physical`, `node_logical`, `node_external`, `node_group_<group>` (a box whose table row names a group the binding styles, so a repository can colour by role, such as runtime against shared control; a logical box in the group is still drawn dashed, and `key_group_<group>` names it in the key), `edge`, `edge_<kind>` (a connection whose table binds a Kind column), `port`, `region`, `badge`, `flow` and `background`. New boxes and lines take them; existing ones keep theirs until `restyle`.
- **A key, in one row along the bottom.** A `KEY` panel under everything drawn, the participating patterns' regions included, with one swatch for each kind of box drawn and for connections, ports and participating patterns where there are any. Its labels come from `[style] key_physical`, `key_logical`, `key_conceptual`, `key_other`, `key_connection`, `key_port` and `key_region`. Its cells carry `model_key`; `sync` rebuilds them and moves the row so it stays at the bottom. A diagram with its own hand-made key, cells whose id starts `legend-`, keeps it and gets none. `[style] key = "none"` draws none. Entries drawn and named alike are shown once; `key_<level>`, `key_group_<group>`, `key_connection` and `key_edge_<kind>` name them.

### Restyling a diagram

```bash
python bin/model.py restyle doc.md components.drawio [--force] [--dry-run]
```

Brings a diagram's generated styles to the binding's `[style]` without moving anything. A box or line still in a style the skill generates, now or in an earlier release, takes the current style for its abstraction, group or kind; one an author styled by hand keeps it, unless `--force`. Only visual keys change, colours, lines, dashes, arrows and fonts; position, routing, containers and alignment stay the author's. Port labels, control badges, regions and the key are generated, so they always take the current style, and the page takes the binding's background when it has none. It then syncs, which rebuilds the key.
