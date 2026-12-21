"""Демо: uv run simple.py
EyeLink: uv run --extra eyelink simple.py --live YP001
"""
import argparse
from pathlib import Path
import re
import pygame as pg

HOST = "100.1.1.1"
ROOT = Path(__file__).resolve().parent


def check(code):
    if code not in (0, None):
        raise RuntimeError(f"Ошибка EyeLink, код {code}")


def show(stimulus, ms=None, marker=None):
    """Показываем кадр, ставим метку и ждём пробел или конец таймера."""
    screen.fill("white")
    if stimulus is not None:
        screen.blit(stimulus, stimulus.get_rect(center=(x, y)))
    pg.display.flip()
    start = pg.time.get_ticks()
    if eye is not None and marker:
        check(eye.sendMessage(marker))
    while ms is None or pg.time.get_ticks() - start < ms:
        event = pg.event.wait(10)
        if event.type == pg.QUIT:
            raise SystemExit
        if event.type == pg.KEYDOWN:
            if event.key == pg.K_ESCAPE:
                raise SystemExit
            if ms is None and event.key == pg.K_SPACE:
                return


def trial():
    # 1. Инструкция до пробела.
    pg.event.clear(pg.KEYDOWN)
    show(instruction)

    if eye is not None:
        check(eye.sendMessage("TRIALID 1"))
        check(eye.startRecording(1, 1, 0, 0))  # Сэмплы и события в EDF.

    try:
        if eye is not None:
            pg.time.wait(100)
            check(eye.isRecording())

        show(cross, 1000, "FIXATION_ON")  # 2. Крест.
        show(picture, 3000, "SYNCTIME")   # 3. Картина.
        show(None, 0, "blank_screen")     # 4. Белый экран.

        if eye is not None:
            pg.time.wait(100)
            check(eye.isRecording())
    finally:
        if eye is not None:
            eye.stopRecording()


def record_trial(edf):
    eye.setOfflineMode()
    check(eye.openDataFile(edf.name))
    try:
        # Задаём координаты экрана и данные, которые нужны в EDF.
        coords = f"0 0 {w - 1} {h - 1}"
        check(eye.sendCommand(f"screen_pixel_coords = {coords}"))
        check(eye.sendMessage(f"DISPLAY_COORDS {coords}"))
        check(eye.sendCommand("file_sample_data = LEFT,RIGHT,GAZE,AREA,STATUS"))
        check(eye.sendCommand("file_event_filter = LEFT,RIGHT,FIXATION,SACCADE,BLINK,MESSAGE"))

        # Калибровка и проверка дрейфа перед инструкцией.
        check(eye.sendCommand("calibration_type = HV9"))
        graphics = CalibrationGraphics(eye, screen)
        pylink.openGraphicsEx(graphics)
        eye.doTrackerSetup()
        check(eye.doDriftCorrect(x, y, 1, 0))
        eye.setOfflineMode()

        trial()
        check(eye.sendMessage("TRIAL_RESULT 0"))
    finally:
        # При выходе по Esc тоже забираем доступную часть записи.
        eye.setOfflineMode()
        pylink.msecDelay(500)
        check(eye.closeDataFile())
        size = eye.receiveDataFile(edf.name, str(edf), 0)
        if size <= 0 or not edf.is_file() or edf.stat().st_size != size:
            raise RuntimeError(f"Проверьте {edf.name} на Host")
        print("Получен файл", edf)


# Запуск. Без --live показываем ту же пробу без подключения.
parser = argparse.ArgumentParser(description="Одна картина, одна проба")
parser.add_argument("--live", metavar="ID", help="записать EDF с EyeLink")
name = parser.parse_args().live
if name is not None and not re.fullmatch("[A-Za-z0-9_]{1,8}", name):
    parser.error("ID должен содержать от 1 до 8 латинских букв, цифр или _")

eye = None
pg.init()
try:
    if name is None:
        screen = pg.display.set_mode((960, 540))
    else:
        screen = pg.display.set_mode((0, 0), pg.FULLSCREEN)
    pg.mouse.set_visible(False)
    w, h = screen.get_size()
    x, y = w // 2, h // 2
    font = pg.font.SysFont("arial,dejavusans,liberationsans", 28)
    text = "Рассмотрите картину. Для начала нажмите пробел."
    instruction = font.render(text, True, "black")
    cross = pg.Surface((29, 29))
    cross.fill("white")
    pg.draw.line(cross, "black", (0, 14), (28, 14), 3)
    pg.draw.line(cross, "black", (14, 0), (14, 28), 3)
    image = pg.image.load(ROOT / "assets" / "repin.png")
    size = image.get_rect().fit(screen.get_rect()).size if name else (512, 493)
    picture = pg.transform.smoothscale(image, size)

    if name is None:
        trial()
    else:
        import pylink
        from CalibrationGraphicsPygame import CalibrationGraphics

        edf = ROOT / "results" / f"{name.upper()}.EDF"
        edf.parent.mkdir(exist_ok=True)
        if edf.exists():
            raise SystemExit("Этот EDF уже есть. Выберите новый ID.")
        eye = pylink.EyeLink(HOST)
        if eye.isConnected() != 1:
            raise RuntimeError("Нет подключения к EyeLink")
        record_trial(edf)
finally:
    try:
        if eye is not None:
            eye.close()
    finally:
        pg.quit()
