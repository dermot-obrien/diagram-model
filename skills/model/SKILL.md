---
name: model
description: Treat a diagram and a document as two views of one model of boxes and lines. Extract a model from Markdown tables, draw.io, JSON or YAML; emit it to any of those; validate one representation against another to catch a re-pointed arrow or an undrawn row; overlay a controls-and-guardrails table on the diagram as badges, catalogued or local; and render draw.io layers to SVG, PNG or PDF. Use when asked to generate a diagram from a table, check a diagram matches its document, export a diagram, list a diagram's layers, convert a model between formats, show which controls apply where on a diagram, or trace which patterns a composite pattern's scenarios run.
license: CC-BY-4.0 AND Apache-2.0. Content under CC BY 4.0, code under Apache-2.0; see LICENSE and NOTICE.
compatibility: Python 3.9 or newer; Python 3.11 or newer to read a binding file. Rendering needs draw.io desktop installed (the installed build, not the portable exe). Reading YAML needs PyYAML; writing YAML needs nothing.
metadata:
  last_modified: "2026-12-06"
  version: "0.14.1"
  homepage: https://github.com/dermot-obrien/diagram-model
  x-skill-requires: ""
  x-derived-from: "https://github.com/dermot-obrien/ai-assisted-work/tree/ac5c7ecfc3f7872737b5760906350efaa4441470/skills/model"
---

# model

One model, several representations. Markdown tables, a draw.io diagram, JSON and YAML are projections of the same boxes and lines, and this skill moves between them and checks that they agree.

Nothing here knows what the boxes mean. An architecture pattern, a network topology, a process flow and a data lineage are all the same shape. Domain vocabulary lives in the project's binding file, never in the skill.

## Which representation owns what

| Representation | Owns | Why |
|---|---|---|
| Markdown tables | What exists, and what connects to what | The document is the thing people read and review |
| draw.io | Geometry: position, routing, styling | Nothing else can hold layout, and layout is human judgement |
| JSON, YAML, CSV | Nothing | Derived projections, for tooling and for diffing |

Do not maintain two sources. Derive the others.

## Commands

Run from the skill directory. No installation is needed; `bin/model.py` puts `src` on the path itself.

```bash
python bin/model.py doctor           [--skill NAME] [--doc FILE] [--json]
python bin/model.py extract <file>   --format json|yaml|csv [--out FILE]
python bin/model.py emit    <file>   --to drawio|markdown|json|yaml|csv --out FILE [--force]
python bin/model.py validate <file>  [--against OTHER] [--json] [--fail-on error|warn|never]
python bin/model.py composition <doc> [--json]
python bin/model.py sync <doc> <drawio> [--prune] [--dry-run] [--adopt] [--json]
python bin/model.py rename  <doc> OLD NEW [--drawio FILE] [--dry-run]
python bin/model.py restyle <doc> <drawio> [--force] [--dry-run]
python bin/model.py scan    <folder> [--recursive] [--json] [--fail-on error|warn|never]
python bin/model.py render  <drawio> --out FILE [--format svg|png|pdf|jpg] [--layer NAME ...] [--theme light|dark|auto] [--no-regions] [--transparent] [--scale N] [--width PX] [--drawio-bin PATH] [--timeout S]
python bin/model.py layers  <drawio> [--json]
python bin/model.py animate <doc>    [--out FILE] [--image PNG|SVG] [--render auto|always|never] [--accent #RRGGBB] [--interval S] [--force]
python bin/model.py controls-view <doc> [--out FILE] [--image PNG|SVG] [--render auto|always|never] [--force] [--panel]
python bin/model.py risks-view    <doc> [--out FILE] [--image PNG|SVG] [--render auto|always|never] [--force] [--panel]
python bin/model.py delivery-view <doc> [--out FILE] [--image PNG|SVG] [--render auto|always|never] [--force] [--panel] [--period P | --by P]
python bin/model.py stamp   <image>  --diagram DRAWIO [--layer NAME ...] | --check
python bin/model.py drawio           # where draw.io desktop is; exit 1 if it is not installed
```

