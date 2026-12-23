"""Fullscreen replay of a saved player trajectory on the navigation map."""
import csv
import re
from pathlib import Path

import pygame as pg

from evac.config import ROOT, load_config

RESULTS = ROOT / "results"
ID_PATTERN = re.compile(r"[A-Za-z0-9_]{1,8}")


def list_participants():
    if not RESULTS.is_dir():
        return []
    names = [path.name for path in RESULTS.iterdir() if path.is_dir()]
    return sorted(names, key=str.lower)


def trajectory_path(participant_id, index):
    return RESULTS / participant_id / f"trajectory_{index}.csv"


def has_any_trajectory(participant_id):
    folder = RESULTS / participant_id
    return folder.is_dir() and any(folder.glob("trajectory_*.csv"))


def load_trajectory(path):
    points = []
    with path.open("r", encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        for row in reader:
            points.append((float(row["time_s"]), float(row["x"]), float(row["y"])))
    return points


def position_at(points, time_s):
    if not points:
        return None
    if time_s <= points[0][0]:
        return points[0][1], points[0][2]
    if time_s >= points[-1][0]:
        return points[-1][1], points[-1][2]
    low = 0
    high = len(points) - 1
    while low + 1 < high:
        mid = (low + high) // 2
        if points[mid][0] <= time_s:
            low = mid
        else:
            high = mid
    t0, x0, y0 = points[low]
    t1, x1, y1 = points[high]
    span = t1 - t0
    if span <= 0:
        return x1, y1
    u = (time_s - t0) / span
    return x0 + (x1 - x0) * u, y0 + (y1 - y0) * u


def fit_map(source, screen_size, bottom_reserve):
    sw, sh = screen_size
    src_w, src_h = source.get_size()
    avail_h = max(1, sh - bottom_reserve)
    scale = min(sw / src_w, avail_h / src_h)
    display_size = (max(1, round(src_w * scale)), max(1, round(src_h * scale)))
    image = pg.transform.smoothscale(source, display_size)
    rect = image.get_rect(center=(sw // 2, avail_h // 2))
    return image, rect


def source_to_screen(rect, source_size, point):
    src_w, src_h = source_size
    x, y = point
    px = rect.left + x / max(1, src_w - 1) * max(1, rect.width - 1)
    py = rect.top + y / max(1, src_h - 1) * max(1, rect.height - 1)
    return px, py


def _open_window():
    screen = pg.display.set_mode((1280, 720))
    pg.display.set_caption("Просмотр прохождения")
    pg.mouse.set_visible(True)
    return screen


def _fonts():
    return (
        pg.font.SysFont("arial", 34, bold=True),
        pg.font.SysFont("arial", 26),
        pg.font.SysFont("arial", 20),
    )


def _draw_text(screen, text, font, color, pos, center=False):
    surface = font.render(text, True, color)
    rect = surface.get_rect(center=pos) if center else surface.get_rect(topleft=pos)
    screen.blit(surface, rect)
    return rect


def choose_participant(screen, fonts):
    title_font, font, small_font = fonts
    typed = ""
    error = ""
    scroll = 0
    clock = pg.time.Clock()
    pg.key.start_text_input()
    try:
        while True:
            names = list_participants()
            width, height = screen.get_size()
            row_h = 42
            list_top = 150
            visible = max(1, (height - list_top - 90) // row_h)
            max_scroll = max(0, len(names) - visible)
            scroll = min(scroll, max_scroll)
            input_rect = pg.Rect(width // 2 + 40, 150, min(420, width // 2 - 80), 52)
            rows = []
            for i, name in enumerate(names[scroll:scroll + visible]):
                rows.append((pg.Rect(40, list_top + i * row_h, width // 2 - 80, row_h - 6), name))

            for event in pg.event.get():
                if event.type == pg.QUIT or (event.type == pg.KEYDOWN and event.key == pg.K_ESCAPE):
                    raise SystemExit
                if event.type == pg.KEYDOWN:
                    if event.key == pg.K_BACKSPACE:
                        typed = typed[:-1]
                        error = ""
                    elif event.key in (pg.K_RETURN, pg.K_KP_ENTER):
                        if ID_PATTERN.fullmatch(typed) and (RESULTS / typed).is_dir():
                            return typed
                        error = "Нет такой папки в results/"
                    elif event.key == pg.K_DOWN:
                        scroll = min(max_scroll, scroll + 1)
                    elif event.key == pg.K_UP:
                        scroll = max(0, scroll - 1)
                elif event.type == pg.TEXTINPUT:
                    for char in event.text:
                        if char.isascii() and (char.isalnum() or char == "_") and len(typed) < 8:
                            typed += char
                    error = ""
                elif event.type == pg.MOUSEWHEEL:
                    scroll = min(max_scroll, max(0, scroll - event.y))
                elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
                    for rect, name in rows:
                        if rect.collidepoint(event.pos):
                            return name

            screen.fill("#0b1220")
            _draw_text(screen, "Просмотр прохождения", title_font, "#f2f6fc", (width // 2, 48), center=True)
            _draw_text(screen, "Выберите папку или введите ID", small_font, "#aebdd0", (width // 2, 92), center=True)
            _draw_text(screen, "Папки results/", font, "#dce6f2", (40, 118))
            if not names:
                _draw_text(screen, "Папок пока нет", small_font, "#74849a", (40, list_top))
            for rect, name in rows:
                pg.draw.rect(screen, "#111c2e", rect, border_radius=8)
                label = name if has_any_trajectory(name) else f"{name} — нет траектории"
                color = "#f4f7fb" if has_any_trajectory(name) else "#ffb4b4"
                _draw_text(screen, label, small_font, color, (rect.x + 12, rect.y + 8))

            _draw_text(screen, "ID участника", font, "#dce6f2", (input_rect.x, 118))
            pg.draw.rect(screen, "#0b1321", input_rect, border_radius=10)
            pg.draw.rect(screen, "#43c7b7", input_rect, width=2, border_radius=10)
            shown = typed if typed else "например, P001"
            _draw_text(screen, shown, font, "#f4f7fb" if typed else "#74849a", (input_rect.x + 14, input_rect.y + 10))
            hint = error if error else "Enter — открыть · Esc — выход"
            _draw_text(screen, hint, small_font, "#ff9c9c" if error else "#74849a", (width // 2, height - 40), center=True)
            pg.display.flip()
            clock.tick(30)
    finally:
        pg.key.stop_text_input()


def choose_map(screen, fonts, participant_id, plans):
    title_font, font, small_font = fonts
    clock = pg.time.Clock()
    while True:
        width, height = screen.get_size()
        row_h = 48
        top = 140
        rows = []
        for index, plan in enumerate(plans, start=1):
            rows.append((pg.Rect(80, top + (index - 1) * row_h, width - 160, row_h - 8), index, plan))

        for event in pg.event.get():
            if event.type == pg.QUIT or (event.type == pg.KEYDOWN and event.key == pg.K_ESCAPE):
                raise SystemExit
            if event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
                for rect, index, _plan in rows:
                    if rect.collidepoint(event.pos) and trajectory_path(participant_id, index).is_file():
                        return index

        screen.fill("#0b1220")
        _draw_text(screen, f"Участник {participant_id}", title_font, "#f2f6fc", (width // 2, 48), center=True)
        _draw_text(screen, "Выберите карту", small_font, "#aebdd0", (width // 2, 92), center=True)
        for rect, index, plan in rows:
            path = trajectory_path(participant_id, index)
            available = path.is_file()
            pg.draw.rect(screen, "#111c2e" if available else "#1a1520", rect, border_radius=8)
            name = Path(plan.get("navigation_image", plan["image"])).stem.replace("_map", "")
            title = f"{index}. {name}"
            if index == 1:
                title += " — тренировка"
            if not available:
                title += " — нет записи"
            color = "#f4f7fb" if available else "#ffb4b4"
            _draw_text(screen, title, font, color, (rect.x + 16, rect.y + 8))
        _draw_text(screen, "Esc — выход", small_font, "#74849a", (width // 2, height - 40), center=True)
        pg.display.flip()
        clock.tick(30)


def play_map(screen, fonts, participant_id, index, plan):
    _title_font, font, small_font = fonts
    path = trajectory_path(participant_id, index)
    points = load_trajectory(path)
    if not points:
        return
    map_path = ROOT / plan.get("navigation_image", plan["image"])
    source = pg.image.load(str(map_path)).convert()
    source_size = source.get_size()
    bottom = 120
    image, rect = fit_map(source, screen.get_size(), bottom)
    duration = points[-1][0]
    time_s = 0.0
    playing = True
    speed = 1.0
    dragging = False
    clock = pg.time.Clock()
    screen_points = [source_to_screen(rect, source_size, (x, y)) for _, x, y in points]

    while True:
        width, height = screen.get_size()
        bar = pg.Rect(40, height - 58, width - 80, 16)
        dt = min(clock.tick(60) / 1000.0, 0.05)
        for event in pg.event.get():
            if event.type == pg.QUIT:
                raise SystemExit
            if event.type == pg.KEYDOWN:
                if event.key == pg.K_ESCAPE:
                    return
                if event.key == pg.K_SPACE:
                    playing = not playing
                    if playing and time_s >= duration:
                        time_s = 0.0
                elif event.key == pg.K_1:
                    speed = 1.0
                elif event.key == pg.K_2:
                    speed = 2.0
                elif event.key == pg.K_4:
                    speed = 4.0
            elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
                if bar.inflate(0, 16).collidepoint(event.pos):
                    dragging = True
                    time_s = duration * min(1.0, max(0.0, (event.pos[0] - bar.left) / max(1, bar.width)))
                    playing = False
            elif event.type == pg.MOUSEBUTTONUP and event.button == 1:
                dragging = False
            elif event.type == pg.MOUSEMOTION and dragging:
                time_s = duration * min(1.0, max(0.0, (event.pos[0] - bar.left) / max(1, bar.width)))

        if playing:
            time_s += dt * speed
            if time_s >= duration:
                time_s = duration
                playing = False

        screen.fill("#111111")
        screen.blit(image, rect)
        if len(screen_points) >= 2:
            pg.draw.lines(screen, (40, 170, 255), False, screen_points, 3)
        current = position_at(points, time_s)
        if current is not None:
            px, py = source_to_screen(rect, source_size, current)
            pg.draw.circle(screen, (255, 210, 40), (round(px), round(py)), 7)

        name = Path(plan.get("navigation_image", plan["image"])).stem.replace("_map", "")
        label = f"{participant_id} · {index}. {name}"
        if index == 1:
            label += " · тренировка"
        _draw_text(screen, label, font, "white", (40, height - 108))
        state = "пауза" if not playing else f"{speed:.0f}×"
        _draw_text(
            screen,
            f"{time_s:.1f} / {duration:.1f} с · {state} · пробел — пуск/пауза · 1/2/4 — скорость · Esc — к картам",
            small_font,
            "#d0d0d0",
            (40, height - 82),
        )
        pg.draw.rect(screen, "#333333", bar, border_radius=6)
        fill = bar.copy()
        fill.width = max(0, round(bar.width * (0 if duration <= 0 else time_s / duration)))
        pg.draw.rect(screen, "#43c7b7", fill, border_radius=6)
        knob_x = bar.left + fill.width
        pg.draw.circle(screen, "white", (knob_x, bar.centery), 8)
        pg.display.flip()


def run_replay(participant_id=None):
    screen = _open_window()
    fonts = _fonts()
    if participant_id is not None and not (RESULTS / participant_id).is_dir():
        print(f"Нет папки results/{participant_id}")
        participant_id = None
    if participant_id is None:
        participant_id = choose_participant(screen, fonts)
    saved_config = RESULTS / participant_id / "experiment_config.json"
    config = load_config(saved_config if saved_config.is_file() else None)
    plans = config["plans"]
    while True:
        index = choose_map(screen, fonts, participant_id, plans)
        play_map(screen, fonts, participant_id, index, plans[index - 1])
