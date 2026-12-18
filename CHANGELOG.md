<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Changelog

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Semantic versions, with the contract defined as: MAJOR for a changed skill `name`, a removed command, a changed CLI interface or a changed model schema; MINOR for new commands, adapters or rules; PATCH for wording and fixes.

## [0.14.2] - 2026-12-19

### Fixed

- `sync` removes only the layers it owns. It used to delete every top-level layer whose id starts `lyr-` before rebuilding the scenario layers, so a layer an author drew with such an id was lost and the cells on it were left without a parent; `--dry-run` did not report it. Now only the layer of a scenario the document no longer has is removed, and `sync` reports it as `remove scen`, or as `skip scen` and keeps it when an author's cells are still on it. Every other layer, whatever its id, is left as it was, with everything on it.
- Scenario layers and the `Participating patterns` layer keep their place in the layer order, their name and whether they are shown, instead of being recreated hidden at the top or just above the structure at every `sync`. A `Participating patterns` layer that still holds an author's cells stays when nothing is composed.

## [0.14.1] - 2026-12-19

### Fixed

- Box ids may be namespaced ids from another catalogue (`ent:ABB-EII-001`), in role bindings (`02=ent:ABB-EII-001`) and in the ids read from prose, so a pattern can bind to a building block another catalogue owns.

## [0.14.0] - 2026-12-17

### Added

- A Delivery overlay. `[markdown.delivery]` reads a Delivery table of increments (`Increment`, `Capability`, `What it moves`, and optional `Moves` and `Period` columns), and `emit` and `sync` keep a Delivery layer of indigo marks beside the Controls and Risks layers, one per increment and target, each carrying its period and capability. An increment that names no box or line, as on a building block's own page, goes in a third tray row. A table that says `none yet` draws no layer. Rules `delivery_unmatched`, `delivery_duplicate_id`, `delivery_not_in_catalogue`, `delivery_attr_mismatch`, `delivery_unknown_target`, `delivery_not_in_diagram`, `delivery_not_in_doc` and `delivery_misplaced`, and a catalogue `entity = "delivery"`. See `references/delivery.md`.
- `delivery-view` composes the delivery view without draw.io: every increment, one period's with `--period`, or the plateau at a period's end with `--by`. `scan` lists `<stem>-delivery.svg`.
- `placements` takes a `lane`: controls along a box's foot, risks down its right side, delivery down its left side.

## [0.13.0] - 2026-12-13

### Added

- A palette. The house style is drawn in colour roles (`accent`, `primary_fill`, `primary_stroke`, `secondary_fill`, `secondary_stroke`, `flow`, `region`, `risk`, `alert`, `highlight`), and the skill ships a neutral palette in `assets/palette.toml`. A binding's `[palette]` sets any role, directly or through `file`, a palette of its own beside the binding, so an organisation's colours live in its own repository. `emit`, `sync`, `restyle`, `controls-view`, `risks-view` and `animate` all draw in it, and `animate --accent` defaults to the `highlight` role. A `[style]` string may name a role in braces, `fillColor={primary_fill}`, so a style the binding adds follows the palette.
- `[style] key_group_<group>_logical` names a group's dashed variant in the key, so two groups' logical boxes are not both labelled `key_logical`.

### Changed

- The default colours are neutral greys in place of teal, orange and navy. A diagram drawn in the earlier colours takes the palette at its next `sync` or `restyle`. To keep the earlier look, set the roles to their earlier colours in `[palette]`: `accent = "#002F6B"`, `primary_fill = "#E0EFF2"`, `primary_stroke = "#0B909F"`, `secondary_fill = "#FFF4E5"`, `secondary_stroke = "#ED6B06"`, `flow = "#0F766E"`, `region = "#B4A5E0"`.

## [0.12.0] - 2026-12-12

### Added

