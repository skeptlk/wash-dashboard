"""Assemble acknowledged parameter chunks without retransmitting earlier rows."""

import plotly.graph_objects as go
import reflex as rx
from reflex.vars.base import Var
from reflex.vars.function import FunctionStringVar
from reflex_components_sonner.toast import Toaster

from .trend_plotly import TrendPlotly

_CONSTRUCTOR_FIGURE_JS = r"""
function constructorFigure(ref, chunk, generation, offset, dataGeneration) {
    const previous = ref.current;
    if (previous && previous.generation === generation && previous.chunk === chunk) {
        return previous.figure;
    }
    const data = previous && previous.generation === generation
        ? previous.figure.data.slice(0, offset) : [];
    const cache = previous && previous.dataGeneration === dataGeneration
        ? previous.cache : new Map();
    const incoming = (chunk.data || []).map(trace => {
        // Reflex strips Plotly's uid during serialization; meta survives.
        const key = trace.meta;
        const uid = key && Array.from(key, c => c.codePointAt(0).toString(16)).join('-');
        const result = key && cache.has(key)
            ? {...cache.get(key), ...trace, uid}
            : key ? {...trace, uid} : trace;
        if (key) cache.set(key, result);
        return result;
    });
    const figure = {...chunk, data: [...data, ...incoming]};
    ref.current = {generation, dataGeneration, cache, chunk, figure};
    return figure;
}

function constructorPointOpacity(ref, figure, percent) {
    const previous = ref.current;
    if (previous && previous.figure === figure && previous.percent === percent) {
        return previous.result;
    }
    // Change only raw marker styling; retain measurement arrays and zoom.
    const data = (figure.data || []).map(trace => trace.name === 'Raw'
        ? {...trace, marker: {...trace.marker, opacity: percent / 100}}
        : trace);
    const result = {...figure, data};
    ref.current = {figure, percent, result};
    return result;
}

function constructorAtaColor(code) {
    const palette = ['#8b5cf6', '#d97706', '#0891b2', '#db2777', '#65a30d', '#6366f1'];
    let hash = 0;
    for (const char of String(code)) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
    return palette[hash % palette.length];
}

function constructorMaintenanceFigure(ref, figure, marks, enabled) {
    const previous = ref.current;
    if (previous && previous.figure === figure && previous.marks === marks
            && previous.enabled === enabled) return previous.result;
    let arrays = previous && previous.marks === marks ? previous.arrays : null;
    if (enabled && !arrays && (marks.x || []).length) {
        // Build once, sharing these arrays between subplots. Two traces per row,
        // rather than a layout shape/annotation for every individual mark.
        // Like measurement traces, use UTC wall-clock strings: numeric Plotly
        // date coordinates otherwise shift with the browser's timezone.
        const x = marks.x.map(ms => new Date(ms).toISOString().slice(0, -1));
        const codes = marks.codes || x.map(() => '');
        const positions = new Map();
        const y = x.map(dt => {
            const count = positions.get(dt) || 0;
            positions.set(dt, count + 1);
            return 0.90 - count * 0.09;
        });
        arrays = {
            x, y, codes, colors: codes.map(constructorAtaColor), customdata: marks.customdata,
            lineX: x.flatMap(dt => [dt, dt, null]),
            lineY: x.flatMap(() => [0, 1, null]),
            firstMark: Math.min(...marks.x) - 60000,
        };
    }
    const overlays = [];
    if (enabled && arrays) {
        for (const trace of figure.data || []) {
            if (trace.name !== 'Raw') continue;
            const primary = Number((trace.yaxis || 'y').slice(1) || 1);
            const axes = {xaxis: trace.xaxis || 'x', yaxis: 'y' + (primary + 1)};
            const first = overlays.length === 0;
            overlays.push({
                ...axes, type: 'scatter', mode: 'lines',
                x: arrays.lineX, y: arrays.lineY,
                line: {color: '#84968b', width: 1, dash: 'dot'},
                opacity: 0.35, hoverinfo: 'skip', showlegend: false,
                legendgroup: 'maintenance', uid: 'maintenance-lines-' + primary,
            }, {
                ...axes, type: 'scatter', mode: 'markers+text',
                x: arrays.x, y: arrays.y, customdata: arrays.customdata,
                marker: {color: arrays.colors, symbol: 'diamond', size: 7},
                text: arrays.codes, textposition: 'top center',
                textfont: {size: 9}, cliponaxis: false,
                name: 'Maintenance', legendgroup: 'maintenance', showlegend: first,
                uid: 'maintenance-marks-' + primary,
                hoverlabel: {
                    bgcolor: '#f7f8f7', bordercolor: '#cbd2cd',
                    font: {color: '#26332c', size: 12, family: 'Arial, sans-serif'},
                    align: 'left',
                },
                hovertemplate: '%{x|%d.%m.%Y, %H:%M:%S} UTC<br><br>'
                    + '%{customdata[0]}<extra></extra>',
            });
        }
    }
    let layout = figure.layout;
    if (overlays.length) {
        layout = {...layout};
        const firstMark = arrays.firstMark;
        for (const [key, axis] of Object.entries(layout)) {
            if (!/^xaxis\d*$/.test(key) || !axis.autorangeoptions) continue;
            // Keep leading marks visible on autoscale, without touching zoom.
            const clip = axis.autorangeoptions.clipmin;
            const clipMs = typeof clip === 'number' ? clip : typeof clip === 'string'
                ? Date.parse(clip.endsWith('Z') ? clip : clip + 'Z') : firstMark;
            layout[key] = {...axis, autorangeoptions: {
                ...axis.autorangeoptions,
                clipmin: new Date(Math.min(clipMs, firstMark)).toISOString().slice(0, -1),
            }};
        }
    }
    const result = overlays.length ? {...figure, layout, data: [...figure.data, ...overlays]} : figure;
    ref.current = {figure, marks, enabled, arrays, result};
    return result;
}

async function copyConstructorMaintenance(event) {
    const point = (event.points || []).find(p =>
        (p.data?.uid || '').startsWith('maintenance-marks-'));
    const text = point?.customdata?.[1];
    if (typeof text !== 'string') return;
    try {
        if (navigator.clipboard?.writeText) {
            await navigator.clipboard.writeText(text);
        } else {
            // Shared dashboards can also be served over plain HTTP.
            const field = document.createElement('textarea');
            field.value = text;
            field.style.cssText = 'position:fixed;opacity:0;pointer-events:none';
            const previousFocus = document.activeElement;
            document.body.appendChild(field);
            try {
                field.select();
                if (!document.execCommand('copy')) throw new Error('Clipboard unavailable');
            } finally {
                field.remove();
                previousFocus?.focus();
            }
        }
        toast.success('Maintenance details copied');
    } catch {
        toast.error('Could not copy maintenance details. Check clipboard permissions.');
    }
}
"""


