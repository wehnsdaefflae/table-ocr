#!/usr/bin/env python3
"""
Assemble full CSVs from subtable extraction JSON files.
Generate HTML verification pages with interactive editing.

Usage:
    python assemble.py config.json
"""

import hashlib
import json
import csv
import sys
from pathlib import Path


def load_config(config_path):
    with open(config_path) as f:
        return json.load(f)


def compute_row_labels(tbl):
    """Compute the expected row labels from config."""
    start, end = tbl['row_range']
    step = -1 if start > end else 1
    first_seg = tbl.get('rows_in_first_segment', 6)
    per_seg = tbl.get('rows_per_segment', 5)
    segs_per_sub = tbl.get('segments_per_subtable', 3)

    total = first_seg + per_seg * (segs_per_sub * 4 - 1)  # estimate
    labels = list(range(start, start + step * total, step))
    # Clamp to actual range
    if step == -1:
        labels = [l for l in labels if l >= end]
    else:
        labels = [l for l in labels if l <= end]
    return labels


def compute_subtable_labels(tbl):
    """Compute row labels for each subtable (row group)."""
    start = tbl['row_range'][0]
    first_seg = tbl.get('rows_in_first_segment', 6)
    per_seg = tbl.get('rows_per_segment', 5)
    segs_per_sub = tbl.get('segments_per_subtable', 3)
    end = tbl['row_range'][1]
    step = -1 if start > end else 1

    all_labels = compute_row_labels(tbl)
    groups = []
    pos = 0
    rg = 0
    while pos < len(all_labels):
        n = first_seg + per_seg * (segs_per_sub - 1) if rg == 0 else per_seg * segs_per_sub
        groups.append(all_labels[pos:pos + n])
        pos += n
        rg += 1
    return groups


