# table-ocr

Extract structured data from photographed/scanned tables using grid detection, Claude Vision OCR, and an interactive verification UI.

## Approach

1. **Crop** — Detect grid lines in the source image, split into small subtables (e.g. 2 column groups × 3 row segments = ~15 rows × 8 values each)
2. **OCR** — Use Claude Vision to extract values from each subtable crop, with structured prompting (exact row labels, column names, and monotonicity constraints)
3. **Verify** — Interactive HTML UI shows each crop side-by-side with extracted values. Click cells to edit, violations highlight in red, save writes back directly
4. **Assemble** — Merge verified subtables into a single CSV

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

Create `.env` with your Anthropic API key (for the Regenerate button):
```
ANTHROPIC_API_KEY=sk-ant-...
```

## Usage

### 1. Configure

Copy `config_example.json` to `config.json` and edit:

```json
{
  "tables": {
    "my_table": {
      "image": "images/my_table.png",
      "column_groups": [["Scale_A", "Scale_B"], ["Scale_C", "Scale_D"]],
      "sub_columns": ["G1", "G2", "G3", "G4"],
      "row_label": "T",
      "row_range": [90, 30],
      "rows_in_first_segment": 6,
      "rows_per_segment": 5,
      "segments_per_subtable": 3
    }
  }
}
```

- `column_groups`: pairs of column group names (each pair becomes one subtable width)
- `sub_columns`: sub-column labels within each group
- `row_range`: [start, end] of row labels (descending)
- `rows_in_first_segment`: the first segment between grid lines may have more rows
- `rows_per_segment`: rows between subsequent grid lines
- `segments_per_subtable`: how many segments to group vertically per subtable

### 2. Crop

```bash
python crop.py config.json
```

Creates `subtables/{table_name}/r{row}_s{scale}.png` for each subtable.

### 3. Initial OCR (optional)

Run Claude Vision on all subtables to get a starting point. Or skip this and use the Regenerate button in the UI per subtable.

### 4. Verify & correct

```bash
python serve.py config.json
# Open http://localhost:8787/{table_name}.html
```

Features:
- **Side-by-side** crop image and editable table
- **Click a cell** to select its content, type to replace
- **Red highlighting** on monotonicity violations (value must decrease by exactly 1 between consecutive non-empty cells in each column)
- **+ Row / - Row** to add/remove rows
- **Regenerate** re-runs Claude Vision OCR on that subtable
- **Save** writes `extracted.json` and rebuilds the CSV
- Edits auto-save to browser localStorage

### 5. Assemble CSV

```bash
python assemble.py config.json
```

Reads `subtables/{name}/extracted.json` files, outputs `output/{name}.csv`.

## Validation

Each column is checked for strict monotonicity: consecutive non-empty values must differ by exactly 1 (decreasing). Violations show as:
- **Red cells** in the UI
- **Printed warnings** from `assemble.py`
