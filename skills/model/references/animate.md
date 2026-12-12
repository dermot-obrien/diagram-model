<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Animating the scenarios

Part of the `model` skill; [SKILL.md](../SKILL.md) summarises it.

```bash
python bin/model.py animate index.md
```

Writes `scenarios.html` beside an `index.md`, or `<stem>-scenarios.html` beside any other document: one self-contained page that opens from disk in any browser, with no server. It steps through each scenario on the structure view: the step's number on the acting shape, an arrow drawn to the target, everything else dimmed, a zoom onto the two shapes, and the narrative with the interface's purpose and spare columns. Arrow keys step, space plays.

The document supplies names, narratives and interface details; the diagram supplies geometry and each step's endpoints. The page draws its own arrows between the shapes' current positions, so after moving shapes, re-run it; there is nothing else to update. Positions inside groups and containers are resolved.

The structure view it draws on is the one thing draw.io is needed for, and draw.io is optional. With `--render auto`, the default, it uses a current view beside the diagram, `<stem>.svg` or else `<stem>.png`, whose render record matches the diagram; only when there is none does it ask draw.io desktop to render one, and if draw.io is not installed it stops and says which file to export and stamp. `--render never` never calls draw.io, for a build machine without it; `--render always` renders regardless. Drawing on a committed view also makes the page identical from run to run, where a fresh render can differ by a pixel.

It validates first and stops rather than guesses. A step with no narrative, an endpoint with no shape on the structure layer, a scenario in the document but not on the diagram or the reverse, or a rendered view whose proportions differ from the shapes' extent is an error that names every case. The last usually means an edge label or waypoint lies outside the shapes; a background rectangle enclosing the structure layer, used as a frame, fixes it. A participating pattern's region whose title a binding draws above its outline (`verticalLabelPosition=top`) is measured with its title, and a view stamped before its diagram had a key is matched without the key, so neither needs a frame.