def assemble_csv(name, tbl, subtables_dir, output_dir):
    """Assemble a full CSV from subtable JSON."""
    json_path = subtables_dir / name / 'extracted.json'
    if not json_path.exists():
        print(f"  {name}: extracted.json not found, skipping")
        return None

    with open(json_path) as f:
        data = json.load(f)

    col_groups = tbl['column_groups']
    sub_cols = tbl['sub_columns']
    label_name = tbl.get('row_label', 'T')
    n_sub = len(sub_cols)

    # Build header
    header = [label_name]
    for pair in col_groups:
        for scale in pair:
            for sc in sub_cols:
                header.append(f'{scale}_{sc}')

    n_data_cols = len(col_groups) * len(col_groups[0]) * n_sub
    expected_labels = compute_row_labels(tbl)
    label_data = {l: ['-'] * n_data_cols for l in expected_labels}

    n_scale_pairs = len(col_groups)
    cols_per_pair = len(col_groups[0]) * n_sub

    for ri in range(20):  # generous upper bound on row groups
        for si in range(n_scale_pairs):
            key = f'r{ri}_s{si}'
            if key not in data:
                continue
            subtable = data[key]
            col_offset = si * cols_per_pair

            for row in subtable.get('rows', []):
                lbl = row.get('T', row.get(label_name))
                if lbl not in label_data:
                    continue
                values = row.get('values', [])
                for ci, val in enumerate(values[:cols_per_pair]):
                    label_data[lbl][col_offset + ci] = str(val)

    csv_path = output_dir / f'{name}.csv'
    with open(csv_path, 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(header)
        for lbl in expected_labels:
            writer.writerow([lbl] + label_data[lbl])

    print(f"  {name}: {len(expected_labels)} rows -> {csv_path}")
    return expected_labels


def validate(name, tbl, output_dir):
    """Check that consecutive non-dash values differ by exactly 1."""
    csv_path = output_dir / f'{name}.csv'
    if not csv_path.exists():
        return

    with open(csv_path) as f:
        reader = csv.reader(f)
        header = next(reader)
        rows = list(reader)

    violations = 0
    for col_idx in range(1, len(header)):
        prev_val = None
        prev_lbl = None
        for row in rows:
            lbl = row[0]
            val = row[col_idx].strip()
            if val not in ('-', ''):
                try:
                    v = int(val)
                    if prev_val is not None and (prev_val - v) != 1:
                        diff = prev_val - v
                        kind = "EQUAL" if diff == 0 else ("INCREASE" if diff < 0 else "SKIP")
                        print(f"  VIOLATION ({kind}): {header[col_idx]} at {lbl}: {v} vs {prev_val} (at {prev_lbl})")
                        violations += 1
                    prev_val = v
                    prev_lbl = lbl
                except ValueError:
                    pass

    if violations == 0:
        print(f"  Validation: OK")
    else:
        print(f"  {violations} violation(s)")


def update_html(name, tbl, subtables_dir):
    """Generate HTML verification page with interactive editing."""
    json_path = subtables_dir / name / 'extracted.json'
    if not json_path.exists():
        return

    with open(json_path) as f:
        raw = f.read()
        data = json.loads(raw)

    data_hash = hashlib.md5(raw.encode()).hexdigest()[:12]

    sub_cols = tbl['sub_columns']
    label_name = tbl.get('row_label', 'T')
    row_labels_by_group = compute_subtable_labels(tbl)
    per_seg = tbl.get('rows_per_segment', 5)

    n_rows = max(int(k.split('_')[0][1:]) for k in data.keys()) + 1
    n_scales = max(int(k.split('_')[1][1:]) for k in data.keys()) + 1

    rows_html = []
    for ri in range(n_rows):
        cells = []
        for si in range(n_scales):
            key = f'r{ri}_s{si}'
            fname = f'{key}.png'

            data_table_html = ''
            if key in data:
                subtable = data[key]
                scales = subtable.get('scales', ['?', '?'])
                data_rows = subtable.get('rows', [])

                # Scale header
                scale_hdr = '<th class="t-col"></th>'
                for s in scales:
                    scale_hdr += f'<th colspan="{len(sub_cols)}" class="scale-hdr">{s}</th>'
                scale_hdr = f'<tr class="hdr-row">{scale_hdr}</tr>'

                # Placeholder header rows
                hdr_rows = ''
                for label in ['Rohwert', '<small>Fehlende<br>Items</small>']:
                    r = f'<tr class="hdr-row"><th class="t-col hdr-label">{label}</th>'
                    for _ in scales:
                        r += f'<th colspan="{len(sub_cols)}" class="hdr-blank"></th>'
                    hdr_rows += r + '</tr>'
                # Last header row with bottom border
                r = f'<tr class="hdr-row hdr-bottom"><th class="t-col hdr-label"><small>ggf. korr.<br>Rohwert</small></th>'
                for _ in scales:
                    r += f'<th colspan="{len(sub_cols)}" class="hdr-blank"></th>'
                hdr_rows += r + '</tr>'

                # Sub-column header
                sub_hdr = f'<th class="t-col">{label_name}</th>'
                for _ in scales:
                    for sc in sub_cols:
                        sub_hdr += f'<th class="sub-hdr">{sc}</th>'
                sub_hdr = f'<tr class="sub-hdr-row">{sub_hdr}</tr>'

                n_per_pair = len(scales) * len(sub_cols)

                body_rows = ''
                for row in data_rows:
                    lbl = row.get('T', row.get(label_name, '?'))
                    vals = row.get('values', [])
                    tr_class = 'seg-border' if isinstance(lbl, int) and lbl % per_seg == 0 else ''
                    row_cells = f'<td class="t-col"><b>{lbl}</b></td>'
                    for vi, v in enumerate(vals[:n_per_pair]):
                        sv = str(v)
                        is_dash = sv == '-'
                        css = 'dash' if is_dash else 'num'
                        border = ' scale-border' if vi == len(sub_cols) else ''
                        display = '' if is_dash else sv
                        row_cells += f'<td class="{css}{border}" contenteditable="true" data-key="{key}" data-t="{lbl}" data-col="{vi}">{display}</td>'
                    body_rows += f'<tr class="{tr_class}">{row_cells}</tr>\n'

                data_table_html = f'''
                <table class="data-tbl" data-subtable="{key}">
                    <thead>{scale_hdr}{hdr_rows}{sub_hdr}</thead>
                    <tbody>{body_rows}</tbody>
                </table>'''

            cells.append(f'''
            <td class="subtable-cell">
                <img src="{name}/{fname}">
                <div class="tbl-wrap">
                    <div class="tbl-toolbar">
                        <button onclick="addRow(this, '{key}')" title="Add row">+ Row</button>
                        <button onclick="delRow(this, '{key}')" title="Delete selected row">- Row</button>
                        <button onclick="clearSubtable(this, '{key}')" title="Clear all values">Clear</button>
                        <button onclick="regenerate(this, '{key}')" title="Re-OCR this subtable" class="regen-btn">Regenerate</button>
                    </div>
                    {data_table_html}
                </div>
            </td>''')
        rows_html.append('<tr>' + '\n'.join(cells) + '</tr>')

    n_sub = len(sub_cols)
    html = f'''<!DOCTYPE html>
<html><head>
<title>{name} Verification</title>
<style>
body {{ font-family: sans-serif; margin: 10px; background: #f5f5f5; }}
h1 {{ font-size: 18px; }}
p {{ font-size: 13px; color: #555; }}
.grid {{ border-collapse: collapse; }}
.grid td {{ padding: 8px; vertical-align: top; }}
.subtable-cell {{
    background: white; border: 2px solid #999;
    display: flex; gap: 8px; align-items: stretch; padding: 4px !important;
}}
.subtable-cell img {{
    image-rendering: pixelated; border: 1px solid #ccc;
    flex-shrink: 0; align-self: flex-start;
}}
.data-tbl {{
    border-collapse: collapse; font-family: 'Courier New', monospace;
    font-size: 11px; flex-shrink: 0; border: 2px solid #333;
}}
.data-tbl th, .data-tbl td {{
    border: 1px solid #bbb; padding: 0px 3px; text-align: center;
    min-width: 20px; height: 18px; line-height: 18px;
}}
.hdr-row th {{ background: #f5f5f5; font-size: 10px; height: 20px; }}
.hdr-label {{
    text-align: left !important; font-weight: normal !important;
    font-size: 9px !important; padding-left: 2px !important; white-space: nowrap;
}}
.hdr-blank {{ border-bottom: 1px solid #bbb; }}
.hdr-bottom th {{ border-bottom: 2px solid #333; }}
.sub-hdr-row th {{
    background: #eee; font-size: 10px; font-weight: normal;
    border-bottom: 2px solid #333; height: 16px;
}}
.t-col {{
    background: #f0f0f0 !important; font-weight: bold;
    border-right: 2px solid #333 !important; width: 22px;
}}
.scale-hdr {{
    border-left: 2px solid #333; border-right: 2px solid #333;
    font-weight: bold; font-size: 11px !important;
}}
.scale-border {{ border-left: 2px solid #333 !important; }}
tr.seg-border td, tr.seg-border th {{ border-bottom: 2px solid #333 !important; }}
.dash {{ color: #aaa; }}
.num {{ color: #000; font-weight: bold; }}
td[contenteditable]:focus {{ outline: 2px solid #4a90d9; background: #ffffcc; }}
td.edited {{ background: #fff3cd !important; }}
td.mono-violation {{
    background: #ffcccc !important; color: #c00 !important; font-weight: bold !important;
}}
.tbl-wrap {{ display: flex; flex-direction: column; gap: 4px; }}
.tbl-toolbar {{ display: flex; gap: 4px; }}
.tbl-toolbar button {{
    padding: 2px 8px; font-size: 11px; cursor: pointer;
    border: 1px solid #aaa; border-radius: 3px; background: #f0f0f0;
}}
.tbl-toolbar button:hover {{ background: #ddd; }}
.regen-btn {{ background: #4a90d9 !important; color: white !important; border-color: #357abd !important; }}
.regen-btn:hover {{ background: #357abd !important; }}
.regen-btn:disabled {{ background: #999 !important; cursor: wait !important; }}
tr.selected-row td {{ outline: 2px solid #e74c3c !important; }}
.toolbar {{
    position: sticky; top: 0; background: #333; color: white;
    padding: 8px 12px; z-index: 10; display: flex; gap: 12px; align-items: center;
}}
.toolbar button {{
    padding: 6px 14px; font-size: 13px; cursor: pointer;
    border: none; border-radius: 4px;
}}
.toolbar .save-btn {{ background: #4a90d9; color: white; }}
.toolbar .save-btn:hover {{ background: #357abd; }}
.toolbar .status {{ font-size: 12px; color: #aaa; }}
</style>
</head><body>
<div class="toolbar">
    <b>{name}</b>
    <button class="save-btn" onclick="exportJSON()">Save</button>
    <span class="status" id="status">Edits auto-saved to browser</span>
</div>
<p style="margin:8px; font-size:13px; color:#555;">
    Left: crop from original. Right: extracted values. Click any cell to edit.
    Save writes to <code>extracted.json</code> and rebuilds the CSV.
</p>
<table class="grid">
{''.join(rows_html)}
</table>
<script>
const TABLE = "{name}";
const N_SUB = {n_sub};
const STORE_KEY = TABLE + "_edits";
const DATA_HASH = "{data_hash}";
const HASH_KEY = TABLE + "_hash";

document.addEventListener("focusin", function(e) {{
    const cell = e.target;
    if (!cell.hasAttribute("data-key")) return;
    const sel = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(cell);
    sel.removeAllRanges();
    sel.addRange(range);
}});

let selectedRow = null;
document.addEventListener("click", function(e) {{
    const td = e.target.closest("td[data-key]");
    if (!td) return;
    const tr = td.closest("tr");
    if (selectedRow) selectedRow.classList.remove("selected-row");
    tr.classList.add("selected-row");
    selectedRow = tr;
}});

function addRow(btn, key) {{
    const tbl = btn.closest(".tbl-wrap").querySelector("table.data-tbl");
    const tbody = tbl.querySelector("tbody");
    const t = prompt("Row label value:");
    if (!t || isNaN(parseInt(t))) return;
    const nCols = N_SUB * 2;
    const tr = document.createElement("tr");
    if (parseInt(t) % 5 === 0) tr.classList.add("seg-border");
    tr.innerHTML = `<td class="t-col"><b>${{t}}</b></td>` +
        Array.from({{length: nCols}}, (_, i) =>
            `<td class="dash${{i===N_SUB?' scale-border':''}}" contenteditable="true" data-key="${{key}}" data-t="${{t}}" data-col="${{i}}"></td>`
        ).join("");
    let inserted = false;
    for (const row of tbody.rows) {{
        if (parseInt(t) > parseInt(row.cells[0].textContent)) {{
            tbody.insertBefore(tr, row);
            inserted = true;
            break;
        }}
    }}
    if (!inserted) tbody.appendChild(tr);
    saveAllEdits();
}}

function delRow(btn, key) {{
    const tbl = btn.closest(".tbl-wrap").querySelector("table.data-tbl");
    const tbody = tbl.querySelector("tbody");
    if (selectedRow && selectedRow.closest("table") === tbl) {{
        selectedRow.remove();
        selectedRow = null;
    }} else if (tbody.rows.length > 0) {{
        if (confirm("Delete last row?")) tbody.deleteRow(tbody.rows.length - 1);
    }}
    saveAllEdits();
}}

function clearSubtable(btn, key) {{
    if (!confirm("Clear all values?")) return;
    const tbl = btn.closest(".tbl-wrap").querySelector("table.data-tbl");
    tbl.querySelectorAll("td[contenteditable]").forEach(td => {{
        td.textContent = "";
        td.className = td.className.replace(/\\b(dash|num|edited)\\b/g, "").trim();
        td.classList.add("dash");
    }});
    saveAllEdits();
}}

function saveAllEdits() {{
    const state = {{}};
    document.querySelectorAll("table.data-tbl").forEach(tbl => {{
        const key = tbl.dataset.subtable;
        const rows = [];
        tbl.querySelectorAll("tbody tr").forEach(tr => {{
            const t = parseInt(tr.cells[0].textContent);
            const vals = [];
            const nCols = tr.cells.length - 1;
            for (let i = 1; i <= nCols; i++) {{
                const raw = tr.cells[i]?.textContent.trim() ?? "";
                vals.push(raw === "" ? "-" : raw);
            }}
            rows.push({{t, vals}});
        }});
        state[key] = rows;
    }});
    localStorage.setItem(STORE_KEY, JSON.stringify(state));
    localStorage.setItem(HASH_KEY, DATA_HASH);
}}

function loadEdits() {{
    const savedHash = localStorage.getItem(HASH_KEY);
    if (savedHash !== DATA_HASH) {{
        localStorage.removeItem(STORE_KEY);
        localStorage.setItem(HASH_KEY, DATA_HASH);
        document.getElementById("status").textContent = "Fresh data loaded";
        return;
    }}
    const saved = localStorage.getItem(STORE_KEY);
    if (!saved) return;
    const state = JSON.parse(saved);
    for (const [key, rows] of Object.entries(state)) {{
        const tbl = document.querySelector(`table[data-subtable="${{key}}"]`);
        if (!tbl) continue;
        const tbody = tbl.querySelector("tbody");
        tbody.innerHTML = "";
        for (const row of rows) {{
            const tr = document.createElement("tr");
            if (parseInt(row.t) % 5 === 0) tr.classList.add("seg-border");
            tr.innerHTML = `<td class="t-col"><b>${{row.t}}</b></td>` +
                row.vals.map((v, i) => {{
                    const sv = v.trim();
                    const isEmpty = (sv === "-" || sv === "");
                    const css = isEmpty ? "dash" : "num";
                    const border = i === N_SUB ? " scale-border" : "";
                    return `<td class="${{css}}${{border}}" contenteditable="true" data-key="${{key}}" data-t="${{row.t}}" data-col="${{i}}">${{isEmpty ? "" : sv}}</td>`;
                }}).join("");
            tbody.appendChild(tr);
        }}
    }}
    document.getElementById("status").textContent = "Loaded saved state";
}}

document.addEventListener("input", function(e) {{
    const cell = e.target;
    if (!cell.hasAttribute("data-key")) return;
    cell.classList.add("edited");
    const val = cell.textContent.trim();
    cell.className = cell.className.replace(/\\b(dash|num)\\b/g, "").trim();
    cell.classList.add((val === "" || val === "-") ? "dash" : "num");
    saveAllEdits();
    checkMonotonicity();
    document.getElementById("status").textContent = "Saved";
}});

function checkMonotonicity() {{
    document.querySelectorAll("td.mono-violation").forEach(td => td.classList.remove("mono-violation"));
    const columns = {{}};
    document.querySelectorAll("td[data-key]").forEach(cell => {{
        const scalePair = cell.dataset.key.split("_")[1];
        const colId = scalePair + "_" + cell.dataset.col;
        if (!columns[colId]) columns[colId] = [];
        columns[colId].push(cell);
    }});
    let violations = 0;
    for (const [colId, cells] of Object.entries(columns)) {{
        cells.sort((a, b) => parseInt(b.dataset.t) - parseInt(a.dataset.t));
        let prevVal = null, prevCell = null;
        for (const cell of cells) {{
            const txt = cell.textContent.trim();
            if (txt === "-" || txt === "" || txt === null) continue;
            const val = parseInt(txt);
            if (isNaN(val)) continue;
            if (prevVal !== null && (prevVal - val) !== 1) {{
                cell.classList.add("mono-violation");
                prevCell.classList.add("mono-violation");
                violations++;
            }}
            prevVal = val;
            prevCell = cell;
        }}
    }}
    if (violations > 0) {{
        document.getElementById("status").textContent = violations + " violation(s)";
    }}
}}

async function exportJSON() {{
    const result = {{}};
    document.querySelectorAll("td[data-key]").forEach(cell => {{
        const key = cell.dataset.key;
        const t = parseInt(cell.dataset.t);
        const col = parseInt(cell.dataset.col);
        let val = cell.textContent.trim();
        if (val === "-" || val === "") val = "-";
        else val = parseInt(val);
        if (!result[key]) result[key] = {{}};
        if (!result[key][t]) result[key][t] = {{}};
        result[key][t][col] = val;
    }});
    const out = {{}};
    for (const [key, tMap] of Object.entries(result)) {{
        const tScores = Object.keys(tMap).map(Number).sort((a,b) => b - a);
        const nCols = N_SUB * 2;
        const rows = tScores.map(t => ({{
            T: t,
            values: Array.from({{length: nCols}}, (_, i) => tMap[t][i] !== undefined ? tMap[t][i] : "-")
        }}));
        const scales = [];
        document.querySelectorAll(`td[data-key="${{key}}"]`)[0]
            ?.closest(".subtable-cell")?.querySelectorAll(".scale-hdr")
            .forEach(th => scales.push(th.textContent.trim()));
        out[key] = {{ scales: scales.length ? scales : ["?","?"], rows }};
    }}
    document.getElementById("status").textContent = "Saving...";
    try {{
        const resp = await fetch(`/api/save?table=${{TABLE}}`, {{
            method: "POST",
            headers: {{"Content-Type": "application/json"}},
            body: JSON.stringify(out, null, 2)
        }});
        const result = await resp.json();
        if (result.error) alert("Save error: " + result.error);
        else document.getElementById("status").textContent = "Saved";
    }} catch (e) {{
        alert("Save failed: " + e.message);
    }}
}}

async function regenerate(btn, key) {{
    btn.disabled = true;
    btn.textContent = "Working...";
    document.getElementById("status").textContent = "Regenerating " + key + "...";
    try {{
        const resp = await fetch(`/api/regenerate?table=${{TABLE}}&subtable=${{key}}`);
        const data = await resp.json();
        if (data.error) {{ alert("Error: " + data.error); return; }}
        const tbl = document.querySelector(`table[data-subtable="${{key}}"]`);
        if (!tbl || !data.rows) return;
        const tbody = tbl.querySelector("tbody");
        tbody.innerHTML = "";
        for (const row of data.rows) {{
            const tr = document.createElement("tr");
            if (row.T % 5 === 0) tr.classList.add("seg-border");
            const vals = row.values || [];
            const nCols = N_SUB * 2;
            tr.innerHTML = `<td class="t-col"><b>${{row.T}}</b></td>` +
                vals.slice(0, nCols).map((v, i) => {{
                    const sv = String(v);
                    const isEmpty = (sv === "-" || sv === "");
                    const css = isEmpty ? "dash" : "num";
                    const border = i === N_SUB ? " scale-border" : "";
                    return `<td class="${{css}}${{border}} edited" contenteditable="true" data-key="${{key}}" data-t="${{row.T}}" data-col="${{i}}">${{isEmpty ? "" : sv}}</td>`;
                }}).join("");
            tbody.appendChild(tr);
        }}
        saveAllEdits();
        document.getElementById("status").textContent = "Regenerated " + key;
        checkMonotonicity();
    }} catch (e) {{
        alert("Fetch error: " + e.message + "\\nIs the server running?");
    }} finally {{
        btn.disabled = false;
        btn.textContent = "Regenerate";
    }}
}}

loadEdits();
checkMonotonicity();
</script>
</body></html>'''

    html_path = subtables_dir / f'{name}.html'
    html_path.write_text(html)
    print(f"  HTML updated: {html_path}")


def main():
    if len(sys.argv) < 2:
        print("Usage: python assemble.py config.json")
        sys.exit(1)

    config_path = Path(sys.argv[1])
    config = load_config(config_path)
    base_dir = config_path.parent
    subtables_dir = base_dir / 'subtables'
    output_dir = base_dir / 'output'
    output_dir.mkdir(exist_ok=True)

    for name, tbl in config['tables'].items():
        print(f"\n{'='*50}")
        print(f"{name}")
        print(f"{'='*50}")
        assemble_csv(name, tbl, subtables_dir, output_dir)
        update_html(name, tbl, subtables_dir)
        validate(name, tbl, output_dir)


if __name__ == '__main__':
    main()
