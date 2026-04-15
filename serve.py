#!/usr/bin/env python3
"""
Local server for table OCR verification.
Serves HTML pages and provides API endpoints:
  GET  /api/regenerate?table=X&subtable=r0_s0  — re-OCR via Claude Vision
  POST /api/save?table=X                        — save extracted.json + rebuild CSV

Usage:
    python serve.py config.json [--port 8787]
"""

import argparse
import base64
import http.server
import json
import sys
from pathlib import Path

import anthropic
from dotenv import load_dotenv


def load_config(config_path):
    with open(config_path) as f:
        return json.load(f)


def compute_subtable_labels(tbl):
    """Compute row labels for each row group (subtable row index)."""
    start = tbl['row_range'][0]
    end = tbl['row_range'][1]
    first_seg = tbl.get('rows_in_first_segment', 6)
    per_seg = tbl.get('rows_per_segment', 5)
    segs_per_sub = tbl.get('segments_per_subtable', 3)
    step = -1 if start > end else 1

    total = abs(start - end) + 1
    all_labels = list(range(start, start + step * total, step))

    groups = {}
    pos = 0
    rg = 0
    while pos < len(all_labels):
        n = first_seg + per_seg * (segs_per_sub - 1) if rg == 0 else per_seg * segs_per_sub
        groups[rg] = all_labels[pos:pos + n]
        pos += n
        rg += 1
    return groups


def ocr_subtable(table_name, subtable_id, config, subtables_dir):
    """Re-OCR a subtable crop using Claude Vision."""
    crop_path = subtables_dir / table_name / f'{subtable_id}.png'
    if not crop_path.exists():
        return {'error': f'Crop not found: {crop_path}'}

    tbl = config['tables'][table_name]
    parts = subtable_id.split('_')
    row_group = int(parts[0][1:])
    scale_pair_idx = int(parts[1][1:])

    label_groups = compute_subtable_labels(tbl)
    labels = label_groups.get(row_group, [])
    if not labels:
        return {'error': f'Unknown row group {row_group}'}

    col_groups = tbl['column_groups']
    sub_cols = tbl['sub_columns']
    scales = col_groups[scale_pair_idx]
    n_vals = len(scales) * len(sub_cols)

    img_data = base64.standard_b64encode(crop_path.read_bytes()).decode('utf-8')

    placeholder = ', '.join(['_'] * n_vals)
    template_lines = [f'  {{"T": {l}, "values": [{placeholder}]}}' for l in labels]
    template = '[\n' + ',\n'.join(template_lines) + '\n]'

    sc_desc = ', '.join(f'{s} ({", ".join(sub_cols)})' for s in scales)

    client = anthropic.Anthropic()
    message = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=4096,
        messages=[{
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/png", "data": img_data},
                },
                {
                    "type": "text",
                    "text": (
                        f"This image shows a section of a norm table. "
                        f"IGNORE the header area at the top. ONLY read the data rows.\n\n"
                        f"Columns: {sc_desc}.\n"
                        f"There are exactly {len(labels)} data rows with row labels: "
                        f"{', '.join(str(l) for l in labels)}.\n\n"
                        f"For each row, read the {n_vals} data cells left to right. "
                        f'Replace each _ with an integer (1-2 digits) or "-" for empty.\n\n'
                        "CONSTRAINT: Within each column, every numeric value "
                        "must be EXACTLY 1 less than the previous numeric value above it "
                        "(skipping dashes). Equal values and jumps >1 are errors. "
                        "Dashes between values don't break the sequence. "
                        "Example: 25, -, 24, -, 23, 22 is correct. "
                        "25, -, 24, -, 24, 22 is WRONG. "
                        "25, -, 23, 22 is WRONG.\n\n"
                        "Do NOT add or remove rows. Return ONLY this JSON:\n\n"
                        f"{template}"
                    ),
                },
            ],
        }],
    )

    text = message.content[0].text.strip()
    if '```' in text:
        text = text.split('```')[1]
        if text.startswith('json'):
            text = text[4:]
        text = text.strip()

    try:
        rows = json.loads(text)
    except json.JSONDecodeError as e:
        return {'error': f'Parse failed: {e}', 'raw': text}

    # Enforce correct labels
    label_set = set(labels)
    t_to_vals = {r['T']: r['values'] for r in rows if isinstance(r.get('T'), int) and r['T'] in label_set}

    fixed = []
    for l in labels:
        vals = t_to_vals.get(l, ['-'] * n_vals)
        cleaned = []
        for v in (list(vals) + ['-'] * n_vals)[:n_vals]:
            if isinstance(v, int):
                cleaned.append(v)
            elif isinstance(v, str) and v.strip().lstrip('-').isdigit():
                cleaned.append(int(v.strip()))
            else:
                cleaned.append('-')
        fixed.append({'T': l, 'values': cleaned})

    return {'rows': fixed, 'scales': list(scales)}


