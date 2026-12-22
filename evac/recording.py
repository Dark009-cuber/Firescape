import pygame as pg

from evac.config import check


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


def drift_correct(session):
    """Standard EyeLink drift check at screen center. Esc returns to Setup, then retry."""
    if session.eye is None:
        return
    screen = session.screen
    while True:
        result = session.eye.doDriftCorrect(
            screen.get_width() // 2, screen.get_height() // 2, 1, 1
        )
        if result != getattr(session.pylink, "ESC_KEY", 27):
            check(result)
            break
    session.eye.setOfflineMode()


def start_trial_recording(session, plan, index, marker):
    if session.eye is None:
        return
    set_host_backdrop(session, plan, index)
    check(session.eye.sendMessage(f"TRIALID {index}"))
    check(session.eye.sendMessage(f"MAP {plan.path.stem}"))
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
