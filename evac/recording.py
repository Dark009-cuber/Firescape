import threading

import pygame as pg

from evac.config import check


def set_host_backdrop(session, plan, index, phase):
    """Send a full-screen plan image to the EyeLink Host before recording."""
    if session.eye is None:
        return

    screen = session.screen
    backdrop = pg.Surface(screen.get_size())
    backdrop.fill("white")
    if phase == "preview":
        backdrop.blit(plan.preview_image, plan.preview_rect)
        backdrop_path = session.session_dir / f"host_map_{index}_preview.png"
    else:
        backdrop.blit(plan.image, plan.rect)
        backdrop_path = session.session_dir / f"host_map_{index}_navigation.png"
    backdrop_path.parent.mkdir(parents=True, exist_ok=True)
    pg.image.save(backdrop, str(backdrop_path))

    session.eye.setOfflineMode()
    check(session.eye.sendCommand("clear_screen 0"))
    check(session.eye.imageBackdrop(
        str(backdrop_path), 0, 0,
        screen.get_width(), screen.get_height(),
        0, 0, session.pylink.BX_AVERAGE,
    ))
    session.pylink.msecDelay(250)
    return backdrop_path.name


def _send_space_after_delay(session, done, delay=2.0):
    """Finish штатный doDriftCorrect by sending Space to the tracker."""
    if done.wait(delay):
        return
    key_press = getattr(session.pylink, "KB_PRESS", 10)
    session.eye.sendKeybutton(32, 0, key_press)


def drift_correct(session):
    """EyeLink draws the standard target. In LIVE, Space is sent after 2 seconds."""
    if session.eye is None:
        return
    screen = session.screen
    while True:
        done = threading.Event()
        if not session.mock:
            threading.Thread(
                target=_send_space_after_delay,
                args=(session, done),
                daemon=True,
            ).start()
        result = session.eye.doDriftCorrect(
            screen.get_width() // 2, screen.get_height() // 2, 1, 1
        )
        done.set()
        if result != getattr(session.pylink, "ESC_KEY", 27):
            break
    session.eye.setOfflineMode()


def show_drift_target(session):
    """Redraw the EyeLink bull's-eye after drift correction clears the display."""
    screen = session.screen
    x = screen.get_width() // 2
    y = screen.get_height() // 2
    screen.fill((128, 128, 128))
    pg.draw.circle(screen, (0, 0, 0), (x, y), 16)
    pg.draw.circle(screen, (128, 128, 128), (x, y), 8)
    pg.display.flip()


def start_trial_recording(session, plan, index, marker, phase, image_name=None):
    if session.eye is None:
        return
    if image_name is None:
        image_name = set_host_backdrop(session, plan, index, phase)
    suffix = "PREVIEW" if phase == "preview" else "NAVIGATION"
    screen = session.screen
    check(session.eye.sendMessage(f"TRIALID {index}_{suffix}"))
    check(session.eye.sendMessage(f"MAP {plan.path.stem}"))
    check(session.eye.sendMessage(
        f"!V IMGLOAD CENTER {image_name} "
        f"{screen.get_width() // 2} {screen.get_height() // 2}"
    ))
    check(session.eye.startRecording(1, 1, 1, 0))
    pg.time.wait(100)
    check(session.eye.isRecording())
    check(session.eye.sendMessage(marker))


def stop_trial_recording(session):
    if session.eye is not None:
        session.eye.stopRecording()


def save_edf(session, edf):
    """Close and download the EDF. Errors go to the console; the file is still retrieved."""
    eye = session.eye
    if eye is None:
        return False
    try:
        eye.setOfflineMode()
    except Exception as exc:
        print(f"Не удалось перевести EyeLink в offline: {exc}")
    try:
        session.pylink.msecDelay(500)
    except Exception as exc:
        print(f"Не удалось выдержать паузу перед сохранением EDF: {exc}")
    try:
        code = eye.closeDataFile()
        if code not in (0, None):
            print(f"Ошибка EyeLink при закрытии EDF, код {code}")
    except Exception as exc:
        print(f"Не удалось закрыть EDF: {exc}")
    try:
        size = eye.receiveDataFile(edf.name, str(edf), 0)
    except Exception as exc:
        print(f"Не удалось получить {edf.name} с Host: {exc}")
        return False
    if size <= 0 or not edf.is_file() or edf.stat().st_size != size:
        print(f"Проверьте {edf.name} на Host")
        return False
    print("Получен файл", edf)
    return True


def record_experiment(session, edf, plans, config):
    eye = session.eye
    screen = session.screen
    eye.setOfflineMode()
    check(eye.openDataFile(edf.name))
    saved = False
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

        from evac.screens import run_plan, show_saving, show_thanks, wait_for_space

        preview_seconds = float(config.get("preview_seconds", 60))
        preview_min_seconds = float(config.get("preview_min_seconds", 3))
        radius = float(config.get("view_radius_px", 70))
        speed = float(config.get("move_speed_px_s", 100))
        wait_for_space(session, "Тренировка. Эта попытка не пойдёт в зачёт")
        run_plan(
            session, plans[0], 1, len(plans),
            preview_seconds, preview_min_seconds, radius, speed, training=True,
        )
        wait_for_space(session, "Конец тренировки. Начало основной фазы эксперимента")
        for index, plan in enumerate(plans[1:], start=2):
            run_plan(
                session, plan, index, len(plans),
                preview_seconds, preview_min_seconds, radius, speed,
            )
        show_saving(session)
        save_edf(session, edf)
        saved = True
        show_thanks(session)
        from evac.replay import run_replay
        run_replay(participant_id=session.session_dir.name)
    finally:
        if not saved:
            save_edf(session, edf)
