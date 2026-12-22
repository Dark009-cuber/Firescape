import math
import re
import time

import pygame as pg

from evac.config import check

DRIFT_MIN_SECONDS = 2.0
DRIFT_STABLE_SECONDS = 0.3
DRIFT_STABLE_PX = 30.0
DRIFT_TIMEOUT_SECONDS = 10.0
DRIFT_MAX_ERROR_DEG = 2.0
_OFFSET_DEG = re.compile(r"OFFSET\s+([0-9]+(?:\.[0-9]+)?)\s*deg", re.IGNORECASE)
_DRIFT_DEG = re.compile(r"drift_correction:\s+([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)


def set_host_backdrop(session, plan, index):
    """Send a full-screen plan image to the EyeLink Host before recording."""
    if session.eye is None:
        return

    screen = session.screen
    backdrop = pg.Surface(screen.get_size())
    backdrop.fill("white")
    backdrop.blit(plan.preview_image, plan.preview_rect)
    backdrop_path = session.session_dir / f"host_map_{index}.png"
    backdrop_path.parent.mkdir(parents=True, exist_ok=True)
    pg.image.save(backdrop, str(backdrop_path))

    session.eye.setOfflineMode()
    check(session.eye.sendCommand("clear_screen 0"))
    check(session.eye.imageBackdrop(
        str(backdrop_path), 0, 0,
        screen.get_width(), screen.get_height(),
        0, 0, session.pylink.BX_AVERAGE,
    ))
    check(session.eye.sendMessage(
        f"!V IMGLOAD CENTER {backdrop_path.name} "
        f"{screen.get_width() // 2} {screen.get_height() // 2}"
    ))
    session.pylink.msecDelay(250)


def gaze_is_stable(samples, now, hold_seconds=DRIFT_STABLE_SECONDS, max_shift_px=DRIFT_STABLE_PX):
    """True if gaze samples in the last hold window stay within max_shift_px."""
    if not samples or now - samples[0][0] < hold_seconds:
        return False
    window = [(stamp, x, y) for stamp, x, y in samples if now - stamp <= hold_seconds]
    if len(window) < 2:
        return False
    origin_x, origin_y = window[0][1], window[0][2]
    return all(math.hypot(x - origin_x, y - origin_y) <= max_shift_px for _, x, y in window)


def parse_drift_error_deg(message):
    """Read the largest drift error in degrees from an EyeLink calibration message."""
    if not message:
        return None
    values = [float(value) for value in _OFFSET_DEG.findall(message)]
    values.extend(float(value) for value in _DRIFT_DEG.findall(message))
    if not values:
        return None
    return max(values)


def _draw_plus(session):
    screen = session.screen
    cx, cy = screen.get_width() // 2, screen.get_height() // 2
    screen.fill("black")
    pg.draw.line(screen, "white", (cx - 18, cy), (cx + 18, cy), 3)
    pg.draw.line(screen, "white", (cx, cy - 18), (cx, cy + 18), 3)
    pg.display.flip()
    return cx, cy


def _poll_plus_events():
    quit_requested = False
    escape = False
    space = False
    for event in pg.event.get():
        if event.type == pg.QUIT:
            quit_requested = True
        elif event.type == pg.KEYDOWN and event.key == pg.K_ESCAPE:
            escape = True
        elif event.type == pg.KEYDOWN and event.key == pg.K_SPACE:
            space = True
    if quit_requested:
        raise SystemExit
    return escape, space


def _show_plus_for(session, seconds):
    start = time.perf_counter()
    while time.perf_counter() - start < seconds:
        escape, _ = _poll_plus_events()
        if escape:
            return "escape"
        _draw_plus(session)
        pg.time.wait(10)
    return "done"


def _wait_for_operator(session):
    screen = session.screen
    screen.fill("black")
    lines = [
        "Нужна калибровка.",
        "Оператор: сообщите участнику о калибровке, затем о валидации.",
        "Нажмите пробел, чтобы открыть калибровку EyeLink.",
    ]
    top = screen.get_height() // 2 - 50
    for i, line in enumerate(lines):
        rendered = session.font.render(line, True, "white")
        screen.blit(rendered, rendered.get_rect(center=(screen.get_width() // 2, top + i * 42)))
    pg.display.flip()
    while True:
        escape, space = _poll_plus_events()
        if escape:
            raise SystemExit
        if space:
            return
        pg.time.wait(10)


def _run_setup(session):
    session.eye.doTrackerSetup()
    session.eye.setOfflineMode()


def _sample_gaze(session):
    sample = session.eye.getNewestSample()
    if sample is None:
        return None
    available = session.eye.eyeAvailable() if hasattr(session.eye, "eyeAvailable") else -1
    eye_data = None
    if available != 0:
        eye_data = sample.getRightEye()
    if eye_data is None and available != 1:
        eye_data = sample.getLeftEye()
    if eye_data is None:
        eye_data = sample.getRightEye() or sample.getLeftEye()
    if eye_data is None:
        return None
    gaze = eye_data.getGaze()
    if gaze is None:
        return None
    x, y = gaze
    if x == -32768 or y == -32768 or x < 0 or y < 0:
        return None
    return float(x), float(y)


def _start_drift_mode(session, x, y):
    eye = session.eye
    check(eye.sendCommand("heuristic_filter = ON"))
    started = False
    for name in ("driftCorrectionStart", "driftcorrStart", "startDriftCorrect"):
        method = getattr(eye, name, None)
        if callable(method):
            check(method(int(x), int(y)))
            started = True
            break
    if not started:
        check(eye.sendCommand(f"drift_correction_targets = {int(x)} {int(y)}"))
        check(eye.sendCommand("start_drift_correction data = 0 0 1 0"))
    if hasattr(eye, "waitForModeReady"):
        eye.waitForModeReady(500)
    if hasattr(eye, "dataSwitch"):
        eye.dataSwitch(getattr(session.pylink, "RECORD_LINK_SAMPLES", 4))
    if hasattr(eye, "waitForBlockStart"):
        eye.waitForBlockStart(100, 1, 0)


def _leave_tracker_mode(session):
    """Return the tracker to idle and wait until the mode switch finishes."""
    eye = session.eye
    eye.setOfflineMode()
    if hasattr(eye, "waitForModeReady"):
        eye.waitForModeReady(500)
    if session.pylink is not None and hasattr(session.pylink, "msecDelay"):
        session.pylink.msecDelay(50)
    else:
        pg.time.wait(50)


def _apply_drift_correct(session):
    check(session.eye.applyDriftCorrect())


def _accept_fixation(session):
    eye = session.eye
    if hasattr(eye, "acceptTrigger"):
        eye.acceptTrigger()
    else:
        check(eye.sendCommand("accept_target_fixation"))

    no_reply = getattr(session.pylink, "NO_REPLY", 1000)
    deadline = time.perf_counter() + 2.0
    result = no_reply
    while time.perf_counter() < deadline:
        if hasattr(eye, "getCalibrationResult"):
            result = eye.getCalibrationResult()
            if result != no_reply:
                break
        pg.time.wait(10)
    message = ""
    if hasattr(eye, "getCalibrationMessage"):
        message = eye.getCalibrationMessage() or ""
    return result, message


def _live_plus_check(session):
    """Show the plus, wait for stable gaze, then read EyeLink drift error.

    Returns ("ok", error), ("retry", error), ("timeout", None) or ("escape", None).
    """
    x, y = _draw_plus(session)
    _start_drift_mode(session, x, y)
    samples = []
    start = time.perf_counter()
    while True:
        escape, _ = _poll_plus_events()
        if escape:
            _leave_tracker_mode(session)
            return "escape", None
        _draw_plus(session)
        now = time.perf_counter()
        gaze = _sample_gaze(session)
        if gaze is None:
            samples = []
        else:
            samples.append((now, gaze[0], gaze[1]))
            samples = [item for item in samples if now - item[0] <= 1.0]
        elapsed = now - start
        if elapsed >= DRIFT_TIMEOUT_SECONDS:
            _leave_tracker_mode(session)
            return "timeout", None
        if elapsed >= DRIFT_MIN_SECONDS and gaze_is_stable(samples, now):
            result, message = _accept_fixation(session)
            if result == getattr(session.pylink, "ESC_KEY", 27):
                _leave_tracker_mode(session)
                return "escape", None
            error = parse_drift_error_deg(message)
            success = (
                error <= DRIFT_MAX_ERROR_DEG if error is not None else result == 0
            )
            if success:
                _apply_drift_correct(session)
            _leave_tracker_mode(session)
            if success:
                return "ok", error
            return "retry", error
        pg.time.wait(10)


def drift_correct(session):
    """Show a plus, accept stable gaze, and let EyeLink judge drift error."""
    if session.eye is None:
        return
    if session.mock:
        while True:
            outcome = _show_plus_for(session, DRIFT_MIN_SECONDS)
            if outcome != "escape":
                return
            _run_setup(session)

    large_error_seen = False
    while True:
        outcome, error = _live_plus_check(session)
        if outcome == "ok":
            return
        if outcome == "escape":
            _run_setup(session)
            large_error_seen = False
            continue
        if outcome == "timeout" or large_error_seen:
            _wait_for_operator(session)
            _run_setup(session)
            large_error_seen = False
            continue
        large_error_seen = True
        if error is not None:
            print(f"Ошибка дрейфа {error:.2f}°, повтор проверки")


def start_trial_recording(session, plan, index, marker):
    if session.eye is None:
        return
    set_host_backdrop(session, plan, index)
    check(session.eye.sendMessage(f"TRIALID {index}"))
    check(session.eye.sendMessage(f"MAP {plan.path.stem}"))
    _leave_tracker_mode(session)
    check(session.eye.startRecording(1, 1, 1, 0))
    pg.time.wait(100)
    check(session.eye.isRecording())
    check(session.eye.sendMessage(marker))


def stop_trial_recording(session):
    if session.eye is not None:
        session.eye.stopRecording()


def record_experiment(session, edf, plans, config):
    eye = session.eye
    screen = session.screen
    eye.setOfflineMode()
    check(eye.openDataFile(edf.name))
    try:
        coords = f"0 0 {screen.get_width() - 1} {screen.get_height() - 1}"
        check(eye.sendCommand(f"screen_pixel_coords = {coords}"))
        check(eye.sendMessage(f"DISPLAY_COORDS {coords}"))
        check(eye.sendCommand("file_sample_data = LEFT,RIGHT,GAZE,AREA,STATUS"))
        check(eye.sendCommand("file_event_filter = LEFT,RIGHT,FIXATION,SACCADE,BLINK,MESSAGE"))
        check(eye.sendCommand("calibration_type = HV9"))

        graphics = session.CalibrationGraphics(eye, screen)
        session.pylink.openGraphicsEx(graphics)
        eye.doTrackerSetup()
        eye.setOfflineMode()

        from evac.screens import run_plan, show_thanks

        preview_seconds = float(config.get("preview_seconds", 60))
        radius = float(config.get("view_radius_px", 70))
        speed = float(config.get("move_speed_px_s", 100))
        for index, plan in enumerate(plans, start=1):
            run_plan(session, plan, index, len(plans), preview_seconds, radius, speed)
        show_thanks(session)
    finally:
        eye.setOfflineMode()
        session.pylink.msecDelay(500)
        check(eye.closeDataFile())
        size = eye.receiveDataFile(edf.name, str(edf), 0)
        if size <= 0 or not edf.is_file() or edf.stat().st_size != size:
            raise RuntimeError(f"Проверьте {edf.name} на Host")
        print("Получен файл", edf)
