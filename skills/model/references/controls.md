# Controls and guardrails

A model's controls are a table in its document and an overlay of badges on its diagram, like a threat-model overlay on a reference architecture: each control's id is drawn on every box and line it applies to, and in a system-wide tray below the structure when it names none.

## The table

Bind it in `[markdown.controls]`:

```toml
[markdown.controls]
section       = "Controls and Guardrails"
id_pattern    = 'C-[A-Z]*[0-9]{3}'     # catalogued controls
local_pattern = 'LC-[0-9]{2,3}'        # controls local to one document
columns       = { id = "Control", name = "Description|Control", applies = "Enforcement point" }
layer         = "Controls"             # the draw.io layer the badges sit on
```

Defaults: section `Controls`, columns `Control`, `Description|Control`, `Applies To` and `Mitigates` (the risks it mitigates, see [risks.md](risks.md)), layer `Controls`, `id_pattern = 'C-[A-Z]*[0-9]{3}'`, `local_pattern = 'LC-[0-9]{2,3}'`. The draw.io attributes are `control_id`, `local_control_id` and `applies_to`, and can be renamed with `id_attr`, `local_attr` and `applies_attr`.

The id is alone in the Control column and the statement in Description:

| Control | Description | Enforcement point |
|---|---|---|
| C-009 | Audience-bound tokens; no pass-through | Gateway configuration, SBB-018.2 |
| LC-01 | Records are signed before they are stored | 02 Store; IF-03 |
| LC-02 | All access revocable in one step | Vendor admin console |

The name binding `Description|Control` also reads a table that has no Description column and leads the Control cell with the id instead, `LC-01 Records are signed`: the text after the id is the statement.

The applies-to cell names boxes and lines by id among any prose. A catalogued id counts wherever it appears, so `Kong gateway (SBB-018.2)` names SBB-018.2. A local box id is usually a plain number, so it counts only where it leads a comma-, semicolon- or slash-separated part of the cell, never inside prose such as `OAuth 2.0`. A row that names nothing the model has applies system-wide.

A table is read only when at least one row leads with an id, so an unnumbered controls table is left alone. In a table that is read, a row with no id is reported as `control_unmatched`.

## Badge label and status colour

Two optional bindings change how a badge looks without changing what it is:

```toml
[markdown.controls]
columns       = { id = "Control", name = "Description|Control", applies = "Enforcement point", status = "Audit status" }
label_strip   = 'SEC:'     # a regex matched at the start of the id, removed from the badge's label
status_styles = { FAILED = "fillColor=#B91C1C;strokeColor=#B91C1C;fontColor=#FFFFFF", COMPLIANT = "fillColor=#2E7D32;strokeColor=#2E7D32;fontColor=#FFFFFF" }
```

`label_strip` shortens the label only: a badge for `SEC:GSC-001` reads `GSC-001`, and its id attribute, tooltip and link keep the full id. `status_styles` colours a badge by its row's status cell: the first key the status contains, case-insensitively and in the order written, gives the style fragment that replaces the badge's fill, stroke and font colours, and the status is added to the tooltip. A row with no status, or one no key matches, keeps the default style. Sync recolours a badge in place when its status changes, and the controls view and the walkthrough draw the same label and colours.

## Global and local controls

The same split as boxes:

| | Catalogued | Local |
|---|---|---|
| Matches | `id_pattern` | `local_pattern` |
| Checked against | catalogues declared with `entity = "control"` | nothing; scoped to its document |
| Links | through the `[[links]]` rules, like a box | never |
| Drawn as | a dark badge, white text | a white badge with a light grey outline, dark text |
| draw.io attribute | `control_id` | `local_control_id` |

```toml
[[catalogues]]
path   = "../governance/controls.csv"
column = "id"
entity = "control"
```

A catalogue's `entity` defaults to `node`. Boxes are checked against node catalogues and controls against control catalogues, so one register never vouches for the other's identifiers.

When a control is catalogued, `rename <doc> LC-01 C-042 --drawio <diagram>` promotes it in the document and moves the id on every badge to `control_id`; the next `sync` restyles the badges without moving them.

## The overlay

`emit` and `sync` keep one layer, named by `layer`, hidden like the scenario layers. Each badge is an `<object>` carrying its control id, `applies_to` (the box or line id, empty in the tray), the control's name as its tooltip, and a draw.io link for a catalogued control a link rule resolves.

Sync reconciles rather than rebuilds. The document decides which (control, target) pairs exist; the author decides where each badge sits:

- a new pair gets a badge: on a box, along its bottom edge from the right, wrapping upwards; on a line, at the midpoint between its boxes; system-wide, in a tray below everything on the structure layer
- a pair the document no longer asks for loses its badge
- a surviving badge keeps its geometry; its label, tooltip, link, style and id attribute are brought into line

`scan` lists the layer as a view, `<stem>-controls.svg`, marked `composed`:

```bash
python bin/model.py controls-view index.md
```

It needs no draw.io. It takes the current structure view (`<stem>.svg` or `.png`, rendered or stamped, as `animate` does) and draws every badge where the diagram puts it, and the system-wide controls, which have no box, in a labelled row under it. The view is the diagram alone, so it can be shown as large as possible; the document's table names each control, and a deck names them under the diagram with `deck:image ... list="Controls and Guardrails"`. A badge placed past the structure view's edge widens the canvas rather than being cut off. `--panel` adds a panel on the right listing every control by id and name, for a view shown without its table. A render record naming the diagram and the Structure and Controls layers is written beside it, so markdown-deck reports it stale when the diagram changes. The view also reads the document, which the record does not cover, so a publisher recomposes it on every run; the output is deterministic.

To put it in a deck, add a whole-slide image before the controls section, just before its `deck:slide` tag, so the view is shown before the table (a slide's place in the deck is where its tag sits); on the page, put the image between `deck:skip` tags before the table:

```markdown
<!-- deck:image src="./components-controls.svg" title="Controls and Guardrails: where they apply" header="true" list="Controls and Guardrails" -->

<!-- deck:slide label="Controls and Guardrails" -->
```

The risks view, `<stem>-risks.svg`, goes the same way before the risks table.

With draw.io desktop, `render components.drawio --out view.svg --layer Structure --layer Controls` draws the layer as draw.io does instead, without the strip.

## The walkthrough

`animate` adds a Controls tab beside the scenarios, and runs for a document with controls and no scenarios. Every badge is drawn on the structure view, and the system-wide ones sit in a tray below it. Selecting a control, from the list or a badge, shades everything but the boxes it applies to and shows its name and enforcement point. `#controls` opens the tab and `#LC-01` opens one control. Arrow keys move through the list and Escape clears it.

## Rules

| Rule | Default | When |
|---|---|---|
| `control_unmatched` | warn | a row in a numbered controls table whose Control cell holds no id |
| `control_duplicate_id` | error | the same control twice in the document |
| `control_not_in_catalogue` | error | a catalogued control absent from every control catalogue |
| `control_attr_mismatch` | error | a local control id in `control_id`, or a catalogued one in `local_control_id` |
| `control_unknown_target` | error | a badge whose `applies_to` is not a box or line on the diagram |
| `control_not_in_diagram` | warn | the document applies a control where the diagram has no badge |
| `control_not_in_doc` | warn | a badge for a pair the document does not have |
| `control_misplaced` | warn | a badge more than 48 units from the box it says it applies to |

`control_misplaced` is the overlay's equivalent of an arrow re-pointed without its data following: a badge dragged onto the wrong box still names its old one.
