---
sidebar_label: Delivery
status: Draft
version: "0.1"
last_modified: 2026-12-17
author: "Dermot O'Brien"
provenance:
  origin: ai-generated
  review_state: ai-raw
---

# Delivery

A design's Delivery table lists the increments of delivery work that move it, and the diagram draws each as a mark on a Delivery layer, beside the Controls and Risks layers. It reuses the controls machinery throughout (see [controls.md](controls.md)); only what differs is here.

## The table

Bind it in `[markdown.delivery]`, or rely on the defaults:

```toml
[markdown.delivery]
section       = "Delivery"
id_pattern    = 'CI-[0-9]{3}'        # catalogued increments
local_pattern = 'LD-[0-9]{2,3}'      # increments local to one document
columns       = { id = "Increment", name = "What it moves|Description", applies = "Moves|Applies To", capability = "Capability", period = "Period" }
layer         = "Delivery"
```

| Increment | Capability | What it moves | Moves | Period |
|---|---|---|---|---|
| CI-001 | Summarise a document | The first release of the gateway | ABB-901 | 2027-Q1 |
| CI-002 | Summarise a document | Signed records | 02 Store; IF-01 | 2027-Q2 |

Moves is read like a control's applies-to cell: boxes, boundary ports and connections by id among any prose. An increment naming none, or a table with no Moves column, as on a building block's own page, moves the whole design, and its mark goes in the tray. Capability and Period are kept as text. A table none of whose rows leads with an id, such as one that says `none yet`, is not read, so no layer is drawn. A catalogued increment id is checked against a catalogue declared with `entity = "delivery"`; the draw.io attributes are `increment_id`, `local_increment_id`, `applies_to`, `period` and `capability`.

## The overlay and the views

`emit` and `sync` keep a hidden `Delivery` layer reconciled exactly as the Controls layer: a mark per (increment, target) pair, removed when the document drops the pair, geometry kept for every surviving one, and its period, capability and tooltip brought into line when the table changes them. A mark is an indigo tag, outlined white when local. On a box it sits just outside its left side from the top corner; on a line, to the left of its midpoint; whole-design marks take a third tray row, below the controls and risks trays.

`scan` lists `<stem>-delivery.svg`, marked `composed`. `delivery-view <doc>` writes it from the current structure view without draw.io, with a render record naming the Structure and Delivery layers. `--period 2027-Q2` writes `<stem>-delivery-2027-q2.svg` with that period's increments alone. `--by 2027-Q2` writes `<stem>-delivery-plateau-2027-q2.svg`, the plateau: every increment of that period and of those before it. Periods compare as text, so name them so they sort. `--panel` adds a panel listing every increment with its capability and period.

The diagram holds one Delivery layer, not one per period: the marks carry their period, so a view per period is composed from the one layer, and a period's passing never moves a mark between layers.

## Rules

| Rule | Default | When |
|---|---|---|
| `delivery_unmatched` | warn | a row in a numbered delivery table whose Increment cell holds no id |
| `delivery_duplicate_id` | error | the same increment twice in the document |
| `delivery_not_in_catalogue` | error | a catalogued increment absent from every delivery catalogue |
| `delivery_attr_mismatch` | error | a local increment id in `increment_id`, or a catalogued one in `local_increment_id` |
| `delivery_unknown_target` | error | a mark whose `applies_to` is not a box, line or port on the diagram |
| `delivery_not_in_diagram` | warn | the document places an increment where the diagram has no mark |
| `delivery_not_in_doc` | warn | a mark for a pair the document does not have |
| `delivery_misplaced` | warn | a mark drawn away from what it says it moves |
