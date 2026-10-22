"""Exercise the exact browser chunk assembler, including rerenders and resets."""

import shutil
import subprocess

import pytest

from webapp.components.constructor_plotly import _CONSTRUCTOR_FIGURE_JS


def test_constructor_page_builds_with_state_bindings():
    from reflex.vars.base import Var
    from webapp.components.constructor_plotly import ConstructorPlotly
    from webapp.pages.constructor import constructor_page

    assert constructor_page().render()
    # Reflex's stock signature strips customdata before calling the handler.
    signature = ConstructorPlotly.get_event_triggers()["on_click"]
    event = Var("_event")
    assert str(signature(event)[0]) == "_event"


def test_chunk_assembly():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required")
    subprocess.run(
        [
            node,
            "-e",
            _CONSTRUCTOR_FIGURE_JS
            + """
const assert = require('node:assert/strict');
const ref = {current: null};
const first = {data: [{name: 'EGTHDM'}], layout: {title: 'first'}};
assert.equal(constructorFigure(ref, first, 1, 0).data.length, 1);
// A React rerender must not duplicate observations.
assert.equal(constructorFigure(ref, first, 1, 0).data.length, 1);
const second = {data: [{name: 'GWFM'}], layout: {title: 'second'}};
const result = constructorFigure(ref, second, 1, 1);
assert.deepEqual(result.data.map(t => t.name), ['EGTHDM', 'GWFM']);
assert.equal(constructorFigure(ref, second, 1, 1), result);
// Zoom sends only layout; observations remain in the browser.
const zoom = {data: [], layout: {xaxis: {range: [1, 2]}}};
assert.equal(constructorFigure(ref, zoom, 1, 2).data.length, 2);
assert.deepEqual(ref.current.figure.layout.xaxis.range, [1, 2]);
// A new selection replaces all previous traces.
const changed = constructorFigure(ref, first, 2, 0);
assert.deepEqual(changed.data.map(t => t.name), ['EGTHDM']);
assert.deepEqual(first.data, [{name: 'EGTHDM'}]);
// Parameter changes retain arrays and change only subplot references.
const cachedRef = {current: null};
const readings = [10, 20, 30];
const initial = {data: [{meta: 'A:0', x: [1, 2, 3], y: readings, yaxis: 'y'}]};
constructorFigure(cachedRef, initial, 1, 0, 1);
const addition = {data: [
    {meta: 'A:0', yaxis: 'y'},
    {meta: 'B:0', x: [4], y: [40], yaxis: 'y3'},
]};
const added = constructorFigure(cachedRef, addition, 2, 0, 1);
assert.equal(added.data[0].y, readings);
assert.equal(added.data[0].uid, '41-3a-30');
const removal = {data: [{meta: 'B:0', yaxis: 'y'}]};
const removed = constructorFigure(cachedRef, removal, 3, 0, 1);
assert.deepEqual(removed.data[0].y, [40]);
assert.equal(removed.data[0].yaxis, 'y');
const restored = constructorFigure(cachedRef, {data: [{meta: 'A:0'}]}, 4, 0, 1);
assert.equal(restored.data[0].y, readings);
// Engine/date/smoothing changes invalidate the browser cache.
const fresh = constructorFigure(cachedRef, {data: [{meta: 'A:0', x: [9], y: [99]}]}, 5, 0, 2);
assert.deepEqual(fresh.data[0].y, [99]);
assert.equal(cachedRef.current.cache.has('B:0'), false);
// Maintenance is a separate overlay: shared arrays, bounded traces, no raw copy.
const overlayRef = {current: null};
const raw = {name: 'Raw', x: [1,2], y: [10,20], xaxis: 'x', yaxis: 'y'};
const raw2 = {...raw, xaxis: 'x2', yaxis: 'y3'};
const base = {data: [raw, raw2], layout: {
    xaxis: {autorangeoptions: {clipmin: 1000}, range: [1000, 3000]},
}};
const marks = {codes: Array.from({length: 1000}, (_, i) => i % 2 ? '330' : '243'), x: Array.from({length: 1000}, (_, i) => i),
    customdata: Array(1000).fill(['ATA 330<br>reason', 'Engine ID: 101\\nDatetime: 1970-01-01T00:00:00Z\\nReason: reason'])};
const overlay = constructorMaintenanceFigure(overlayRef, base, marks, true);
assert.equal(overlay.data.length, 6);
assert.equal(overlay.data[3].mode, 'markers+text');
assert.equal(overlay.data[3].text[0], '243');
assert.equal(overlay.data[3].marker.color[0], constructorAtaColor('243'));
assert.notEqual(constructorAtaColor('243'), constructorAtaColor('330'));
const filteredOverlay = constructorMaintenanceFigure({current: null}, base,
    {x: [0], codes: ['243'], customdata: [marks.customdata[0]]}, true);
assert.equal(filteredOverlay.data[3].marker.color[0], overlay.data[3].marker.color[0]);
const coincident = constructorMaintenanceFigure({current: null}, base,
    {x: [0, 0], codes: ['243', '330'], customdata: marks.customdata.slice(0, 2)}, true);
assert.notEqual(coincident.data[3].y[0], coincident.data[3].y[1]);
assert.equal(overlay.data[0], raw);
assert.equal(overlay.data[1], raw2);
assert.equal(overlay.data[3].x, overlay.data[5].x);
assert.equal(overlay.data[3].customdata, marks.customdata);
assert.equal(overlay.data[3].yaxis, 'y2');
assert.equal(overlay.data[5].yaxis, 'y4');
assert.equal(overlay.data[5].showlegend, false);
assert.equal(base.data.length, 2);
assert.equal(base.layout.xaxis.autorangeoptions.clipmin, 1000);
assert.equal(overlay.layout.xaxis.autorangeoptions.clipmin, '1969-12-31T23:59:00.000');
assert.equal(overlay.data[3].x[0], '1970-01-01T00:00:00.000');
assert.deepEqual(overlay.layout.xaxis.range, [1000, 3000]);
assert.equal(constructorMaintenanceFigure(overlayRef, base, marks, true), overlay);
assert.equal(constructorMaintenanceFigure(overlayRef, base, marks, false), base);
const back = constructorMaintenanceFigure(overlayRef, base, marks, true);
assert.equal(back.data[3].x, overlay.data[3].x);
const empty = constructorMaintenanceFigure(overlayRef, base, {x: []}, true);
assert.equal(empty, base);
// Opacity changes retain measurements, zoom and non-raw marker styling.
const opacityRef = {current: null};
const faded = constructorPointOpacity(opacityRef, overlay, 20);
assert.equal(faded.data[0].marker.opacity, 0.2);
assert.equal(faded.data[0].x, raw.x);
assert.equal(faded.data[0].y, raw.y);
assert.equal(faded.layout, overlay.layout);
assert.equal(faded.data[3], overlay.data[3]);
assert.equal(raw.marker, undefined);
assert.equal(constructorPointOpacity(opacityRef, overlay, 20), faded);
assert.equal(constructorPointOpacity(opacityRef, overlay, 0).data[0].marker.opacity, 0);
assert.equal(constructorPointOpacity(opacityRef, overlay, 100).data[0].marker.opacity, 1);
// Clipboard receives plain source text, only for maintenance marker clicks.
let copied, message;
Object.defineProperty(globalThis, 'navigator', {value: {
    clipboard: {writeText: async text => { copied = text; }},
}, configurable: true});
globalThis.toast = {success: text => { message = text; }, error: text => { message = text; }};
(async () => {
    await copyConstructorMaintenance({points: [{data: raw, customdata: ['bad', 'wrong']}]});
    assert.equal(copied, undefined);
    await copyConstructorMaintenance({points: [{
        data: overlay.data[3], customdata: marks.customdata[0],
    }]});
    assert.equal(copied, marks.customdata[0][1]);
    assert.equal(message, 'Maintenance details copied');
    navigator.clipboard.writeText = async () => { throw new Error('denied'); };
    await copyConstructorMaintenance({points: [{
        data: overlay.data[3], customdata: marks.customdata[0],
    }]});
    assert.match(message, /Could not copy/);
})().catch(error => { console.error(error); process.exitCode = 1; });
""",
        ],
        check=True,
    )


def test_picker_uses_qualified_engine_key():
    from webapp.components.constructor_picker import _PICKER_JS

    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required")
    subprocess.run([node, "-e", """
const assert = require('node:assert/strict');
const memo = fn => fn;
const useState = () => ['', () => {}];
const useMemo = fn => fn();
const React = {createElement: (tag, props, ...children) => ({tag, props, children})};
""" + _PICKER_JS + """
let picked;
const tree = ConstructorPicker({
    options: [{id:'569268', key:'A320:569268', label:'569268: A321-200'}],
    selected: ['A320:569268'], multiple: false,
    onPick: (...args) => { picked = args; },
});
function find(node, tag) {
    if (!node || typeof node !== 'object') return;
    if (node.tag === tag) return node;
    for (const child of (Array.isArray(node) ? node : node.children || [])) {
        const found = find(child, tag);
        if (found) return found;
    }
}
const button = find(tree, 'button');
assert.equal(button.props['aria-pressed'], true);
button.props.onClick();
assert.deepEqual(picked, ['A320:569268', true]);
"""], check=True)