class Handler(http.server.SimpleHTTPRequestHandler):
    config = None
    config_path = None
    subtables_dir = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(self.subtables_dir), **kwargs)

    def do_GET(self):
        parsed = __import__('urllib.parse', fromlist=['parse']).urlparse(self.path)
        if parsed.path == '/api/regenerate':
            params = __import__('urllib.parse', fromlist=['parse']).parse_qs(parsed.query)
            table = params.get('table', [None])[0]
            subtable = params.get('subtable', [None])[0]
            if not table or not subtable:
                self.send_json(400, {'error': 'Missing params'})
                return
            print(f"Regenerating {table}/{subtable}...")
            try:
                result = ocr_subtable(table, subtable, self.config, self.subtables_dir)
                print(f"  -> {len(result.get('rows', []))} rows")
            except Exception as e:
                result = {'error': str(e)}
                print(f"  -> ERROR: {e}")
            self.send_json(200, result)
            return
        super().do_GET()

    def do_POST(self):
        parsed = __import__('urllib.parse', fromlist=['parse']).urlparse(self.path)
        if parsed.path == '/api/save':
            params = __import__('urllib.parse', fromlist=['parse']).parse_qs(parsed.query)
            table = params.get('table', [None])[0]
            if not table:
                self.send_json(400, {'error': 'Missing table param'})
                return
            length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(length)
            try:
                data = json.loads(body)
                out_path = self.subtables_dir / table / 'extracted.json'
                with open(out_path, 'w') as f:
                    json.dump(data, f, indent=2)
                print(f"Saved {table}/extracted.json")

                import subprocess
                subprocess.run(
                    [sys.executable, 'assemble.py', str(self.config_path)],
                    cwd=str(self.config_path.parent),
                    capture_output=True, text=True, timeout=30
                )
                self.send_json(200, {'ok': True})
            except Exception as e:
                self.send_json(500, {'error': str(e)})
            return
        self.send_json(404, {'error': 'Not found'})

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store, no-cache, must-revalidate, max-age=0')
        super().end_headers()

    def send_json(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(body)


class ReusableHTTPServer(http.server.HTTPServer):
    allow_reuse_address = True


def main():
    parser = argparse.ArgumentParser(description='Table OCR verification server')
    parser.add_argument('config', help='Path to config.json')
    parser.add_argument('--port', type=int, default=8787)
    args = parser.parse_args()

    config_path = Path(args.config).resolve()
    load_dotenv(config_path.parent / '.env')

    config = load_config(config_path)
    subtables_dir = config_path.parent / 'subtables'

    Handler.config = config
    Handler.config_path = config_path
    Handler.subtables_dir = subtables_dir

    print(f"Serving at http://localhost:{args.port}")
    for name in config['tables']:
        print(f"  http://localhost:{args.port}/{name}.html")
    server = ReusableHTTPServer(('', args.port), Handler)
    server.serve_forever()


if __name__ == '__main__':
    main()
