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
SESSION_DIR = None


class Plan:
    def __init__(self, config, screen_size):
        self.config = config
        self.path = ROOT / config["image"]
        self.navigation_path = ROOT / config.get("navigation_image", config["image"])
        for image_path in (self.path, self.navigation_path):
            if not image_path.is_file():
                raise FileNotFoundError(f"Не найдена картинка плана: {image_path}")

        self.preview_source = pg.image.load(str(self.path)).convert()
        self.source = pg.image.load(str(self.navigation_path)).convert()
        self.source_w, self.source_h = self.source.get_size()
        preview_w, preview_h = self.preview_source.get_size()
        if abs((preview_w / preview_h) - (self.source_w / self.source_h)) > 0.01:
            raise ValueError(
                f"Карта осмотра и карта навигации должны иметь одинаковые пропорции: "
                f"{self.path.name} и {self.navigation_path.name}"
            )
        sw, sh = screen_size
        scale = min(sw / self.source_w, sh / self.source_h)
        display_size = (max(1, round(self.source_w * scale)),
                        max(1, round(self.source_h * scale)))
        self.preview_image = pg.transform.smoothscale(self.preview_source, display_size)
        self.image = pg.transform.smoothscale(self.source, display_size)
        self.rect = self.image.get_rect(center=(sw // 2, sh // 2))

        self.start = tuple(config["start"])
        # Exit plaques are the actual goals. Small collision-exempt rectangles
        # model only door openings/stair drawings; they do not complete a trial.
        self.collision_exempt_zones = [tuple(zone) for zone in config.get("collision_exempt_zones", [])]
        # Explicit wall strips are absolute blockers and override all exemptions.
        self.forced_wall_zones = [tuple(zone) for zone in config.get("forced_wall_zones", [])]
        # Room/point formats are retained for older configs.
        self.exit_rooms = config.get("exit_rooms", [])
        self.exit_zones = [tuple(zone) for zone in config.get("exit_zones", [])]
        self.exits = [tuple(point) for point in config.get("exits", [])]
        self.pending_exit = None
        self.bounds = tuple(config.get("bounds", [0.0, 0.0, 1.0, 1.0]))
        self.start_clear_px = float(config.get("start_clear_px", 18))
        self.exit_radius_px = float(config.get("exit_radius_px", 80))
        self.collision_radius = float(config.get("collision_radius_px", 5))
        self.dark_threshold = int(config.get("dark_threshold", 75))
        self.red_exclusion_radius_px = int(config.get("red_exclusion_radius_px", 4))
        self._red_grid_step = 2
        self._red_exclusion = self._build_red_exclusion()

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

    def _build_red_exclusion(self):
        """Precompute red-sign areas (plus a small halo) as non-colliding.

        The map contains red emergency-symbol boxes. Dilating detected red
        pixels also exempts their dark/black icon strokes and outlines.
        """
        step = self._red_grid_step
        grid_w = (self.source_w + step - 1) // step
        grid_h = (self.source_h + step - 1) // step
        grid = [bytearray(grid_w) for _ in range(grid_h)]
        radius = max(0, math.ceil(self.red_exclusion_radius_px / step))

        for gy in range(grid_h):
            sy = min(self.source_h - 1, gy * step)
            for gx in range(grid_w):
                sx = min(self.source_w - 1, gx * step)
                color = self.source.get_at((sx, sy))
                is_red = color.r >= 100 and color.r > color.g * 1.35 and color.r > color.b * 1.35
                if not is_red:
                    continue
                y0 = max(0, gy - radius)
                y1 = min(grid_h, gy + radius + 1)
                x0 = max(0, gx - radius)
                x1 = min(grid_w, gx + radius + 1)
                fill = bytes([1]) * (x1 - x0)
                for row_index in range(y0, y1):
                    grid[row_index][x0:x1] = fill
        return grid

    def _is_red_symbol_area(self, ix, iy):
        gx = min(len(self._red_exclusion[0]) - 1, max(0, ix // self._red_grid_step))
        gy = min(len(self._red_exclusion) - 1, max(0, iy // self._red_grid_step))
        return bool(self._red_exclusion[gy][gx])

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

    @staticmethod
    def _inside_rect(u, v, rect):
        left, top, right, bottom = rect
        return left <= u <= right and top <= v <= bottom

    def update_exit_entry(self, pos):
        """Arm an exit only while passing through its configured doorway."""
        u, v, _, _ = self.screen_to_source(pos)
        for index, exit_room in enumerate(self.exit_rooms, start=1):
            if self._inside_rect(u, v, exit_room["doorway"]):
                self.pending_exit = index
                return
            if (self.pending_exit == index and
                    self._inside_rect(u, v, exit_room["room"])):
                # Keep the doorway entry armed while moving inside the room.
                return
        # If the participant backs out of the doorway/room, they must enter
        # through the doorway again rather than walking around the wall.
        self.pending_exit = None

    def exit_at(self, pos):
        """Return the exit number only after doorway entry and room entry."""
        u, v, ix, iy = self.screen_to_source(pos)
        for index, exit_room in enumerate(self.exit_rooms, start=1):
            if (self.pending_exit == index and
                    self._inside_rect(u, v, exit_room["room"]) and
                    not self._inside_rect(u, v, exit_room["doorway"])):
                return index
        # Backward-compatible formats for older configs.
        # Count contact when the player marker (5 screen px radius) touches
        # the stair/exit target, rather than requiring its centre to reach it.
        margin_u = 5 / max(1, self.rect.width - 1)
        margin_v = 5 / max(1, self.rect.height - 1)
        for index, (left, top, right, bottom) in enumerate(self.exit_zones, start=1):
            if (left - margin_u <= u <= right + margin_u and
                    top - margin_v <= v <= bottom + margin_v):
                return index
        for index, (goal_u, goal_v) in enumerate(self.exits, start=1):
            gx = goal_u * (self.source_w - 1)
            gy = goal_v * (self.source_h - 1)
            if math.hypot(ix - gx, iy - gy) <= self.exit_radius_px:
                return index
        return None

    def is_walkable(self, pos):
        # Keep the avatar inside the configured floor-plan rectangle, and test
        # the centre plus several points around its small collision radius.
        center_u, center_v, _, _ = self.screen_to_source(pos)
        left, top, right, bottom = self.bounds
        if not (left <= center_u <= right and top <= center_v <= bottom):
            return False

        # When using automatic image-threshold collisions, optional manual
        # wall/exemption zones can refine behavior. A supplied pixel mask is
        # authoritative and bypasses all such auto-mode overrides.
        if self.walkable_mask is None:
            margin_u = self.collision_radius / max(1, self.rect.width - 1)
            margin_v = self.collision_radius / max(1, self.rect.height - 1)
            for wall_left, wall_top, wall_right, wall_bottom in self.forced_wall_zones:
                expanded_wall = (wall_left - margin_u, wall_top - margin_v,
                                 wall_right + margin_u, wall_bottom + margin_v)
                if self._inside_rect(center_u, center_v, expanded_wall):
                    return False

            if any(self._inside_rect(center_u, center_v, zone)
                   for zone in self.collision_exempt_zones):
                return True

        # Being in a goal zone never makes a wall passable. The position is
        # accepted only after the normal wall checks below; run_navigation
        # then records a win if that accepted position lies inside a room.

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
            # A hand-drawn mask is authoritative: do not punch holes in it
            # for the start marker or red signage. Those automatic exceptions
            # are only for the fallback image-threshold collision mode.
            if self.walkable_mask is None:
                if math.hypot(ix - start_x, iy - start_y) <= self.start_clear_px:
                    continue
                if self._is_red_symbol_area(ix, iy):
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
    """Show the complete plan until Space is pressed or the timer expires.

    Returns (elapsed_seconds, ended_early).
    """
    start = time.perf_counter()
    clock = pg.time.Clock()
    ended_early = False
    while time.perf_counter() - start < seconds:
        events = pg.event.get()
        handle_quit_events(events)
        if any(event.type == pg.KEYDOWN and event.key == pg.K_SPACE for event in events):
            ended_early = True
            break
        screen.fill("#111111")
        screen.blit(plan.preview_image, plan.rect)
        pg.display.flip()
        clock.tick(60)
    return time.perf_counter() - start, ended_early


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
            # Substep movement so a held key cannot jump over a thin wall
            # between two frames. Keep each axis step at half a screen pixel.
            travel_x = dx * speed * dt
            travel_y = dy * speed * dt
            steps = max(1, math.ceil(max(abs(travel_x), abs(travel_y)) / 0.5))
            step_x = travel_x / steps
            step_y = travel_y / steps
            for _ in range(steps):
                candidate_x = (player[0] + step_x, player[1])
                if plan.is_walkable(candidate_x):
                    player = candidate_x
                    plan.update_exit_entry(player)
                candidate_y = (player[0], player[1] + step_y)
                if plan.is_walkable(candidate_y):
                    player = candidate_y
                    plan.update_exit_entry(player)

        draw_navigation_frame(plan, player, radius)
        source_u, source_v, source_x, source_y = plan.screen_to_source(player)

        # Log position events at 10 Hz; EyeLink gaze samples are recorded
        # independently by the tracker while the participant uses WASD.
        now = time.perf_counter()
        if eye is not None and now - last_message >= 0.1:
            check(eye.sendMessage(f"NAV_POS {source_x} {source_y}"))
            last_message = now

        goal_number = plan.exit_at(player)
        if goal_number is not None:
            elapsed = time.perf_counter() - start_time
            if eye is not None:
                check(eye.sendMessage(f"EXIT_REACHED {goal_number}"))
                check(eye.sendMessage(f"NAVIGATION_TIME {elapsed:.3f}"))
            return goal_number, elapsed


def set_host_backdrop(plan, index):
    """Send a full-screen plan image to the EyeLink Host before recording."""
    if eye is None:
        return

    # Keep the Host image at the same display size/position as the experiment.
    backdrop = pg.Surface(screen.get_size())
    backdrop.fill("white")
    backdrop.blit(plan.preview_image, plan.rect)
    backdrop_path = SESSION_DIR / f"host_map_{index}.png"
    backdrop_path.parent.mkdir(parents=True, exist_ok=True)
    pg.image.save(backdrop, str(backdrop_path))

    eye.setOfflineMode()
    check(eye.sendCommand("clear_screen 0"))
    check(eye.imageBackdrop(
        str(backdrop_path), 0, 0,
        screen.get_width(), screen.get_height(),
        0, 0, pylink.BX_AVERAGE,
    ))
    # Link the backdrop to the EDF as well, so it is available in Data Viewer.
    check(eye.sendMessage(
        f"!V IMGLOAD CENTER {backdrop_path.name} "
        f"{screen.get_width() // 2} {screen.get_height() // 2}"
    ))
    pylink.msecDelay(250)


def run_plan(plan, index, count, preview_seconds, radius, speed):
    label = plan.path.stem
    wait_for_space(
        f"Карта {index}/{count}: {label}\n"
        "Осмотрите план; пробел завершает осмотр раньше 60 секунд. Затем WASD.",
        "ESC — завершить эксперимент",
    )

    if eye is not None:
        # Configure the Host screen while offline, before this map's recording.
        set_host_backdrop(plan, index)
        check(eye.sendMessage(f"TRIALID {index}"))
        check(eye.sendMessage(f"MAP {label}"))
        check(eye.startRecording(1, 1, 1, 0))
        pg.time.wait(100)
        check(eye.isRecording())
        check(eye.sendMessage("FULL_MAP_PREVIEW_ON"))

    recording_started = eye is not None
    try:
        preview_elapsed, ended_early = show_preview(plan, preview_seconds)
        if eye is not None:
            marker = "PREVIEW_ENDED_BY_SPACE" if ended_early else "PREVIEW_TIMEOUT"
            check(eye.sendMessage(marker))
            check(eye.sendMessage(f"PREVIEW_TIME {preview_elapsed:.3f}"))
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
        for key in ("image", "start"):
            if key not in item:
                raise ValueError(f"В записи плана отсутствует обязательное поле {key!r}: {item}")
        if not item.get("exit_rooms") and not item.get("exit_zones") and not item.get("exits"):
            raise ValueError(f"Для плана {item['image']} задайте exit_rooms, exit_zones или exits")
    return config


def initial_menu():
    """Choose an experiment ID and Mock/Live mode before loading the trial."""
    global screen, font, small_font

    screen = pg.display.set_mode((960, 540))
    pg.display.set_caption("Эксперимент — настройки запуска")
    pg.mouse.set_visible(True)
    font = pg.font.SysFont("arial,dejavusans,liberationsans", 30)
    small_font = pg.font.SysFont("arial,dejavusans,liberationsans", 19)
    title_font = pg.font.SysFont("arial,dejavusans,liberationsans", 34, bold=True)

    participant_id = ""
    selected_mode = "mock"
    input_active = True
    error = ""
    input_rect = pg.Rect(170, 165, 620, 58)
    mock_rect = pg.Rect(170, 270, 295, 105)
    live_rect = pg.Rect(495, 270, 295, 105)
    start_rect = pg.Rect(330, 410, 300, 62)
    clock = pg.time.Clock()
    pg.key.start_text_input()

    def valid_id(value):
        return re.fullmatch(r"[A-Za-z0-9_]{1,8}", value) is not None

    def render_text(text, face, color, center):
        surface = face.render(text, True, color)
        screen.blit(surface, surface.get_rect(center=center))

    try:
        while True:
            for event in pg.event.get():
                if event.type == pg.QUIT:
                    raise SystemExit
                if event.type == pg.KEYDOWN:
                    if event.key == pg.K_ESCAPE:
                        raise SystemExit
                    if event.key == pg.K_BACKSPACE and input_active:
                        participant_id = participant_id[:-1]
                        error = ""
                    elif event.key in (pg.K_RETURN, pg.K_KP_ENTER):
                        if valid_id(participant_id):
                            return participant_id, selected_mode == "mock"
                        error = "Введите ID от 1 до 8 символов: буквы, цифры или _"
                elif event.type == pg.TEXTINPUT and input_active:
                    for char in event.text:
                        if char.isascii() and (char.isalnum() or char == "_") and len(participant_id) < 8:
                            participant_id += char
                    error = ""
                elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
                    if input_rect.collidepoint(event.pos):
                        input_active = True
                    elif mock_rect.collidepoint(event.pos):
                        selected_mode = "mock"
                        input_active = False
                    elif live_rect.collidepoint(event.pos):
                        selected_mode = "live"
                        input_active = False
                    elif start_rect.collidepoint(event.pos):
                        if valid_id(participant_id):
                            return participant_id, selected_mode == "mock"
                        error = "Сначала введите ID эксперимента / участника"
                    else:
                        input_active = False

            screen.fill("#0b1220")
            card = pg.Rect(64, 28, 832, 484)
            pg.draw.rect(screen, "#111c2e", card, border_radius=22)
            pg.draw.rect(screen, "#263750", card, width=1, border_radius=22)
            render_text("ЭКСПЕРИМЕНТ: ПЛАН ЭВАКУАЦИИ", title_font, "#f2f6fc", (480, 82))
            render_text("Введите номер / ID и выберите режим запуска", small_font, "#aebdd0", (480, 126))

            label = small_font.render("Номер эксперимента / ID участника", True, "#dce6f2")
            screen.blit(label, (170, 142))
            pg.draw.rect(screen, "#0b1321", input_rect, border_radius=10)
            pg.draw.rect(screen, "#43c7b7" if input_active else "#40516a", input_rect, width=2, border_radius=10)
            shown = participant_id if participant_id else "например, P001"
            shown_color = "#f4f7fb" if participant_id else "#74849a"
            value = font.render(shown, True, shown_color)
            screen.blit(value, (input_rect.x + 18, input_rect.y + 10))
            if input_active and int(time.time() * 2) % 2 == 0:
                cursor_x = input_rect.x + 18 + value.get_width() + 3
                pg.draw.line(screen, "#43c7b7", (cursor_x, input_rect.y + 12),
                             (cursor_x, input_rect.bottom - 12), 2)

            render_text("РЕЖИМ", small_font, "#dce6f2", (480, 247))
            for rect, mode, heading, description in (
                (mock_rect, "mock", "MOCK", "Без трекера · тестовая запись"),
                (live_rect, "live", "LIVE", "Подключение к EyeLink"),
            ):
                selected = selected_mode == mode
                bg = "#12342f" if selected else "#0b1321"
                border = "#43c7b7" if selected else "#40516a"
                pg.draw.rect(screen, bg, rect, border_radius=14)
                pg.draw.rect(screen, border, rect, width=2, border_radius=14)
                render_text(heading, font, "#f2f6fc" if selected else "#b9c8da",
                            (rect.centerx, rect.y + 34))
                render_text(description, small_font, "#aebdd0", (rect.centerx, rect.y + 73))

            button_color = "#1c8d7e" if valid_id(participant_id) else "#39485d"
            pg.draw.rect(screen, button_color, start_rect, border_radius=14)
            pg.draw.rect(screen, "#70e0d1" if valid_id(participant_id) else "#4e5b6e",
                         start_rect, width=1, border_radius=14)
            render_text("НАЧАТЬ ЭКСПЕРИМЕНТ", small_font, "white", start_rect.center)
            if error:
                render_text(error, small_font, "#ff9c9c", (480, 489))
            else:
                render_text("Enter — запуск · Esc — выход", small_font, "#74849a", (480, 489))

            pg.display.flip()
            clock.tick(30)
    finally:
        pg.key.stop_text_input()


def main():
    global eye, pylink, CalibrationGraphics, screen, font, small_font, SESSION_DIR

    parser = argparse.ArgumentParser(description="Эксперимент с планами эвакуации")
    parser.add_argument("--live", metavar="ID", help="записать EDF с EyeLink")
    parser.add_argument("--mock", action="store_true", help="использовать fake_pylink.py")
    args = parser.parse_args()
    use_menu = args.live is None and not args.mock
    name = args.live
    mock = args.mock
    if args.live is not None and not re.fullmatch(r"[A-Za-z0-9_]{1,8}", args.live):
        parser.error("ID должен содержать от 1 до 8 латинских букв, цифр или _")
    if mock and name is None:
        # Give CLI mock runs a distinct, EyeLink-safe 7-char ID.
        name = "M" + time.strftime("%H%M%S")

    config = load_config()
    pg.init()
    try:
        if use_menu:
            screen = pg.display.set_mode((960, 540))
            name, mock = initial_menu()

        # The menu is windowed. Switch to fullscreen only after Live is chosen.
        if mock:
            screen = pg.display.set_mode((960, 540))
        else:
            screen = pg.display.set_mode((0, 0), pg.FULLSCREEN)
        pg.display.set_caption("Эксперимент: план эвакуации")
        pg.mouse.set_visible(False)
        font = pg.font.SysFont("arial,dejavusans,liberationsans", 28)
        small_font = pg.font.SysFont("arial,dejavusans,liberationsans", 20)

        plans = [Plan(item, screen.get_size()) for item in config["plans"]]

        if mock:
            import fake_pylink as pylink_module
            from fake_pylink import CalibrationGraphics as Graphics
        else:
            import pylink as pylink_module
            from CalibrationGraphicsPygame import CalibrationGraphics as Graphics

        pylink = pylink_module
        CalibrationGraphics = Graphics
        SESSION_DIR = ROOT / "results" / name
        SESSION_DIR.mkdir(parents=True, exist_ok=True)
        edf = SESSION_DIR / f"{name.upper()}.EDF"
        if edf.exists():
            raise SystemExit(f"{edf.name} уже существует в {SESSION_DIR}. Используйте другой ID.")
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