- Composite structure (`model.kind: composite-structure`): parts plus boundary ports drawn as numbered squares, filled dark for a provided port and white for a required one. An author may move a port's `side`; its label stays put. An optional Internal Connections subsection takes `flow`, `request` and `secondary` kinds, with a composite key. Rules `composite_boundary`, `composite_part` and `composite_port`.
- Ports on connections. Edge tables may name a `Provider Port` and a `Consumer Port` (roles `source_port` and `target_port`). A port square is the smallest that holds its number, at least two digits, so `P1` shows as `01`. An extra shape of a box or a port is marked `copy="1"`, and a shape dropped on the wrong layer is recovered onto the one it belongs on.
- House style. A catalogued box is labelled with its identifier above its name (`[model] label_ids`), and a one-row `KEY` panel sits under everything drawn, one swatch for each kind present. `restyle` brings generated styles to the binding's `[style]` without moving anything.
- Control and risk overlays. `controls-view` and `risks-view` compose a badge layer from `[markdown.controls]` and `[markdown.risks]`. The controls live in `src/model/controls.py`; the table syntax and rules are in `references/controls.md` and `references/risks.md`.
- A browser renderer, `scripts/render-browser.mjs`. When draw.io desktop is absent, `render` draws with draw.io's own viewer in a headless Edge or Chrome through Playwright, with the same layers, theme and render record.
- Local-identifier and mapping rules, `sync` handling of generated labels, and animation of port steps.

## [0.9.2] - 2026-10-18

### Fixed

- `contract` treats the tables bound to one entity as alternatives, as `extract` does. It required every bound section in every template, so one binding file serving patterns (Building Blocks, Interfaces) and use cases (Participants, Interactions), as the use-case skill tells a repository to bind them, failed every template with `contract_section`, and so did a legacy heading or column bound beside the current one. A template now needs one section per entity, and each section it has needs the columns of one of the bindings that read it. An entity with none of its sections is one error that names them all.

## [0.9.1] - 2026-10-17

### Fixed

- The walkthrough's `back` query parameter is resolved as a URL against the page and taken only when it has the page's own scheme and origin. The earlier check rejected a scheme prefix and a leading slash by pattern, which a browser's own URL parsing could get past (leading whitespace, or a tab inside `javascript:`), and code scanning reported the `B` key and the back link as a client-side redirect and cross-site scripting on every generated page.

## [0.9.0] - 2026-10-15

### Added

- A register of pattern identifiers, `[model] register` or `[suite.pattern] register`: a CSV whose `id` column (else its first) holds a pattern's identifier and whose `path` column holds its folder or document, relative to the register. Composition looks a participating pattern up in it before searching `patterns_root` or the folders above, so patterns can sit in category folders at any depth and be found without a scan. A row whose path does not exist is passed over and the search runs as before. `doctor` reports the register as `composition.register` and fails if the file is missing.
- Pattern types, `[suite.pattern.types.<name>]` with `label`, `idSeries` and `physical` (`none`, `some`, `most`, `all`): what a repository calls its kinds of pattern, such as a technology-agnostic architecture pattern and a technology-specific reference architecture. A document's type is its front matter `pattern_type`, else the type whose series its identifier carries. New rules `pattern_type_physical`, `pattern_type_series` and `pattern_type_unknown`. A document of no bound type is not checked.
- `contract <file>... [--type NAME] [--near DIR]`: whether documents or templates have the structure the binding reads, every bound section, table and column and a scenario heading and steps table, so a repository can replace a shipped template with its own and know it still fits. With `--type`, also the H1's series.
- Front matter `implements: [AP-004]`, the patterns a document makes concrete, each looked up as a participating pattern is; `implements_missing` when one has no document.

## [0.8.2] - 2026-09-30

### Fixed

- `scan` reads each document with the binding file nearest to that document, not the one nearest the scanned folder. A scan started above a binding file, or across several repositories, no longer reports "is not an identified node" for boxes its own binding identifies. `--config` still applies one binding file to every document.

## [0.8.1] - 2026-09-30

### Added

- User documentation in `docs/`: a quick start, run end to end on Windows in PowerShell and Git Bash, from an empty folder to a checked diagram, a rendered view and a walkthrough; concepts; a configuration reference of every binding key, front matter key and environment variable with its default and precedence; a command reference of every command and flag; troubleshooting keyed to each message and rule id; and the examples. The README keeps installation, a short quick start and an index of the docs, with the install folders set out per agent. `SKILL.md` links the references.

