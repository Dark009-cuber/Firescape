"""Evacuation-map experiment: full preview, then WASD navigation with a
circular field of view. EyeLink records gaze when --live or --mock is used.

Run from this folder, e.g.:
    python simple.py
    python simple.py --mock
    python simple.py --live P001
"""
import argparse
import json
import math
import re
import time
from pathlib import Path

import pygame as pg

HOST = "100.1.1.1"
ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "experiment_config.json"

# Initialized by main(); functions below use these globals to keep the
# experiment functions easy to read.
eye = None
pylink = None
CalibrationGraphics = None
screen = None
font = None
small_font = None


class Plan:
    def __init__(self, config, screen_size):
        self.config = config
        self.path = ROOT / config["image"]
        if not self.path.is_file():
            raise FileNotFoundError(f"Не найдена картинка плана: {self.path}")

        self.source = pg.image.load(str(self.path)).convert()
        self.source_w, self.source_h = self.source.get_size()
        sw, sh = screen_size
        scale = min(sw / self.source_w, sh / self.source_h)
        display_size = (max(1, round(self.source_w * scale)),
                        max(1, round(self.source_h * scale)))
        self.image = pg.transform.smoothscale(self.source, display_size)
        self.rect = self.image.get_rect(center=(sw // 2, sh // 2))

        self.start = tuple(config["start"])
        self.exits = [tuple(point) for point in config["exits"]]
        self.bounds = tuple(config.get("bounds", [0.0, 0.0, 1.0, 1.0]))
        self.start_clear_px = float(config.get("start_clear_px", 18))
        self.exit_radius_px = float(config.get("exit_radius_px", 80))
        self.collision_radius = float(config.get("collision_radius_px", 5))
        self.dark_threshold = int(config.get("dark_threshold", 75))

        mask_name = config.get("walkable_mask")
        self.walkable_mask = None
        if mask_name:
            mask_path = ROOT / mask_name
            if not mask_path.is_file():
                raise FileNotFoundError(f"Не найдена маска проходимости: {mask_path}")
            mask = pg.image.load(str(mask_path)).convert()
            if mask.get_size() != self.source.get_size():
                mask = pg.transform.smoothscale(mask, self.source.get_size())
            self.walkable_mask = mask

    def source_to_screen(self, point):
        u, v = point
        px = self.rect.left + u * max(1, self.rect.width - 1)
        py = self.rect.top + v * max(1, self.rect.height - 1)
        return float(px), float(py)

    def screen_to_source(self, pos):
        sx = (pos[0] - self.rect.left) / max(1, self.rect.width - 1)
        sy = (pos[1] - self.rect.top) / max(1, self.rect.height - 1)
        ix = min(self.source_w - 1, max(0, int(sx * (self.source_w - 1))))
        iy = min(self.source_h - 1, max(0, int(sy * (self.source_h - 1))))
        return sx, sy, ix, iy

    def is_walkable(self, pos):
        # Keep the avatar inside the configured floor-plan rectangle, and test
        # the centre plus several points around its small collision radius.
        r = self.collision_radius
        offsets = [(0, 0), (r, 0), (-r, 0), (0, r), (0, -r),
                   (r * .7, r * .7), (r * .7, -r * .7),
                   (-r * .7, r * .7), (-r * .7, -r * .7)]
        start_x = self.start[0] * (self.source_w - 1)
        start_y = self.start[1] * (self.source_h - 1)

        for ox, oy in offsets:
            px, py = pos[0] + ox, pos[1] + oy
            if not self.rect.collidepoint(int(px), int(py)):
                return False
            u, v, ix, iy = self.screen_to_source((px, py))
            left, top, right, bottom = self.bounds
            if not (left <= u <= right and top <= v <= bottom):
                return False

            # The start marker is printed as a black dot on the map. Treat a
            # small area around it as floor so it does not trap the avatar.
            if math.hypot(ix - start_x, iy - start_y) <= self.start_clear_px:
                continue

            if self.walkable_mask is not None:
                # For a walkability mask, white/light pixels are floor and
                # black/dark pixels are walls.
                color = self.walkable_mask.get_at((ix, iy))
                if (color.r + color.g + color.b) / 3 < 128:
                    return False
            else:
                # Automatic first-pass collision: dark pixels in the plan are
                # treated as walls. For precise layouts, use a custom mask.
                color = self.source.get_at((ix, iy))
                luminance = 0.2126 * color.r + 0.7152 * color.g + 0.0722 * color.b
                if luminance < self.dark_threshold:
                    return False
        return True

    def clear_of_walls(self, pos):
        # If the configured start point lands on a printed marker/line, find a
        # nearby clear pixel. The search is local and still respects bounds.
        if self.is_walkable(pos):
            return pos
        for radius in range(2, 42, 2):
            for dx, dy in ((radius, 0), (-radius, 0), (0, radius), (0, -radius),
                           (radius, radius), (radius, -radius),
                           (-radius, radius), (-radius, -radius)):
                candidate = (pos[0] + dx, pos[1] + dy)
                if self.is_walkable(candidate):
                    return candidate
        raise ValueError(f"Стартовая точка на {self.path.name} оказалась в стене. Проверьте start/bounds.")


def check(code):
    if code not in (0, None):
        raise RuntimeError(f"Ошибка EyeLink, код {code}")


def handle_quit_events(events):
    for event in events:
        if event.type == pg.QUIT:
            raise SystemExit
        if event.type == pg.KEYDOWN and event.key == pg.K_ESCAPE:
            raise SystemExit


def wait_for_space(title, subtitle="Нажмите пробел, чтобы продолжить"):
    screen.fill("#10151d")
    lines = title.split("\n")
    for i, line in enumerate(lines):
        rendered = font.render(line, True, "white")
        screen.blit(rendered, rendered.get_rect(center=(screen.get_width() // 2,
                                                         screen.get_height() // 2 - 36 + i * 42)))
    hint = small_font.render(subtitle, True, "#b9c5d3")
    screen.blit(hint, hint.get_rect(center=(screen.get_width() // 2,
                                            screen.get_height() // 2 + 70)))
    pg.display.flip()
    while True:
        events = pg.event.get()
        handle_quit_events(events)
        if any(event.type == pg.KEYDOWN and event.key == pg.K_SPACE for event in events):
            return
        pg.time.wait(10)


def show_preview(plan, seconds):
    """Show the complete plan for the requested preview period."""
    start = time.perf_counter()
    clock = pg.time.Clock()
    while time.perf_counter() - start < seconds:
        handle_quit_events(pg.event.get())
        screen.fill("#111111")
        screen.blit(plan.image, plan.rect)
        pg.display.flip()
        clock.tick(60)


def draw_navigation_frame(plan, player, radius):
    screen.fill("black")
    screen.blit(plan.image, plan.rect)
    veil = pg.Surface(screen.get_size(), pg.SRCALPHA)
    veil.fill((0, 0, 0, 255))
    pg.draw.circle(veil, (0, 0, 0, 0), (round(player[0]), round(player[1])), round(radius))
    screen.blit(veil, (0, 0))
    # The moving yellow marker shows the participant's current position.
    pg.draw.circle(screen, (255, 210, 40), (round(player[0]), round(player[1])), 5)
    pg.draw.circle(screen, (255, 255, 255), (round(player[0]), round(player[1])), round(radius), 1)
    pg.display.flip()


def run_navigation(plan, radius, speed, plan_index):
    player = plan.clear_of_walls(plan.source_to_screen(plan.start))
    goal_radius = plan.exit_radius_px * plan.rect.width / plan.source_w
    clock = pg.time.Clock()
    last_message = 0.0
    start_time = time.perf_counter()

    while True:
        events = pg.event.get()
        handle_quit_events(events)
        dt = min(clock.tick(60) / 1000.0, 0.05)
        keys = pg.key.get_pressed()
        dx = float(keys[pg.K_d] or keys[pg.K_RIGHT]) - float(keys[pg.K_a] or keys[pg.K_LEFT])
        dy = float(keys[pg.K_s] or keys[pg.K_DOWN]) - float(keys[pg.K_w] or keys[pg.K_UP])
        length = math.hypot(dx, dy)
        if length:
            dx, dy = dx / length, dy / length
            # Resolve axes separately so the avatar can slide along walls.
            candidate_x = (player[0] + dx * speed * dt, player[1])
            if plan.is_walkable(candidate_x):
                player = candidate_x
            candidate_y = (player[0], player[1] + dy * speed * dt)
            if plan.is_walkable(candidate_y):
                player = candidate_y

        draw_navigation_frame(plan, player, radius)
        source_u, source_v, source_x, source_y = plan.screen_to_source(player)

        # Log position events at 10 Hz; EyeLink gaze samples are recorded
        # independently by the tracker while the participant uses WASD.
        now = time.perf_counter()
        if eye is not None and now - last_message >= 0.1:
            check(eye.sendMessage(f"NAV_POS {source_x} {source_y}"))
            last_message = now

        for index, exit_point in enumerate(plan.exits, start=1):
            target_x = exit_point[0] * (plan.source_w - 1)
            target_y = exit_point[1] * (plan.source_h - 1)
            if math.hypot(source_x - target_x, source_y - target_y) <= goal_radius:
                elapsed = time.perf_counter() - start_time
                if eye is not None:
                    check(eye.sendMessage(f"EXIT_REACHED {index}"))
                    check(eye.sendMessage(f"NAVIGATION_TIME {elapsed:.3f}"))
                return index, elapsed


def run_plan(plan, index, count, preview_seconds, radius, speed):
    label = plan.path.stem
    wait_for_space(
        f"Карта {index}/{count}: {label}\n"
        "Сначала осмотрите план целиком. После этого двигайтесь WASD.",
        "ESC — завершить эксперимент",
    )

    if eye is not None:
        check(eye.sendMessage(f"TRIALID {index}"))
        check(eye.sendMessage(f"MAP {label}"))
        check(eye.startRecording(1, 1, 1, 0))
        pg.time.wait(100)
        check(eye.isRecording())
        check(eye.sendMessage("FULL_MAP_PREVIEW_ON"))

    recording_started = eye is not None
    try:
        show_preview(plan, preview_seconds)
        if eye is not None:
            check(eye.sendMessage("NAVIGATION_ON"))
        goal_number, elapsed = run_navigation(plan, radius, speed, index)
        if eye is not None:
            check(eye.sendMessage(f"TRIAL_RESULT 0; EXIT={goal_number}"))
    finally:
        if recording_started:
            eye.stopRecording()

    wait_for_space(
        f"Выход найден! Время: {elapsed:.1f} сек.",
        "Нажмите пробел для следующей карты",
    )


def record_experiment(edf, plans, config):
    eye.setOfflineMode()
    check(eye.openDataFile(edf.name))
    try:
        coords = f"0 0 {screen.get_width() - 1} {screen.get_height() - 1}"
        check(eye.sendCommand(f"screen_pixel_coords = {coords}"))
        check(eye.sendMessage(f"DISPLAY_COORDS {coords}"))
        check(eye.sendCommand("file_sample_data = LEFT,RIGHT,GAZE,AREA,STATUS"))
        check(eye.sendCommand("file_event_filter = LEFT,RIGHT,FIXATION,SACCADE,BLINK,MESSAGE"))
        check(eye.sendCommand("calibration_type = HV9"))

        graphics = CalibrationGraphics(eye, screen)
        pylink.openGraphicsEx(graphics)
        eye.doTrackerSetup()
        result = eye.doDriftCorrect(screen.get_width() // 2, screen.get_height() // 2, 1, 1)
        if result != getattr(pylink, "ESC_KEY", 27):
            check(result)
        eye.setOfflineMode()

        preview_seconds = float(config.get("preview_seconds", 60))
        radius = float(config.get("view_radius_px", 70))
        speed = float(config.get("move_speed_px_s", 180))
        for index, plan in enumerate(plans, start=1):
            run_plan(plan, index, len(plans), preview_seconds, radius, speed)
    finally:
        eye.setOfflineMode()
        pylink.msecDelay(500)
        check(eye.closeDataFile())
        size = eye.receiveDataFile(edf.name, str(edf), 0)
        if size <= 0 or not edf.is_file() or edf.stat().st_size != size:
            raise RuntimeError(f"Проверьте {edf.name} на Host")
        print("Получен файл", edf)


def load_config():
    if not CONFIG_PATH.is_file():
        raise FileNotFoundError(f"Нет конфигурации: {CONFIG_PATH}")
    with CONFIG_PATH.open("r", encoding="utf-8") as file:
        config = json.load(file)
    if not config.get("plans"):
        raise ValueError("В experiment_config.json должен быть хотя бы один план в поле plans")
    for item in config["plans"]:
        for key in ("image", "start", "exits"):
            if key not in item:
                raise ValueError(f"В записи плана отсутствует обязательное поле {key!r}: {item}")
        if not item["exits"]:
            raise ValueError(f"Для плана {item['image']} нужно указать хотя бы один выход")
    return config


def main():
    global eye, pylink, CalibrationGraphics, screen, font, small_font

    parser = argparse.ArgumentParser(description="Эксперимент с планами эвакуации")
    parser.add_argument("--live", metavar="ID", help="записать EDF с EyeLink")
    parser.add_argument("--mock", action="store_true", help="использовать fake_pylink.py")
    args = parser.parse_args()
    name = args.live
    if args.mock and name is None:
        # Give each hardware-free run a distinct, EyeLink-safe 7-char ID.
        name = "M" + time.strftime("%H%M%S")
    if args.live is not None and not re.fullmatch(r"[A-Za-z0-9_]{1,8}", args.live):
        parser.error("ID должен содержать от 1 до 8 латинских букв, цифр или _")

    config = load_config()
    pg.init()
    try:
        if args.live is None or args.mock:
            screen = pg.display.set_mode((960, 540))
        else:
            screen = pg.display.set_mode((0, 0), pg.FULLSCREEN)
        pg.display.set_caption("Эксперимент: план эвакуации")
        pg.mouse.set_visible(False)
        font = pg.font.SysFont("arial,dejavusans,liberationsans", 28)
        small_font = pg.font.SysFont("arial,dejavusans,liberationsans", 20)

        plans = [Plan(item, screen.get_size()) for item in config["plans"]]

        if name is None:
            # Без --live/--mock — пробный запуск без EyeLink и EDF.
            for index, plan in enumerate(plans, start=1):
                run_plan(
                    plan, index, len(plans),
                    float(config.get("preview_seconds", 60)),
                    float(config.get("view_radius_px", 70)),
                    float(config.get("move_speed_px_s", 180)),
                )
        else:
            if args.mock:
                import fake_pylink as pylink_module
                from fake_pylink import CalibrationGraphics as Graphics
            else:
                import pylink as pylink_module
                from CalibrationGraphicsPygame import CalibrationGraphics as Graphics

            pylink = pylink_module
            CalibrationGraphics = Graphics
            results_dir = ROOT / "results"
            results_dir.mkdir(exist_ok=True)
            edf = results_dir / f"{name.upper()}.EDF"
            if edf.exists():
                raise SystemExit(f"{edf.name} уже существует. Используйте другой ID.")
            eye = pylink.EyeLink(HOST)
            if eye.isConnected() != 1:
                raise RuntimeError("Нет подключения к EyeLink")
            record_experiment(edf, plans, config)
    finally:
        try:
            if eye is not None:
                eye.close()
        finally:
            pg.quit()


if __name__ == "__main__":
    main()