Every command that reads a binding file takes `--config FILE`. The [command reference](https://github.com/dermot-obrien/diagram-model/blob/main/docs/commands.md) has every flag, and [troubleshooting](https://github.com/dermot-obrien/diagram-model/blob/main/docs/troubleshooting.md) every message and rule with its fix.

`extract`, `emit` and `validate` take any representation and work it out from the extension.

Exit codes: 0 success, 1 validation failed at or above the threshold, 2 usage or input error, 3 an external tool was missing or failed.

## Several models in one folder

A document declares its diagram in front matter. That declaration is what makes the two a pair, so a folder can hold several models side by side, such as a pattern and two alternative views of the same space:

```yaml
model:
  diagram: components.drawio
```

`scan <folder>` finds every document that declares one, validates each against its diagram, and lists the views a publish step renders: `<stem>.svg` for the structure layer and `<stem>-s1.svg` onward for each scenario layer, so two models never write the same file. `validate <doc>` uses the declared diagram when `--against` is not given. Documents that declare nothing are listed as skipped, not guessed at.

## Composite structure of a building block

A document with `model.kind: composite-structure` draws one block's parts inside a boundary, with numbered port squares (filled dark when provided, white when required) and an optional Internal Connections subsection. Rules `composite_boundary`, `composite_part` and `composite_port`. Read [references/composite-structure.md](references/composite-structure.md).

## Local and catalogued identifiers

A model can mix identifiers the catalogue knows with local ones for boxes it does not know yet. The binding says what a local id looks like: `local_pattern = '[0-9]{1,3}'` makes them plain numbers, `01 Gateway`, which is the usual choice; `local_prefix = "LOC-"` reserves a prefix instead. A local id must lead its table cell, so a number inside a name, as in `Office Suite 365`, is never read as one.

| Identifier | Checked for | draw.io attribute |
|---|---|---|
| Local, `01` | Unique within the document; a row in the mapping table, if the document keeps one | `local_attr`, default `local_id`. Its cell id is `local-01`, because draw.io's own cells `0` and `1` would otherwise collide with local nodes `0` and `1` |
| Catalogued, `ABB-901` | Present in the declared catalogue | The `node_id_attrs` entry named for its prefix, so `SBB-911.1` goes in `sbb_id` |
| Neither | Reported as `id_unmatched`, never dropped | none |

Local ids are scoped to their document; `scan` reports them as `doc.md#01`. The mapping is implicit: a catalogued id is its own mapping, and a local id is unmapped. A document may still say what a local node realises or partly covers in a `## Catalogue Mapping` table, which a composite pattern can use to join a local box to another pattern's catalogued one; every row it has is checked, and a repository that wants every local node mapped sets `mapping_missing` to `warn`:

| Local ID | Maps To | Relationship |
|---|---|---|
| 01 | ABB-909 RAG Pipeline | partial |
| 02 | gap | gap |

The relationship is one of `realises`, `partial` or `gap`. A gap names no target, anything else names a catalogued one, and a local node that realises a block drawn beside it is flagged, because that is one concept drawn twice.

When the catalogue gains the entry, `rename <doc> 01 ABB-910` promotes it: the identifier in the document, the attribute on the shape, the cell id and every reference to it, overlay assertions and labels. Front matter is never touched, and a plain-number id is replaced only where it leads a table cell, so the same number in prose or a date is left alone. The mapping row goes, because a catalogued node is its own mapping. It refuses to rename onto an id already in use. The same command replaces one catalogued box with another, `rename <doc> ABB-024 SBB-024.1`, such as an abstract building block with the concrete one chosen to realise it; the box's ports, below, stay as they are.

## Ports

A connection may name a Provider Port and a Consumer Port (`source_port` and `target_port`). Squares show at least two digits (`P1` as `01`); extra shapes are marked `copy="1"`, and `sync` puts a shape left on the wrong layer back. Read [references/ports.md](references/ports.md).

## Abstraction, derived rather than declared

`validate` reports how abstract a model is from its boxes (conceptual, logical, physical or mixed) rather than from a field anyone maintains. Read [references/abstraction.md](references/abstraction.md).

## Bringing a hand-drawn diagram into a model

`sync --adopt` tags unidentified shapes whose label names a row, instead of drawing new shapes beside them. Run it with `--dry-run` first. Read [references/adopt.md](references/adopt.md).

## The conventions that make it work

Identifiers go on the `<object>` wrapper, never on the mxCell id. draw.io regenerates mxCell ids on copy, paste, duplicate and id collision, while custom attributes are part of the cell's user object and are cloned with it. That is what lets a shape be matched to a table row across edits. It also means a copy-pasted shape keeps its identifier, so duplicate detection is mandatory rather than optional.

Scenarios are layers, not pages. Duplicating a page regenerates every mxCell id, so overlay arrows stop referencing the real shapes, and it clones every identifier so a reader sees each node once per page.

Overlay arrows point at the real structure shapes. That makes the overlay part of the graph rather than a picture laid on top of it, and it is what lets validation catch an arrow that was re-pointed without its metadata following.

## Procedure

### Generating a diagram from a document

1. Check the document has the tables the config declares. Run `extract` first and read the summary; if the node or edge count is zero, the section headings or column names do not match the config.
2. `emit --to drawio`. It refuses to overwrite an existing diagram, because doing so would discard the author's layout. Use `--force` only when you mean to start again.
3. Open the result and arrange it. Generated layout is a mechanical grid: every box and arrow is present and correctly identified, but the routing will overlap and the labels will collide. Arranging it is the author's job.
4. Re-run `validate <doc> --against <drawio>` after any edit to either side.

A generated diagram labels catalogued boxes with their identifiers (`label_ids`), draws the house style in the binding's palette (neutral by default; `[palette]` sets each colour role, or points `file` at the organisation's own palette), and adds a one-row `KEY` panel. `restyle` brings generated styles to `[style]` and `[palette]` without moving anything. Read [references/house-style.md](references/house-style.md).