### Fixed

- With no binding file, `node_id_attrs` defaulted to `id`, the attribute draw.io itself uses on an `<object>`, so `emit --to drawio` wrote a diagram with a duplicate attribute that no XML parser reads, and a diagram could not have been read with that default either. The default is now `node_id`.
- A document saved with a UTF-8 byte order mark, as Windows PowerShell 5.1 writes one, had its front matter ignored, so its declared diagram, title and status were silently lost. Documents are read with the mark stripped.
- `animate` refused a freshly emitted diagram whose boxes sit in one row: draw.io's export adds a one-unit border for the outer strokes, and on a wide, flat view that alone moved the proportions past the tolerance. The border is now allowed for.
- `--config` help named `model.toml`; it names the binding file.
- The README's worked example passed `--against /dev/null`, which fails; its subtree install put the whole repository, not the skill, under the prefix; and its example catalogue path resolved inside `.agents/`. All three are corrected in the docs.

## [0.8.0] - 2026-09-30

### Added

- Composing patterns. A scenario step's optional `Uses` cell runs a scenario of another pattern, `PAT-905 S1`, or marks an open participating pattern, not yet written, `TBD <name>`. The pattern holding such steps is a composite pattern, and each participation step stands for the participating pattern's whole flow: its Actor and Target, both required, are where that flow enters and leaves, and its Interface is optional. `Step.uses` carries it, serialised when set. Steps without Uses and documents without the column are unchanged.
- The header is the scenario column contract's `uses`, default `Uses`. `[model]` gains `patterns_root`, `pattern_id` (default `[A-Z]{2,5}-[0-9]{3}`) and `approved_statuses` (default Final, Approved, Active, Published); `[suite.pattern] patternsRoot`, `approvedStatuses` and then `outputDir` are read when `[model]` sets none.
- A participating pattern is a folder named `<ID>-<slug>` holding `index.md`, or, when no folder is named for the id, a document whose first H1 starts with it, found under the bound root or, unbound, in the folders above the composite pattern.
- Rules `uses_invalid`, `uses_step_endpoints`, `participant_missing`, `participant_scenario_missing`, `composition_cycle` and `participant_unapproved` (errors), and `participant_join`, `participant_open`, `participant_ambiguous` and `step_uses_mismatch` (warnings). The join check matches the participating scenario's first actor to the step's Actor, and its last step's actor or target to the step's Target, by catalogue id directly or through either document's Catalogue Mapping. The approval gate fails an approved composite pattern that rests, at any depth, on an unapproved participating pattern or a `TBD`.
- `model composition <doc> [--json]` prints the composition tree: each participation step, the participating pattern's id, scenario and status, open participating patterns, recursively, with cycles marked. `validate` prints a one-line summary and adds `composition` to `--json`. `doctor` reports the patterns root in use and the approved statuses, and fails on a bound root that does not exist.
- draw.io: the overlay arrow of a participation step carries `uses`, is labelled with what it runs and is drawn heavier and dash-dotted, overridable as `style.flow_uses`. `emit`, `sync` and `validate` handle it.
- The walkthrough draws a participation step as one dash-dotted arrow with a drill-in badge. The badge, a link beside the steps and the D key open the participating pattern's walkthrough at that scenario, by a relative link carrying the way back as `?back=`; that page links back to the composite pattern, and B returns to the step. Any walkthrough opens at `#S1` or `#S1-3`. An open participating pattern has a badge and no link. Still one file that opens from disk, and its script holds nothing a deck's asset scan reads as a file, so a markdown-deck `deck:html` slide embeds it without warnings.
- Grounding: a participation step is BPMN 2.0.2's call activity, and UML InteractionUse (a `ref` fragment) in a sequence diagram; a scenario's declared start and finish are BPMN start and end events, UML 2.5.1 ports; a role binding and a participating pattern's region are UML 2.5.1's collaboration use.
- A scenario may declare `Start: <box>` and `Finish: <box>` on their own lines under its heading, before its steps table, blank lines and narrative allowed. `Scenario.start` and `finish` carry them, serialised when set. Rule `scenario_start_finish` (error): the Start is the first step's actor, the Finish the last step's actor or target, and both are boxes of the pattern. A composite pattern joins to a participating scenario's declared start and finish when it has them, and the composition tree and its JSON (`join`) say which ends were declared.
- Role binding: a parenthesised group of `id=id` pairs directly after the scenario key, `PAT-005 S1 (02=ABB-011, 04=ABB-024)`, maps the participating pattern's boxes to the composite pattern's. `Step.binding` carries it, serialised when set, and the composition JSON includes it. Rule `participant_binding` (error): each left box is in the participating pattern, each right box in the composite, and each box at most once on a side. The join matches through the binding first, which makes local ids joinable across patterns. A TBD with a binding, or a group holding `=` that is not all `id=id` pairs, is `uses_invalid`.
- Participating patterns' regions. `emit` and `sync` keep a `Participating patterns` layer: one dashed, rounded, unfilled region per distinct participating pattern and per open one, labelled with its id and name or `Open: <name>`, carrying `participant`, and enclosing the boxes bound to it with padding that grows per region. Not containers; `sync` recomputes them from the boxes' absolute positions and removes one no step runs. `style.region` overrides the style. `validate` reports a missing or extra region as `step_uses_mismatch`.
- `render` of the structure layer includes the regions layer by default when there is one, and records it; `--no-regions` leaves it out. `animate` accepts a view with or without the regions and measures positions from whichever extent the view shows.
- Links from declared identifiers to their pages. `[model] link_site` and `link_target` (`new`, the default, or `same`), and `[[links]]` rules of `match` (a full-match regex on the id), optional `locate` (a glob relative to the binding file, `{id}` substituted, first match wins), `href` (a template of `{id}`, `{site}`, `{located}` and `{rel}`) and optional `target`, tried in order. Local ids are never linked. Rule `link_unresolved` (warn) when a rule matches but `locate` finds nothing its href needs; an invalid target is a configuration error. The walkthrough draws a hotspot over each linked box, links Actor and Target names in the steps list and the pop-up, and links a participating pattern's id beside its drill-in, all built with `setAttribute` so the page stays embed-safe. `emit` and `sync` set draw.io's `link` and `linkTarget` on a resolved box and remove it when its rule no longer resolves. `doctor` lists the rules, and `--doc` says which of a document's boxes resolve. New module `links.py`.
- `references/composition.md` and `references/links.md` hold the detail of composing and linking; `SKILL.md` summarises both and links them, so it stays within the specification's size guidance that 0.7.1 checks.
- BPMN's call-activity marker: the overlay arrow is labelled `[+] 2: PAT-905 S1` (ASCII, since a boxed-plus glyph falls back to an empty box in draw.io's export), and the walkthrough's drill-in badge, the steps list and the link beside them draw a small boxed plus in SVG and CSS, greyed and without a link for an open participating pattern. The overlay arrow's label has a white background.

