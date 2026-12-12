---
sidebar_label: Risks
status: Draft
version: "0.1"
last_modified: 2026-11-28
author: "Dermot O'Brien"
provenance:
  origin: ai-generated
  review_state: ai-raw
---

# Risks

Controls say what is done and how it is evidenced, not why. A model's risks say why: a Risks table in its document, drawn as a second overlay of badges beside the controls, and joined to the controls by their Mitigates column. It reuses the controls machinery throughout (see [controls.md](controls.md)); only what differs is here.

## The table

Bind it in `[markdown.risks]`, or rely on the defaults:

```toml
[markdown.risks]
section       = "Risks"
local_pattern = 'LR-[0-9]{2,3}'      # risks local to one document (the default)
id_pattern    = ''                   # catalogued risk ids, none by default
columns       = { id = "Risk", name = "Description|Risk", applies = "Arises at", source = "Source" }
layer         = "Risks"
```

| Risk | Description | Arises at | Source |
|---|---|---|---|
| LR-01 | Prompt injection overrides the directive | P01, P04, 03 Context | OWASP T6; LLM01:2025 |
| LR-02 | Tool misuse beyond the task's intent | P02, 04 Tools | OWASP T2; LLM06:2025 |

Arises at is read like a control's applies-to cell: parts, boundary ports and connections by id among any prose, and naming none puts the risk in the system-wide tray. Source is kept as text and shown in the risks view and the walkthrough. A catalogued risk id needs an `id_pattern` and a catalogue declared with `entity = "risk"`; the draw.io attributes are `risk_id`, `local_risk_id` and `applies_to`.

## Mitigates

The controls table's `Mitigates` column (`columns.mitigates`, default `Mitigates`) names the risks each control mitigates, anywhere in the cell: `LR-01, LR-03`. `emit` writes the column only when the document has risks.

## The overlay and the views

`emit` and `sync` keep a hidden `Risks` layer reconciled exactly as the Controls layer: a badge per (risk, target) pair, removed when the document drops the pair, geometry kept for every surviving one. Risk badges are solid red pills with no outline, local and catalogued alike, so they never pass for controls. A risk badge on a box sits just outside its right side from the top corner; on a boundary port it sits beside the port, the side away from the controls; on a line, above its midpoint; system-wide risks take a tray one row below the controls tray.

`scan` lists `<stem>-risks.svg`, marked `composed`, and `risks-view <doc>` writes it from the current structure view without draw.io, the diagram with its risk badges and no list (`--panel` adds a panel listing every risk with its source and the controls that mitigate it), and a render record naming the Structure and Risks layers. `animate` adds a Risks tab beside Controls; `#risks` opens it and `#LR-01` opens one risk.

## Rules

| Rule | Default | When |
|---|---|---|
| `risk_unmatched` | warn | a row in a numbered risks table whose Risk cell holds no id |
| `risk_duplicate_id` | error | the same risk twice in the document |
| `risk_not_in_catalogue` | error | a catalogued risk absent from every risk catalogue |
| `risk_attr_mismatch` | error | a local risk id in `risk_id`, or a catalogued one in `local_risk_id` |
| `risk_unknown_target` | error | a badge whose `applies_to` is not a box, line or port on the diagram |
| `risk_not_in_diagram` | warn | the document places a risk where the diagram has no badge |
| `risk_not_in_doc` | warn | a badge for a pair the document does not have |
| `risk_misplaced` | warn | a badge drawn away from what it says it applies to |
| `risk_unmitigated` | warn | a listed risk no control's Mitigates names; record an accepted gap in the prose |
| `control_mitigates_unknown` | warn | a Mitigates id that is not in the Risks table |
| `control_without_risk` | warn | a control that mitigates none of the listed risks; checked only when the document lists risks |

The badge reach for `*_misplaced` grows with the number of badges on the same target, since they fan out from it.
