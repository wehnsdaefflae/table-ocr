#!/usr/bin/env python3
"""
Crop a table image into small subtables for precise OCR.

Detects grid lines automatically, then crops into subtables of
N column-group pairs × M row segments. Each subtable includes
the row-label column and column-group headers.

Usage:
    python crop.py config.json
"""

import json
import sys

import cv2
import numpy as np
from pathlib import Path


def detect_lines(gray, direction, min_length_frac=0.08):
    """Detect horizontal or vertical lines via morphological operations."""
    h, w = gray.shape
    _, binary = cv2.threshold(gray, 180, 255, cv2.THRESH_BINARY_INV)

    if direction == 'horizontal':
        kernel_len = max(int(w * min_length_frac), 20)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_len, 1))
    else:
        kernel_len = max(int(h * min_length_frac), 20)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, kernel_len))

    detected = cv2.erode(binary, kernel, iterations=1)
    detected = cv2.dilate(detected, kernel, iterations=1)

    if direction == 'horizontal':
        proj = np.sum(detected, axis=1) / 255
        total = w
    else:
        proj = np.sum(detected, axis=0) / 255
        total = h

    threshold = total * 0.05
    positions = []
    in_line = False
    start = 0
    for i, val in enumerate(proj):
        if val > threshold and not in_line:
            in_line = True
            start = i
        elif val <= threshold and in_line:
            in_line = False
            mid = (start + i) // 2
            if not positions or mid - positions[-1] >= 5:
                positions.append(mid)
    if in_line:
        mid = (start + len(proj) - 1) // 2
        if not positions or mid - positions[-1] >= 5:
            positions.append(mid)
    return positions


def merge_double_lines(positions, gap=15):
    """Merge double lines into single boundaries."""
    if not positions:
        return []
    merged = [positions[0]]
    for p in positions[1:]:
        if p - merged[-1] < gap:
            merged[-1] = (merged[-1] + p) // 2
        else:
            merged.append(p)
    return merged


def find_header_data_split(h_lines, min_gap=80):
    """Find where header ends and data begins (largest gap)."""
    for i in range(len(h_lines) - 1):
        if h_lines[i + 1] - h_lines[i] > min_gap:
            return i
    return 0


def process_image(name, image_path, table_config, output_dir):
    """Detect grid and crop one image into subtables."""
    img = cv2.imread(str(image_path))
    if img is None:
        print(f"  ERROR: Cannot read {image_path}")
        return []
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape

    h_lines = merge_double_lines(detect_lines(gray, 'horizontal'))
    v_lines = merge_double_lines(detect_lines(gray, 'vertical'))

    print(f"\n{name}: {w}x{h}")
    print(f"  H-lines ({len(h_lines)}): {h_lines}")
    print(f"  V-lines ({len(v_lines)}): {v_lines}")

    header_idx = find_header_data_split(h_lines)
    header_top = h_lines[0] if h_lines else 0
    header_bottom = h_lines[header_idx]

    data_h = h_lines[header_idx:]
    print(f"  Header lines: {h_lines[:header_idx+1]}")
    print(f"  Data h-lines ({len(data_h)}): {data_h}")

    # Row-label column (narrow leftmost column)
    if v_lines[0] < 150:
        label_right = v_lines[0]
    else:
        label_right = min(50, v_lines[0] // 3)

    # Scale group edges
    scale_edges = merge_double_lines([label_right] + v_lines + [w], gap=20)
    n_col_groups = len(scale_edges) - 1
    print(f"  Column group edges ({len(scale_edges)}): {scale_edges}")

    # Pair column groups according to config
    col_group_pairs = table_config.get('column_groups', [])
    cols_per_pair = len(col_group_pairs[0]) if col_group_pairs else 2
    n_data_groups = len(col_group_pairs) * cols_per_pair
    data_edges = scale_edges[:n_data_groups + 1]

    scale_pairs = []
    for i in range(0, n_data_groups, cols_per_pair):
        left = data_edges[i]
        right = data_edges[min(i + cols_per_pair, len(data_edges) - 1)]
        scale_pairs.append((left, right))
    print(f"  Scale pairs ({len(scale_pairs)}): {scale_pairs}")

    # Row groups: group N consecutive segments
    segs_per_subtable = table_config.get('segments_per_subtable', 3)
    row_groups = []
    for i in range(0, len(data_h) - 1, segs_per_subtable):
        top = data_h[i]
        bot = data_h[min(i + segs_per_subtable, len(data_h) - 1)]
        row_groups.append((top, bot))
    print(f"  Row groups ({len(row_groups)}): {row_groups}")

    # Crop subtables
    img_dir = output_dir / name
    img_dir.mkdir(parents=True, exist_ok=True)

    subtables = []
    for ri, (row_top, row_bot) in enumerate(row_groups):
        for si, (scale_left, scale_right) in enumerate(scale_pairs):
            # Header strip
            header_strip = img[header_top:header_bottom + 1, scale_left:scale_right]
            label_header = img[header_top:header_bottom + 1, 0:label_right]
            header_composite = np.hstack([label_header, header_strip])

            # Data region with label column
            label_col = img[row_top:row_bot, 0:label_right]
            data_region = img[row_top:row_bot, scale_left:scale_right]
            data_composite = np.hstack([label_col, data_region])

            # Match widths
            hw, dw = header_composite.shape[1], data_composite.shape[1]
            if hw != dw:
                target_w = max(hw, dw)
                if hw < target_w:
                    header_composite = cv2.copyMakeBorder(
                        header_composite, 0, 0, 0, target_w - hw,
                        cv2.BORDER_CONSTANT, value=(255, 255, 255))
                if dw < target_w:
                    data_composite = cv2.copyMakeBorder(
                        data_composite, 0, 0, 0, target_w - dw,
                        cv2.BORDER_CONSTANT, value=(255, 255, 255))

            subtable_img = np.vstack([header_composite, data_composite])
            fname = f'r{ri}_s{si}.png'
            cv2.imwrite(str(img_dir / fname), subtable_img)
            subtables.append({'name': fname, 'row_group': ri, 'scale_pair': si})

    print(f"  Generated {len(subtables)} subtable crops in {img_dir}/")
    return subtables


def main():
    if len(sys.argv) < 2:
        print("Usage: python crop.py config.json")
        sys.exit(1)

    config_path = Path(sys.argv[1])
    with open(config_path) as f:
        config = json.load(f)

    base_dir = config_path.parent
    output_dir = base_dir / 'subtables'
    output_dir.mkdir(exist_ok=True)

    for name, tbl in config['tables'].items():
        image_path = base_dir / tbl['image']
        process_image(name, image_path, tbl, output_dir)


if __name__ == '__main__':
    main()