## [0.7.1] - 2026-09-30

A patch release: nothing in the skill's behaviour changed. It already conformed to the Agent Skills specification: `skills-ref` reported it valid before this release, and its `SKILL.md` is 195 lines and about 3,600 body tokens.

### Added

- CI runs `skills-ref validate` on the skill, the reference validator of the [Agent Skills specification](https://agentskills.io/specification), pinned to a commit, and fails a `SKILL.md` over the specification's guidance of 500 lines or about 5,000 body tokens.
- The README has an Agent Skills conformance section: what conforming means here, and how to run the same checks locally. CONTRIBUTING lists `skills-ref validate`.
- `bundle.json`, the bundle manifest DD-11 of AI-Assisted Work defines: the `model` skill, its purl, its requirements (none), and `python bin/model.py doctor` as its post-install check, which already meets the contract (exit 0 when the bindings resolve, 1 with one line per problem). The marketplace is its `claude-plugin` adapter.
- CI validates `bundle.json` with `scripts/validate-bundle.mjs`, and runs the check in an empty workspace as an installer would. The validator and the schema are copies from AI-Assisted Work, in `scripts/` and `scripts/vendor/`, so CI needs no network.

## [0.7.0] - 2026-09-29

### Added

- Sibling discovery reads requirements as Package URLs with a range, `pkg:generic/<owner>/<bundle>/<skill> ^0.7.0`, as DD-11 of AI-Assisted Work sets out, as well as the older `name@range`. `requirement_name` is importable. Tests cover both forms.

### Changed

- The skill's identifier is `pkg:generic/dermot-obrien/diagram-model/model`, and releases are tagged `model--v<version>`, named after the skill rather than the repository.
- The marketplace defines one package per skill: install it as `model@diagram-model`, not `diagram-model@diagram-model`. CI checks each skill's versions agree.

## [0.6.0] - 2026-09-29

Extracted from AI-Assisted Work, where it was `skills/model`, into its own repository, https://github.com/dermot-obrien/diagram-model, so it can be installed and used without that framework. The `pattern` skill, in https://github.com/dermot-obrien/architecture-pattern, and the skills of AI-Assisted Architecture depend on it. NOTICE records the source commit, and the history before this entry is the history of that path in AI-Assisted Work.

### Changed

- Sibling discovery, which `doctor` reports and the `pattern` skill relies on, now looks beyond the directory this skill is installed in, because agents disagree about where skills go: each directory on `AGENT_SKILLS_PATH`, and then, for a skill some sibling declares in `metadata.x-skill-requires` but that is not there, every directory an agent reads skills from. That is the project's `.agents/skills`, `.github/skills`, `.cursor/skills`, `.claude/skills` and `.codex/skills`, the user's `~/.agents/skills`, `~/.copilot/skills`, `~/.cursor/skills`, `~/.claude/skills`, `~/.gemini/skills` and `~/.codex/skills`, and the skills of installed Claude Code plugins. A dependency installed by a different tool, such as `markdown-deck` in `.github/skills` beside a `pattern` in `.agents/skills`, was not found before.
- Licensed as AI-Assisted Work licenses its skills: content under CC BY 4.0 and code under Apache-2.0, declared per file in `REUSE.toml`. The skill directory carries `LICENSE`, both licence texts and `NOTICE`.
- `find_skill`, and `doctor --skill NAME` through it, find the named skill in all of those places too, so `doctor --skill pattern` works when `pattern` was installed by a different tool from `model`. It looked only beside `model`.
- The repository is a Claude Code plugin and a one-plugin marketplace, `diagram-model@diagram-model`, so other plugins can depend on it by version range. The plugin is named for the repository; the skill is still `model`, so every skill and repository that calls `model` keeps working.
- `metadata.homepage` names this repository, and `metadata.x-derived-from` names the source commit in AI-Assisted Work.

### Removed

- `scripts/pack-repo.py`. It assembled a standalone repository from the framework's copy; this repository is now the master.

### Added

- `tests/test_discovery.py`, covering a dependency in the same directory, installed by a different tool, on `AGENT_SKILLS_PATH` and as a Claude Code plugin.
- `scripts/validate-skills.mjs`, CI running it with the tests on Linux and Windows, a REUSE compliance check, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md` and `SECURITY.md`.

## [Unreleased]

## [0.5.0] - 2026-09-26

### Added

- draw.io desktop is optional. `animate --render auto` (the default) draws on a current view beside the diagram, `<stem>.svg` or `<stem>.png` with a render record matching the diagram, and asks draw.io to render only when there is none; without draw.io it stops and names the file to export and stamp. `--render never` never calls draw.io; `--render always` always does. `--image` accepts an SVG as well as a PNG, and an SVG is embedded as SVG.
- `stamp <image> --diagram DRAWIO [--layer NAME]` writes the render record for a view exported by hand, from draw.io desktop or online, so it is checked for staleness like a rendered one. `stamp --check <image>` exits 0 when it is current.
- `drawio` prints where draw.io desktop is, and exits 1 when it is not installed, so a caller can choose between rendering and requiring committed views.
- `render.available()`, the non-raising form of `find_binary`.

## [0.4.1] - 2026-09-26

### Fixed

- `animate` wrote a different page on every run from the same document and diagram, because it iterated a set of node identifiers and Python randomises string hashing per process. Anything embedding the page, such as a deck slide, changed with it. Nodes are now written in sorted order, and a test runs `animate` under three hash seeds and requires identical bytes.

## [0.4.0] - 2026-09-26

### Added

- Derived abstraction. `validate` reports whether a model is conceptual, logical, physical or mixed, in its summary line and as `abstraction` in `--json`, computed from the kinds of box and never declared. A catalogue binding may carry `level = "logical"` or `"physical"`; a local id counts as conceptual; a table's optional `kind` column can mark a box `product`, `external`, `context`, `local` or a level outright, and external boxes are ignored. `validate.abstraction`, `validate.node_level` and `validate.catalogue_levels` expose it to library callers. An unknown `level` in the binding is refused.

## [0.3.0] - 2026-09-25

### Added

- `animate <doc>`: a step-through animation of a document's scenarios as one standalone HTML file that opens from disk with no server. Each step puts its number on the acting shape, draws an arrow to the target, dims the rest, zooms to the step and shows the narrative with the interface's purpose and spare columns. Names, narratives and interface details come from the document; geometry and each step's endpoints come from the diagram, with positions inside groups and containers made absolute. The structure layer is rendered by draw.io unless `--image` supplies it. It validates first and fails rather than guesses: a step without narrative, an endpoint without a shape, a scenario on one side only, or a rendered view whose proportions differ from the shapes' extent is an error. `--accent`, `--interval` and `--force` adjust it.
- `render --theme light|dark|auto`, for SVG. `light` is the default.

### Fixed

- An SVG from `render` no longer changes with the viewer's colour scheme. draw.io writes light-dark() colours on a transparent background, so an embedded diagram went dark on a dark-mode machine while the page around it stayed light. `render` now passes `--svg-theme` where the installed draw.io accepts it and pins the root element's `color-scheme` afterwards either way, so older builds get the same result, and gives a light SVG a white background unless `--transparent` is set. `render.pin_svg_theme` applies the same fix to an SVG already on disk.
- `doctor` no longer reports a templated path binding as missing. A binding carrying a `{placeholder}`, such as `planning/{quarter}/basis.csv`, names a different location per run, so the directory in front of the first placeholder is checked and the rest is left to the skill that fills it.

## [0.2.0] - 2026-09-25

Local ids may be plain numbers: `local_pattern = '[0-9]{1,3}'` reads `01 Gateway` as local id `01`. A local id must lead its cell, so a number inside a name is never one, and its draw.io cell id is `local-01`, since draw.io's own cells `0` and `1` would collide with local nodes `0` and `1`. `rename` never touches front matter, checks clashes against the model's identifiers rather than raw text, and replaces a plain-number id only where it leads a table cell. `local_prefix` still works.


Several models in one folder, and local identifiers beside catalogued ones.

### Added

- A render record. `render` writes `<image>.render.json` beside each image: the source diagram, a SHA-256 of it with CRLF normalised to LF so a Windows checkout and a Linux runner agree, and the layers. `render.check_record` says whether an image is still current. The record is a file convention, so a consumer needs no dependency on this skill.
- `model:` front matter, naming a document's diagram. A folder can now hold several models, each a document plus the diagram it declares. `validate` uses the declared diagram when `--against` is absent.
- `scan <folder>`, which finds every declared model, validates each against its diagram, qualifies local ids by document, and lists the views to render as `<stem>.svg` and `<stem>-sN.svg`.
- `local_prefix` and `local_attr` bindings. Identifiers carrying the reserved prefix are local to their document: exempt from the catalogue check, written to their own draw.io attribute, and mapped onto the catalogue in a `Catalogue Mapping` table.
- Mapping rules: `mapping_missing`, `mapping_unknown_local`, `mapping_invalid`, `mapping_not_in_catalogue`, `mapping_duplicates_node`.
- `id_attr_mismatch`, so a local id can never pass for a catalogue one on the diagram, nor the reverse.
- `rename <doc> OLD NEW`, which promotes or corrects an identifier across the document and the diagram, following every cell reference.
- `sync --adopt`, which tags unidentified shapes and connectors whose label names a row, keeping geometry and formatting. It is how a hand-drawn diagram joins a model.
- A standard-library test suite under `tests/`.

### Changed

- A table cell that no identifier rule matches is reported as `id_unmatched`. It was silently dropped, so a table written with the wrong prefix produced an empty model and no finding.
- The draw.io attribute for a catalogued id is chosen by its prefix, so an SBB id is written to `sbb_id` rather than always to the first declared attribute.
- `sync` resolves identifiers to cell ids before wiring edges and overlays, so a copy-pasted or adopted shape whose cell id differs from its identifier is still connected correctly.
- `sync` no longer rewrites a label whose first line or leading bold run already names the row.
- `validate --against` also runs the duplicate, attribute and endpoint rules over the diagram, not only over the document.

### Fixed

- `render` crashed printing its result when the output was on a different Windows drive from the working directory. The file had been written; only the report failed.

## [0.1.0] - 2026-09-25

First release. Commands: `extract`, `emit`, `validate`, `sync`, `render`, `layers`, `doctor`.

### Added

- A generic canonical model of nodes, edges, groups and scenarios, with no domain vocabulary. Anything expressible as boxes and lines fits it.
- Markdown adapter, reading and writing GFM tables against a contract declared in config rather than hardcoded. HTML comments are stripped first, so template guidance never becomes model content.
- draw.io adapter, reading and writing. Handles compressed and uncompressed pages and both `object` and `UserObject` wrappers. Identifiers live on the object wrapper because mxCell ids do not survive copy and paste.
- Scenario overlays generated from a steps table, as draw.io layers. Contiguity and endpoint agreement hold by construction.
- JSON, YAML and CSV serialisation. YAML is written with a small stdlib writer; only reading YAML needs PyYAML.
- Thirteen validation rules, each with a configurable severity, covering the model alone, the catalogue, and the agreement between two representations.
- `catalogue_unreadable`, which fails loudly when a declared catalogue is missing, has the wrong column or is empty. Without it the catalogue check failed open: a wrong path was read as an absence, so `not_in_catalogue` set to `error` quietly passed everything. That is the failure mode of installing the skill into a repository with a different layout, which is the case it most needs to catch.
- `sync`, which reconciles a diagram with its document while preserving geometry. The document owns what exists and what connects; the diagram owns where things sit. Shapes without a recognised identifier, such as bands, legends and annotations, are never touched. Scenario overlays are derived, so they are rebuilt rather than reconciled.
- `render`, which probes the installed draw.io build via its own `--help` and passes only the flags it accepts. Version 29.7 dropped `--disable-update` and `--timeout`, which older documentation still lists, and an unknown flag breaks argument parsing with an error that blames the input file.

- `doctor`, which resolves every binding to an absolute path and says what does not resolve. `--skill NAME` checks a sibling's `inputs.toml` contract instead, so a skill with no runtime of its own borrows this resolver rather than asking the agent to read a config file. Agents skip preconditions often enough to measure, and a broken path reference inside a SKILL.md raises nothing at all.
- `.agents/skill-bindings.toml` as the preferred config name, with `model.toml` kept as an alias. One file binds the whole suite; `[suite.<name>]` sections belong to the other skills.
- `bindingsVersion`, refused when its major is unknown. There is no version-skew defence anywhere in the skills ecosystem, so this is ours.
- Path bindings may be pinned with a sibling `<name>Sha256`, so a shared artefact vendored once into the repository is held to the version that was reviewed. An absolute path in a committed binding is warned about, because it will not survive a clone on another machine.

### Known limitations

- Generated layout is a mechanical grid. Every box and arrow is present and correctly identified, but routing overlaps and edge labels collide where several interfaces converge on one component. Arranging the diagram is the author's job; `sync` preserves that work.
- `emit --to drawio` refuses to overwrite an existing diagram, because that would discard the layout. Use `sync`.
- `sync` needs an uncompressed .drawio and says so with the command to normalise one.
