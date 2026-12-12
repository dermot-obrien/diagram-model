<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Abstraction, derived rather than declared

Part of the `model` skill; [SKILL.md](../SKILL.md) summarises it.

How abstract a model is follows from its boxes, so `validate` reports it rather than asking anyone to maintain it: `index.md: 12 nodes, 12 edges, 2 scenarios; abstraction conceptual`, and `"abstraction"` in `--json`.

| A box counts as | When |
|---|---|
| Conceptual | Its id is local, or its kind is `local` or `conceptual` |
| Logical | It comes from a catalogue declared with `level = "logical"`, or its kind is `logical` |
| Physical | It comes from a catalogue declared with `level = "physical"`, or its kind is `product` or `physical` |
| Nothing | Its kind is `external` or `context`: outside the model's scope, shown for context |
| Unknown | None of the above, for example a catalogue declared without a level |

The model is then conceptual if every counted box is conceptual, logical if the boxes are logical with or without conceptual ones, physical if every box is physical, and mixed otherwise, including when any box is unknown. A kind comes from a table's `kind` column, when the binding maps one, and wins over the identifier. The levels are generic: they say nothing about what the model is for, which is why one model of boxes, lines and walkthroughs can serve as an architecture pattern at any scope, from one problem to a whole domain, with any mix of boxes in either.
