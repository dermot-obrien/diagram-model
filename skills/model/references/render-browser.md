<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Browser renderer

Part of the `model` skill; [SKILL.md](../SKILL.md) summarises it.

Without draw.io desktop, `render` uses the browser engine: draw.io's own viewer code, the code its web app draws with, in a headless Edge or Chrome through Playwright. It renders SVG and PNG with the same layers, theme and render record, and needs Node on PATH and Playwright in the workspace. The viewer script is fetched once from diagrams.net into `~/.cache/model-skill/`; the diagram never leaves the machine. Set `MODEL_DRAWIO_VIEWER` to a local copy where diagrams.net cannot be reached, `MODEL_RENDER_BROWSER_CHANNEL` to `msedge`, `chrome` or `bundled` to pick the browser, and `MODEL_RENDER_ENGINE=desktop` to turn the engine off. `model drawio` says which renderer is in use, and everything that renders, `animate`, `controls-view` and the pattern skill's `publish.py` among them, uses whichever there is.