### Checking a diagram against its document

```bash
python bin/model.py validate doc.md --against components.drawio
```

Report what it finds. The findings that matter most are the ones nobody can see by looking: an edge wired differently in the two representations, an overlay step whose asserted endpoints disagree with its real ones, and an identifier that appears twice.

### Rendering

```bash
python bin/model.py layers components.drawio
python bin/model.py render components.drawio --out scenario-1.svg --layer Structure --layer "S1 Happy path"
```

Layers are addressed by name, not index, because indexes shift when someone reorders them. Prefer SVG. The draw.io CLI changes flags between releases, so the skill probes the installed build and passes only what it accepts; if rendering fails, check the draw.io version before suspecting anything else.

Without draw.io desktop, `render` uses the browser engine in [references/render-browser.md](references/render-browser.md): draw.io's viewer in a headless Edge or Chrome through Playwright.

An SVG is pinned to the light colour scheme on a white background by default. draw.io on its own writes colours that follow the viewer's system setting on a transparent background, so a diagram embedded in a document or a slide turns dark on a dark-mode machine while the page around it stays light. `--theme dark` pins the dark scheme, `--theme auto` keeps draw.io's behaviour, and `--transparent` keeps the background transparent.

Every render also writes `<image>.render.json` beside the image: the source diagram relative to the image, a SHA-256 of it with line endings normalised, and the layers. A consumer, such as markdown-deck, compares the fingerprint with the diagram as it is now and reports the image as stale when they differ, naming the command that re-renders it. Commit the record with the image.

### Animating the scenarios

`animate` writes a self-contained page that steps through each scenario on the structure view. It uses a current rendered view when one matches, and draw.io only when it must. A view stamped before the diagram had a key still matches. Read [references/animate.md](references/animate.md).

### Composing patterns

A composite pattern's scenario steps run other patterns' flows, its participating patterns, through an optional `Uses` column: `PAT-905 S1`, optionally with a role binding, `PAT-905 S1 (01=ABB-901)`, or `TBD <name>` for one not yet written. A scenario may declare where its flow starts and finishes with `Start: <box>` and `Finish: <box>` lines under its heading. The constructs are BPMN 2.0.2's call activity and start and end events and UML 2.5.1's collaboration use and ports.

`validate` resolves the composition (rules `uses_invalid`, `uses_step_endpoints`, `participant_missing`, `participant_scenario_missing`, `participant_binding`, `composition_cycle`, `participant_unapproved`, `scenario_start_finish` as errors; `participant_join`, `participant_open`, `participant_ambiguous`, `step_uses_mismatch` as warnings), `composition <doc>` prints the tree, `emit` and `sync` keep a `Participating patterns` layer of dashed regions that `render` includes with the structure unless `--no-regions`, and the walkthrough drills into each participating pattern's own. Read [references/composition.md](references/composition.md) before writing or checking a composite pattern: it has the syntax, where participating patterns are found, every rule, and the diagram and walkthrough conventions.

### Linking boxes to their pages

A box whose id the workspace declares can link to that item's page: `[model] link_site` and `link_target` (`new` or `same`), and `[[links]]` rules of `match`, optional `locate`, `href` (with `{id}`, `{site}`, `{located}`, `{rel}`) and optional `target`, tried in order. Local ids never link; a rule that matches but finds nothing is `link_unresolved`, a warning. The walkthrough gets a hotspot on each linked box and linked names, and `emit` and `sync` set draw.io's `link`. `doctor --doc <file>` shows what resolves. [references/links.md](references/links.md) has the detail.

### Controls and guardrails overlay

`controls-view` draws `[markdown.controls]` as badges on a Controls layer, catalogued or local. `sync` adds and removes badges and never moves one an author has placed. Read [references/controls.md](references/controls.md).

### Risks overlay

`risks-view` draws `[markdown.risks]` as red badges on a Risks layer and checks that controls mitigate them. Read [references/risks.md](references/risks.md).

### Delivery overlay

`delivery-view` draws `[markdown.delivery]`, the increments that move the design, as indigo marks on a Delivery layer, for one period (`--period`) or as the plateau at a period's end (`--by`). Read [references/delivery.md](references/delivery.md).

