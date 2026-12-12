<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Bringing a hand-drawn diagram into a model

Part of the `model` skill; [SKILL.md](../SKILL.md) summarises it.

`sync --adopt` tags shapes that carry no identifier but whose label names a row, instead of adding new shapes beside them. A match is exact after normalising case, whitespace and markup, against the whole label, its first line, or its leading bold run, so `<b>Q&A agent</b><br/>retrieve and synthesise` matches a row labelled `Q&A agent`. A connector between two identified shapes takes the id of the one row joining them, in either direction, and is then rewired to the document's direction. Two candidates for one row are reported as `ambig` and neither is tagged. Geometry, captions and formatting are kept: a label whose name line already matches its row is never rewritten.

Run it with `--dry-run` first and read the adopt lines. Rows with no matching shape are added below the drawing as usual.