class ConstructorPlotly(TrendPlotly):
    # The stock Plotly signature strips trace identity and customdata.
    # Keep the original event for the browser-only clipboard handler.
    on_click: rx.EventHandler[lambda event: [event]]

    # These callbacks run after React-Plotly installs the current handlers.
    # plotly_afterplot can still invoke the previous render's acknowledgement.
    on_initialized: rx.EventHandler[lambda: []]
    on_update: rx.EventHandler[lambda: []]

    def add_imports(self):
        return {**super().add_imports(), "react": ["useRef"], Toaster.library: ["toast"]}

    def add_hooks(self):
        return [
            "const constructorFigureRef = useRef(null);",
            "const constructorOpacityRef = useRef(null);",
            "const constructorMaintenanceRef = useRef(null);",
        ]

    def add_custom_code(self):
        return [*super().add_custom_code(), _CONSTRUCTOR_FIGURE_JS]

    @classmethod
    def create(cls, *children, **props):
        props["on_click"] = FunctionStringVar("copyConstructorMaintenance")
        figure = (
            FunctionStringVar("constructorFigure")
            .call(
                Var("constructorFigureRef"),
                props["data"],
                props.pop("generation"),
                props.pop("offset"),
                props.pop("data_generation"),
            )
            .to(go.Figure)
        )
        # Decode the stable base figure before adding overlays. The shared
        # TrendPlotly cache then avoids decoding measurement arrays on toggles.
        figure = FunctionStringVar("egtDateFigure").call(figure).to(go.Figure)
        figure = (
            FunctionStringVar("constructorPointOpacity")
            .call(Var("constructorOpacityRef"), figure, props.pop("points_opacity"))
            .to(go.Figure)
        )
        props["data"] = (
            FunctionStringVar("constructorMaintenanceFigure")
            .call(
                Var("constructorMaintenanceRef"),
                figure,
                props.pop("maintenance_data"),
                props.pop("maintenance_enabled"),
            )
            .to(go.Figure)
        )
        return super().create(*children, **props)
