"""Build a wall mask from the blind evacuation plan.

White pixels are floor, black pixels are walls. The script writes a candidate
mask and an overlay for review; it does not replace assets/evac_plan_walkable.png.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import pygame as pg

ROOT = Path(__file__).resolve().parent
DEFAULT_PLAN = ROOT / "assets" / "evac_plan_blind.jpeg"
DEFAULT_CONFIG = ROOT / "experiment_config.json"
DEFAULT_MASK = ROOT / "results" / "evac_plan_walkable_candidate.png"
DEFAULT_OVERLAY = ROOT / "results" / "evac_plan_walkable_overlay.png"

DARK_LUMA = 90
WALL_MIN_PIXELS = 40
THIN_MAX = 8
THIN_MIN_LENGTH = 20
START_CLEAR_PX = 14
OVAL_U = (0.82, 0.95)
OVAL_V = (0.40, 0.70)


def luminance(color):
    return 0.2126 * color.r + 0.7152 * color.g + 0.0722 * color.b


def is_red_sign(color):
    return color.r >= 100 and color.r > color.g * 1.35 and color.r > color.b * 1.35


def is_green_plaque(color):
    return color.g >= 80 and color.g > color.r * 1.15 and color.g > color.b * 1.15


def load_plan_surface(path):
    image = pg.image.load(str(path)).convert()
    return image


def dark_wall_pixels(image):
    width, height = image.get_size()
    dark = [[False] * width for _ in range(height)]
    for y in range(height):
        for x in range(width):
            color = image.get_at((x, y))
            if luminance(color) < DARK_LUMA and not is_red_sign(color) and not is_green_plaque(color):
                dark[y][x] = True
    return dark


def connected_components(dark):
    height = len(dark)
    width = len(dark[0])
    seen = [[False] * width for _ in range(height)]
    components = []
    for y in range(height):
        for x in range(width):
            if not dark[y][x] or seen[y][x]:
                continue
            stack = [(x, y)]
            seen[y][x] = True
            points = []
            min_x = max_x = x
            min_y = max_y = y
            while stack:
                cx, cy = stack.pop()
                points.append((cx, cy))
                min_x = min(min_x, cx)
                max_x = max(max_x, cx)
                min_y = min(min_y, cy)
                max_y = max(max_y, cy)
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= nx < width and 0 <= ny < height and dark[ny][nx] and not seen[ny][nx]:
                        seen[ny][nx] = True
                        stack.append((nx, ny))
            components.append({
                "points": points,
                "size": len(points),
                "bbox": (min_x, min_y, max_x, max_y),
            })
    return components


def component_box(component):
    min_x, min_y, max_x, max_y = component["bbox"]
    return max_x - min_x + 1, max_y - min_y + 1


def is_start_marker(component, start_px):
    width, height = component_box(component)
    if component["size"] > 260 or width > 24 or height > 24:
        return False
    cx = sum(x for x, _ in component["points"]) / component["size"]
    cy = sum(y for _, y in component["points"]) / component["size"]
    return abs(cx - start_px[0]) <= 20 and abs(cy - start_px[1]) <= 20


def dark_side_coverage(dark, min_x, min_y, max_x, max_y, side):
    height = len(dark)
    width = len(dark[0])
    if side in ("top", "bottom"):
        span = max_x - min_x + 1
        hits = 0
        y0 = min_y if side == "top" else max_y
        for x in range(min_x, max_x + 1):
            if any(
                0 <= y < height and 0 <= x < width and dark[y][x]
                for y in range(y0 - 2, y0 + 3)
            ):
                hits += 1
        return hits / span
    span = max_y - min_y + 1
    hits = 0
    x0 = min_x if side == "left" else max_x
    for y in range(min_y, max_y + 1):
        if any(
            0 <= y < height and 0 <= x < width and dark[y][x]
            for x in range(x0 - 2, x0 + 3)
        ):
            hits += 1
    return hits / span


def is_furniture_bbox(dark, bbox):
    min_x, min_y, max_x, max_y = bbox
    width = max_x - min_x + 1
    height = max_y - min_y + 1
    if width < 6 or height < 6 or width > 120 or height > 120:
        return False
    coverages = [
        dark_side_coverage(dark, min_x, min_y, max_x, max_y, side)
        for side in ("top", "bottom", "left", "right")
    ]
    if sum(coverage >= 0.55 for coverage in coverages) < 3:
        return False
    interior = 0
    total = 0
    for y in range(min_y + 3, max_y - 2):
        for x in range(min_x + 3, max_x - 2):
            total += 1
            if dark[y][x]:
                interior += 1
    if total == 0:
        return True
    return interior <= max(8, total * 0.2)


def boxes_overlap(box_a, box_b, pad=3):
    a0, a1, a2, a3 = box_a
    b0, b1, b2, b3 = box_b
    return not (a2 + pad < b0 or b2 + pad < a0 or a3 + pad < b1 or b3 + pad < a1)


def is_hollow_bbox(dark, bbox):
    min_x, min_y, max_x, max_y = bbox
    width = max_x - min_x + 1
    height = max_y - min_y + 1
    if width < 10 or height < 8 or width > 120 or height > 120:
        return False
    interior = 0
    total = 0
    border = 0
    for y in range(min_y, max_y + 1):
        for x in range(min_x, max_x + 1):
            on_border = x <= min_x + 2 or x >= max_x - 2 or y <= min_y + 2 or y >= max_y - 2
            if on_border:
                if dark[y][x]:
                    border += 1
            else:
                total += 1
                if dark[y][x]:
                    interior += 1
    if border < 16 or total == 0:
        return False
    return interior <= max(8, total * 0.15)


def is_furniture_leftover(component, furniture_boxes):
    width, height = component_box(component)
    if min(width, height) > 6:
        return False
    return any(boxes_overlap(component["bbox"], box) for box in furniture_boxes)


def is_furniture_or_symbol(component, dark):
    return is_furniture_bbox(dark, component["bbox"])


def is_wall_component(component):
    width, height = component_box(component)
    short_side = min(width, height)
    long_side = max(width, height)
    if component["size"] < WALL_MIN_PIXELS:
        return False
    if short_side <= THIN_MAX and long_side >= THIN_MIN_LENGTH:
        return True
    if component["size"] >= 250 and long_side >= 80:
        return True
    return False


def paint_points(mask, points, value):
    for x, y in points:
        mask[y][x] = value


def horizontal_runs(mask, y):
    width = len(mask[0])
    runs = []
    x = 0
    while x < width:
        if not mask[y][x]:
            x += 1
            continue
        start = x
        while x < width and mask[y][x]:
            x += 1
        runs.append((start, x - 1))
    return runs


def vertical_thickness(mask, x, y):
    height = len(mask)
    top = y
    while top > 0 and mask[top - 1][x]:
        top -= 1
    bottom = y
    while bottom + 1 < height and mask[bottom + 1][x]:
        bottom += 1
    return bottom - top + 1


def horizontal_thickness(mask, x, y):
    width = len(mask[0])
    left = x
    while left > 0 and mask[y][left - 1]:
        left -= 1
    right = x
    while right + 1 < width and mask[y][right + 1]:
        right += 1
    return right - left + 1


def vertical_runs(mask, x):
    height = len(mask)
    runs = []
    y = 0
    while y < height:
        if not mask[y][x]:
            y += 1
            continue
        start = y
        while y < height and mask[y][x]:
            y += 1
        runs.append((start, y - 1))
    return runs


def columns_with_span(mask, x0, x1, y0, y1, min_ratio):
    span = y1 - y0 + 1
    found = []
    for x in range(x0, x1 + 1):
        dark_count = sum(1 for y in range(y0, y1 + 1) if mask[y][x])
        if dark_count >= span * min_ratio:
            found.append(x)
    return found


def rows_with_span(mask, x0, x1, y0, y1, min_ratio):
    span = x1 - x0 + 1
    found = []
    for y in range(y0, y1 + 1):
        dark_count = sum(1 for x in range(x0, x1 + 1) if mask[y][x])
        if dark_count >= span * min_ratio:
            found.append(y)
    return found


def clear_stair_interior(mask, min_x, min_y, max_x, max_y, vertical_hatch):
    height = len(mask)
    width = len(mask[0])
    search = 40
    if vertical_hatch:
        x0 = max(0, min_x - search)
        x1 = min(width - 1, max_x + search)
        y0 = max(0, min_y - 4)
        y1 = min(height - 1, max_y + 4)
        line_xs = columns_with_span(mask, x0, x1, y0, y1, 0.55)
        left_candidates = [x for x in line_xs if x <= min_x + 2]
        right_candidates = [x for x in line_xs if x >= max_x - 2]
        if not left_candidates or not right_candidates:
            return
        left, right = max(left_candidates), min(right_candidates)
        if right - left < 16:
            return
        rail_rows = rows_with_span(mask, left, right, max(0, min_y - search), min(height - 1, max_y + search), 0.55)
        top_candidates = [y for y in rail_rows if y <= min_y + 2]
        bottom_candidates = [y for y in rail_rows if y >= max_y - 2]
        if not top_candidates or not bottom_candidates:
            return
        top, bottom = max(top_candidates), min(bottom_candidates)
        if bottom - top < 16:
            return
        for y in range(top + 2, bottom - 1):
            for x in range(left + 2, right - 1):
                mask[y][x] = False
        return
    y0 = max(0, min_y - search)
    y1 = min(height - 1, max_y + search)
    rail_cols = [
        x
        for x in columns_with_span(
            mask,
            max(0, min_x - search),
            min(width - 1, max_x + search),
            max(0, min_y),
            min(height - 1, max_y),
            0.55,
        )
        if min_x - 6 <= x <= max_x + 6
    ]
    left_candidates = [x for x in rail_cols if x <= min_x + 2]
    right_candidates = [x for x in rail_cols if x >= max_x - 2]
    if not left_candidates or not right_candidates:
        # Horizontal stair cluster may extend into a neighbour symbol; keep the inner side walls.
        if len(rail_cols) < 2:
            return
        left, right = min(rail_cols), max(rail_cols)
    else:
        left, right = max(left_candidates), min(right_candidates)
    if right - left < 16:
        return
    rail_rows = rows_with_span(mask, left, right, y0, y1, 0.55)
    top_candidates = [y for y in rail_rows if y <= min_y + 2]
    bottom_candidates = [y for y in rail_rows if y >= max_y - 2]
    if top_candidates and bottom_candidates:
        top, bottom = max(top_candidates), min(bottom_candidates)
    elif len(rail_rows) >= 2:
        top, bottom = min(rail_rows), max(rail_rows)
    else:
        top, bottom = min_y, max_y
    if bottom - top < 16:
        return
    for y in range(top + 2, bottom - 1):
        for x in range(left + 2, right - 1):
            mask[y][x] = False


def remove_stair_treads(mask):
    """Clear stair hatch marks and keep the surrounding stairwell walls."""
    height = len(mask)
    width = len(mask[0])

    vertical_marks = []
    for x in range(width):
        for start, end in vertical_runs(mask, x):
            length = end - start + 1
            if 8 <= length <= 75 and horizontal_thickness(mask, x, (start + end) // 2) <= 3:
                vertical_marks.append((x, start, end))

    used = [False] * len(vertical_marks)
    for i, (x, start, end) in enumerate(vertical_marks):
        if used[i]:
            continue
        cluster = [i]
        used[i] = True
        changed = True
        while changed:
            changed = False
            for j, (ox, ostart, oend) in enumerate(vertical_marks):
                if used[j]:
                    continue
                if any(abs(ox - vertical_marks[k][0]) <= 18 and
                       not (oend < vertical_marks[k][1] - 4 or ostart > vertical_marks[k][2] + 4)
                       for k in cluster):
                    used[j] = True
                    cluster.append(j)
                    changed = True
        if len(cluster) < 5:
            continue
        xs = [vertical_marks[k][0] for k in cluster]
        ys = [vertical_marks[k][1] for k in cluster] + [vertical_marks[k][2] for k in cluster]
        if max(xs) - min(xs) > 90 or max(ys) - min(ys) > 90:
            continue
        clear_stair_interior(mask, min(xs), min(ys), max(xs), max(ys), True)

    horizontal_marks = []
    for y in range(height):
        for start, end in horizontal_runs(mask, y):
            length = end - start + 1
            if 10 <= length <= 55 and vertical_thickness(mask, (start + end) // 2, y) <= 4:
                horizontal_marks.append((y, start, end))

    used = [False] * len(horizontal_marks)
    for i, (y, start, end) in enumerate(horizontal_marks):
        if used[i]:
            continue
        cluster = [i]
        used[i] = True
        changed = True
        while changed:
            changed = False
            for j, (oy, ostart, oend) in enumerate(horizontal_marks):
                if used[j]:
                    continue
                if any(abs(oy - horizontal_marks[k][0]) <= 18 and
                       not (oend < horizontal_marks[k][1] - 4 or ostart > horizontal_marks[k][2] + 4)
                       for k in cluster):
                    used[j] = True
                    cluster.append(j)
                    changed = True
        if len(cluster) < 5:
            continue
        starts = sorted(horizontal_marks[k][1] for k in cluster)
        ends = sorted(horizontal_marks[k][2] for k in cluster)
        median_start = starts[len(starts) // 2]
        median_end = ends[len(ends) // 2]
        cluster = [
            k for k in cluster
            if abs(horizontal_marks[k][1] - median_start) <= 8
            and abs(horizontal_marks[k][2] - median_end) <= 8
        ]
        if len(cluster) < 5:
            continue
        ys = [horizontal_marks[k][0] for k in cluster]
        xs = [horizontal_marks[k][1] for k in cluster] + [horizontal_marks[k][2] for k in cluster]
        if max(ys) - min(ys) > 90 or max(xs) - min(xs) > 90:
            continue
        clear_stair_interior(mask, min(xs), min(ys), max(xs), max(ys), False)


def row_coverage(mask, y, x0, x1):
    if x1 < x0:
        return 0.0
    return sum(1 for x in range(x0, x1 + 1) if mask[y][x]) / (x1 - x0 + 1)


def remove_spiral_marks(mask):
    """Clear leftover spiral marks inside a small closed wall box."""
    height = len(mask)
    width = len(mask[0])
    columns = []
    for x in range(width):
        for y0, y1 in vertical_runs(mask, x):
            if y1 - y0 + 1 >= 20:
                columns.append((x, y0, y1))
    boxes = []
    for left, left_top, left_bottom in columns:
        for right, right_top, right_bottom in columns:
            if not (16 <= right - left <= 45):
                continue
            overlap_top = max(left_top, right_top)
            overlap_bottom = min(left_bottom, right_bottom)
            if overlap_bottom - overlap_top < 16:
                continue
            top = None
            for y in range(max(0, overlap_top - 2), min(height, overlap_top + 6)):
                if row_coverage(mask, y, left, right) >= 0.7:
                    top = y
                    break
            bottom = None
            for y in range(min(height - 1, overlap_bottom + 2), max(-1, overlap_bottom - 6), -1):
                if row_coverage(mask, y, left, right) >= 0.7:
                    bottom = y
                    break
            if top is None or bottom is None or not (16 <= bottom - top <= 70):
                continue
            interior = 0
            for y in range(top + 2, bottom - 1):
                for x in range(left + 2, right - 1):
                    if mask[y][x]:
                        interior += 1
            if interior >= 30:
                boxes.append((left, top, right, bottom))
    for left, top, right, bottom in boxes:
        for y in range(top + 2, bottom - 1):
            for x in range(left + 2, right - 1):
                mask[y][x] = False
        # The spiral centre can stick through the right wall into the landing.
        for y in range(top + 2, bottom - 1):
            for x in range(right + 1, min(width, right + 13)):
                if not mask[y][x]:
                    continue
                if vertical_thickness(mask, x, y) >= 16 or horizontal_thickness(mask, x, y) >= 16:
                    continue
                mask[y][x] = False


def add_oval_table(mask, dark, image_size):
    width, height = image_size
    x0 = int(OVAL_U[0] * (width - 1))
    x1 = int(OVAL_U[1] * (width - 1))
    y0 = int(OVAL_V[0] * (height - 1))
    y1 = int(OVAL_V[1] * (height - 1))
    oval = [[False] * width for _ in range(height)]
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            if dark[y][x]:
                oval[y][x] = True
    points = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1) if oval[y][x]]
    if len(points) < 40:
        return
    cx = sum(x for x, _ in points) / len(points)
    cy = sum(y for _, y in points) / len(points)
    rx = max(abs(x - cx) for x, _ in points)
    ry = max(abs(y - cy) for _, y in points)
    steps = max(180, int(2 * 3.1416 * max(rx, ry)))
    for i in range(steps):
        angle = 2 * math.pi * i / steps
        x = int(round(cx + rx * math.cos(angle)))
        y = int(round(cy + ry * math.sin(angle)))
        for oy in range(-1, 2):
            for ox in range(-1, 2):
                nx, ny = x + ox, y + oy
                if 0 <= nx < width and 0 <= ny < height:
                    mask[ny][nx] = True


def remove_speckles(mask, min_size=12):
    height = len(mask)
    width = len(mask[0])
    seen = [[False] * width for _ in range(height)]
    for y in range(height):
        for x in range(width):
            if not mask[y][x] or seen[y][x]:
                continue
            stack = [(x, y)]
            seen[y][x] = True
            blob = []
            while stack:
                cx, cy = stack.pop()
                blob.append((cx, cy))
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= nx < width and 0 <= ny < height and mask[ny][nx] and not seen[ny][nx]:
                        seen[ny][nx] = True
                        stack.append((nx, ny))
            if len(blob) < min_size:
                for px, py in blob:
                    mask[py][px] = False


def dilate_walls(mask, radius=1):
    height = len(mask)
    width = len(mask[0])
    source = [row[:] for row in mask]
    for y in range(height):
        for x in range(width):
            if not source[y][x]:
                continue
            for oy in range(-radius, radius + 1):
                for ox in range(-radius, radius + 1):
                    nx, ny = x + ox, y + oy
                    if 0 <= nx < width and 0 <= ny < height:
                        mask[ny][nx] = True


def clear_disk(mask, center, radius):
    height = len(mask)
    width = len(mask[0])
    cx, cy = center
    radius_sq = radius * radius
    for y in range(max(0, cy - radius), min(height, cy + radius + 1)):
        for x in range(max(0, cx - radius), min(width, cx + radius + 1)):
            if (x - cx) ** 2 + (y - cy) ** 2 <= radius_sq:
                mask[y][x] = False


def build_wall_mask(image, start_uv):
    width, height = image.get_size()
    dark = dark_wall_pixels(image)
    components = connected_components(dark)
    start_px = (
        int(round(start_uv[0] * (width - 1))),
        int(round(start_uv[1] * (height - 1))),
    )
    walls = [[False] * width for _ in range(height)]
    furniture_boxes = [
        component["bbox"]
        for component in components
        if is_furniture_or_symbol(component, dark)
    ]
    for component in components:
        if is_wall_component(component):
            continue
        if is_hollow_bbox(dark, component["bbox"]):
            furniture_boxes.append(component["bbox"])
    for component in components:
        if is_start_marker(component, start_px):
            continue
        if is_furniture_or_symbol(component, dark):
            continue
        if is_furniture_leftover(component, furniture_boxes):
            continue
        if is_wall_component(component):
            paint_points(walls, component["points"], True)
    remove_stair_treads(walls)
    remove_spiral_marks(walls)
    remove_speckles(walls)
    add_oval_table(walls, dark, (width, height))
    # Keep the mask on the floor plan and its outer border.
    x0 = int(0.240 * (width - 1))
    x1 = int(0.985 * (width - 1))
    y0 = int(0.255 * (height - 1))
    y1 = int(0.805 * (height - 1))
    for y in range(height):
        for x in range(width):
            if x < x0 or x > x1 or y < y0 or y > y1:
                walls[y][x] = False
    dilate_walls(walls, 1)
    clear_disk(walls, start_px, START_CLEAR_PX)
    return walls


def mask_to_surface(walls):
    height = len(walls)
    width = len(walls[0])
    surface = pg.Surface((width, height))
    surface.fill((255, 255, 255))
    for y in range(height):
        for x in range(width):
            if walls[y][x]:
                surface.set_at((x, y), (0, 0, 0))
    return surface


def overlay_surface(plan, walls):
    overlay = plan.copy()
    height = len(walls)
    width = len(walls[0])
    for y in range(height):
        for x in range(width):
            if walls[y][x]:
                overlay.set_at((x, y), (220, 30, 30))
    return overlay


def load_start(config_path):
    with Path(config_path).open("r", encoding="utf-8") as file:
        config = json.load(file)
    return tuple(config["plans"][0]["start"])


def parse_args():
    parser = argparse.ArgumentParser(description="Построить кандидат маски стен по слепой карте")
    parser.add_argument("--plan", default=str(DEFAULT_PLAN))
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--mask", default=str(DEFAULT_MASK))
    parser.add_argument("--overlay", default=str(DEFAULT_OVERLAY))
    return parser.parse_args()


def main():
    args = parse_args()
    pg.init()
    pg.display.set_mode((1, 1))
    try:
        plan = load_plan_surface(args.plan)
        walls = build_wall_mask(plan, load_start(args.config))
        mask_path = Path(args.mask)
        overlay_path = Path(args.overlay)
        mask_path.parent.mkdir(parents=True, exist_ok=True)
        overlay_path.parent.mkdir(parents=True, exist_ok=True)
        pg.image.save(mask_to_surface(walls), str(mask_path))
        pg.image.save(overlay_surface(plan, walls), str(overlay_path))
        wall_pixels = sum(1 for row in walls for cell in row if cell)
        print(f"mask: {mask_path}")
        print(f"overlay: {overlay_path}")
        print(f"wall pixels: {wall_pixels}")
    finally:
        pg.quit()


if __name__ == "__main__":
    main()