### Working without draw.io desktop

Rendering needs draw.io desktop; nothing else does. Where it is not installed, the views are exported by hand, from draw.io desktop or from draw.io online, and committed beside their diagrams:

1. Open the `.drawio`, show only the structure layer (the first, usually named Structure), and export it as SVG to `<stem>.svg` beside the diagram, the name `render` would give it.
2. Record what it shows, so it is checked like a rendered view from then on:

   ```bash
   python bin/model.py stamp components.svg --diagram components.drawio --layer Structure
   ```

3. Commit the diagram, the SVG and its `.render.json` together.

`stamp --check <image>` exits 0 when the record still matches the diagram, so a build can refuse a view that was not re-exported after the diagram changed. markdown-deck reads the same record, warning on a stale image and failing under `CI`.

## Configuration

`.agents/skill-bindings.toml`, found by searching upward from the input file, or passed with `--config`. `model.toml` is still recognised as an alias. One file binds the whole skill suite to the host repository's layout.

Run `doctor` before anything else. It resolves every binding to an absolute path, verifies the ones that must exist, and exits non-zero if any do not. `--skill NAME` checks a sibling skill's `inputs.toml` contract instead of this skill's own, so a prose skill can declare what it needs without shipping a runtime.

A path binding may carry a `{placeholder}`, such as `planning/{quarter}/basis.csv`, when one binding covers many runs. Only the skill that owns the placeholder can fill it, so `doctor` checks the directory in front of the first placeholder and leaves the rest to that skill.

Relative paths anchor to the directory holding the binding file, never to the working directory, so a binding means the same thing wherever it is run from. `bindingsVersion` is refused if its major is one this skill does not understand: a silently misread binding is worse than a stopped run.

With no binding file, identifiers go in the draw.io attributes `node_id` and `edge_id`. The [configuration reference](https://github.com/dermot-obrien/diagram-model/blob/main/docs/configuration.md) lists every key with its default.

It declares the draw.io attribute names, the Markdown table contract as section and column names, optional catalogue files to check identifiers against, each with an optional `level` of `conceptual`, `logical` or `physical` for the derived abstraction, and a severity for each rule. `examples/model.toml` is a complete worked example. With no config at all, conventional headings such as `## Components` and `## Connections` (or `## Interfaces`, its earlier name) work out of the box. A bound column may name alternatives, `edge = "Connection|Interface"`: a row is read by whichever it has, and `emit` writes the first. A table's `order`, such as `["id", "target", "source", "label"]`, sets the order `emit` writes its columns in, which is how a Connections table puts Consumer before Provider; reading matches columns by header, never by position.

A declared catalogue that cannot be read is an error, not an absence. Skipping it silently would turn `not_in_catalogue` into a no-op exactly when the binding is wrong, which is the moment it most needs to speak up.

Composing patterns adds `patterns_root`, `pattern_id` and `approved_statuses` to `[model]`, the `uses` scenario column, and the rules listed in references/composition.md; `[[links]]` and `link_site` and `link_target` are in references/links.md; `[markdown.controls]`, a catalogue's `entity` and the `control_*` rules are in references/controls.md; `[markdown.risks]` and the `risk_*` rules are in references/risks.md; `[markdown.delivery]` and the `delivery_*` rules are in references/delivery.md. `contract <file>... [--type NAME] [--near DIR]` checks a document or template has, for each entity, one of the sections the binding reads it from, with its table and columns, without looking at its rows: run it on a template before anyone writes from it. A repository's pattern types, `[suite.pattern.types.<name>]` with `label`, `idSeries` and `physical`, make `validate` check a document's boxes against its type (`pattern_type_physical`, `pattern_type_series`, `pattern_type_unknown`), and front matter `implements: [AP-004]` is checked for a document (`implements_missing`); docs/configuration.md has both.

The rules added for local identifiers are `id_unmatched`, `id_attr_mismatch`, `mapping_missing` (off by default), `mapping_unknown_local`, `mapping_invalid`, `mapping_not_in_catalogue` and `mapping_duplicates_node` (warn).

Every rule has a severity of `error`, `warn` or `off`. Set an unhelpful rule to `warn` rather than abandoning the tool: a rule that is right for a new diagram is often wrong as a hard failure across an existing estate.

## Reporting back

Give the counts from the summary line, name the findings by rule, and say which file each side of a disagreement favours. Never report a render as successful without checking the output file exists and is non-empty; some draw.io releases print an error on success and a success on failure.

## Library use

`from model import load, drawio, markdown, serial, validate` works if `src` is on the path. `load(path, cfg)` returns a `Model` of `nodes`, `edges`, `groups` and `scenarios`.
