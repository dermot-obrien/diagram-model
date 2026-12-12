// SPDX-License-Identifier: Apache-2.0
// The browser engine for `model render`: draws a .drawio with draw.io's own viewer code in a
// headless Edge or Chrome, for a machine without draw.io desktop. Called by render.py, not
// by hand:
//
//   node render-browser.mjs <in.drawio> <out.svg|out.png> <viewer.js> [layer names as JSON]
//
// Playwright is resolved from the working directory, the workspace, as the other skills'
// browser steps do. MODEL_RENDER_BROWSER_CHANNEL picks the browser (msedge, chrome, or
// "bundled" for Playwright's own); by default Edge, then Chrome, then the bundled one.
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';

const [, , input, output, viewerPath, layersJson] = process.argv;
const layers = layersJson ? JSON.parse(layersJson) : null;
const require = createRequire(path.join(process.cwd(), 'noop.js'));
let chromium;
try {
  ({chromium} = require('playwright'));
} catch {
  console.error('playwright is not installed in this workspace (npm install playwright)');
  process.exit(4);
}

async function launch() {
  const want = process.env.MODEL_RENDER_BROWSER_CHANNEL;
  const tries = want ? [want === 'bundled' ? {} : {channel: want}] : [{channel: 'msedge'}, {channel: 'chrome'}, {}];
  const failed = [];
  for (const opts of tries) {
    try { return await chromium.launch(opts); } catch (e) { failed.push(e.message.split('\n')[0]); }
  }
  throw new Error(`no usable browser: ${failed.join('; ')}`);
}

const xml = fs.readFileSync(input, 'utf8');
const viewer = fs.readFileSync(viewerPath, 'utf8');
const browser = await launch();
try {
  const page = await browser.newPage();
  await page.setContent('<!doctype html><html><body style="margin:0"><div id="c"></div></body></html>');
  await page.addScriptTag({content: viewer});
  const svg = await page.evaluate(({xml, layers}) => {
    const doc = mxUtils.parseXml(xml);
    const gm = doc.documentElement.getElementsByTagName('mxGraphModel')[0];
    if (!gm) throw new Error('the diagram is compressed; save it uncompressed');
    const graph = new Graph(document.getElementById('c'));
    // Decode the first page on its own: a multi-page file repeats cell ids across pages
    // (every page has cells 0 and 1), and decoding against the whole document resolves them
    // to the wrong page, leaving this one empty.
    const pageDoc = mxUtils.parseXml(mxUtils.getXml(gm));
    new mxCodec(pageDoc).decode(pageDoc.documentElement, graph.getModel());
    const model = graph.getModel();
    const root = model.getRoot();
    if (layers && layers.length) {
      for (let i = 0; i < model.getChildCount(root); i += 1) {
        const layer = model.getChildAt(root, i);
        const name = layer.value && typeof layer.value === 'object' ? layer.value.getAttribute('label') : layer.value;
        model.setVisible(layer, layers.includes(String(name ?? '')));
      }
    }
    const node = graph.getSvg('#FFFFFF', 1, 0, false, null, true, true, null, null, false, false, 'light');
    return mxUtils.getXml(node);
  }, {xml, layers});
  if (output.toLowerCase().endsWith('.png')) {
    await page.setContent(`<!doctype html><html><body style="margin:0;background:#fff">${svg}</body></html>`);
    const el = await page.$('svg');
    await el.screenshot({path: output, omitBackground: false});
  } else {
    fs.writeFileSync(output, '<?xml version="1.0" encoding="UTF-8"?>\n' + svg);
  }
} finally {
  await browser.close();
}
