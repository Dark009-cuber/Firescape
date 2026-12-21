import argparse
from pathlib import Path
import re
import pygame as pg

HOST = "100.1.1.1"
ROOT = Path(__file__).resolve().parent
mode = 2
r = 50
def check(code):
    if code not in (0, None):
        raise RuntimeError(f"Ошибка EyeLink, код {code}")


def get_gaze():
    sample = eye.getNewestSample()
    if sample is None:
        return None
    eyes = [sample.getLeftEye(), sample.getRightEye()]
    for pupil in eyes:
        if pupil is not None and pupil.getPupilSize() > 0:
            x, y = pupil.getGaze()
            if (0 <= x < w) and (0 <= y < h):
                return int(x), int(y)
    return None

def draw_picture(mask):
    global mode
    pos = get_gaze()
    if pos is None:
        return None

    # screen.fill("white")
    # screen.blit(picture, picture.get_rect(center=(x, y)))
    screen.blit(background, (0, 0))
    if mode == 1:
        mask.fill("black")
        pg.draw.circle(mask, (0, 0, 0, 0), pos, r)
        screen.blit(mask, (0, 0))
    elif mode == 2:
        mask.fill((0, 0, 0, 0))
        pg.draw.circle(mask, "black", pos, r)
        screen.blit(mask, (0, 0))
        pg.draw.circle(mask, (0, 0, 0, 0), pos, r)




def show(stimulus, ms=None, marker=None):
    global mode
    global r
    """Показываем кадр, ставим метку и ждём пробел или конец таймера."""
    screen.fill("white")
    hole = None
    if stimulus is not None and eye is not None and stimulus == picture:
        hole = pg.surface.Surface(screen.get_size(), pg.SRCALPHA)
        draw_picture(hole)

    elif stimulus is not None:
        screen.blit(stimulus, stimulus.get_rect(center=(x, y)))
    pg.display.flip()
    start = pg.time.get_ticks()
    if eye is not None and marker:
        check(eye.sendMessage(marker))
        if stimulus is picture:
            check(eye.sendMessage(f"!V IMGLOAD CENTER {overlay.name} {x} {y}"))
    while ms is None or pg.time.get_ticks() - start < ms:
        event = pg.event.wait(10)
        if event.type == pg.QUIT:
            raise SystemExit
        if event.type == pg.KEYDOWN:
            if event.key == pg.K_ESCAPE:
                raise SystemExit
            if ms is None and event.key == pg.K_SPACE:
                return
            if (event.key == pg.K_1):
                mode = 1
            if (event.key == pg.K_2):
                mode = 2
            if (event.key == pg.K_3):
                mode = 0
            if (event.key == pg.K_RIGHT):
                r += 2
            if (event.key == pg.K_LEFT):
                r -= 2
        if hole is not None:
            draw_picture(hole)
            pg.display.flip()

def trial():
    # 1. Инструкция до пробела.
    pg.event.clear(pg.KEYDOWN)
    show(instruction)

    if eye is not None:
        # Стандартная мишень EyeLink. После выхода в Setup повторяем проверку.
        while True:
            result = eye.doDriftCorrect(x, y, 1, 1)
            if result != pylink.ESC_KEY:
                check(result)
                break
        eye.setOfflineMode()

        # Передаём фон на Host PC после коррекции, до начала записи.
        check(eye.sendCommand("clear_screen 0"))
        check(eye.imageBackdrop(str(overlay), 0, 0, w, h, 0, 0, pylink.BX_AVERAGE))

        check(eye.sendMessage("TRIALID 1"))
        check(eye.startRecording(1, 1, 1, 0))  # Сэмплы и события в EDF.

    try:
        if eye is not None:
            pg.time.wait(100)
            check(eye.isRecording())

        # show(cross, 1000, "FIXATION_ON")  # 2. Крест.
        show(picture, 60000, "SYNCTIME")   # 3. Картина.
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
        # check(eye.doDriftCorrect(x, y, 1, 0))
        # eye.setOfflineMode()
        #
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


# Аргументы запуска.
parser = argparse.ArgumentParser(description="Одна картина, одна проба")
parser.add_argument("--live", metavar="ID", help="записать EDF с EyeLink")
parser.add_argument(
    "--mock",
    action="store_true",
    help="использовать fake_pylink.py вместо настоящего EyeLink",
)
args = parser.parse_args()
name = args.live
mock = args.mock

if mock and name is None:
    name = "test"
elif name is not None and not re.fullmatch(r"[A-Za-z0-9_]{1,8}", name):
    parser.error("ID должен содержать от 1 до 8 латинских букв, цифр или _")

# Эти значения используются функциями trial(), show() и record_trial().
eye = None
pylink = None
CalibrationGraphics = None

pg.init()
try:
    # Без EyeLink и в mock-режиме открываем обычное окно.
    if name is None or mock:
        screen = pg.display.set_mode((960, 540))
    else:
        screen = pg.display.set_mode((0, 0), pg.FULLSCREEN)
    pg.mouse.set_visible(False)

    w, h = screen.get_size()
    x, y = w // 2, h // 2
    font = pg.font.SysFont("arial,dejavusans,liberationsans", 28)
    text = "Рассмотрите картину. Для начала нажмите пробел."
    instruction = font.render(text, True, "black")
    # cross = pg.Surface((29, 29))
    # cross.fill("white")
    # pg.draw.line(cross, "black", (0, 14), (28, 14), 3)
    # pg.draw.line(cross, "black", (14, 0), (14, 28), 3)
    #
    image = pg.image.load(str(ROOT / "assets" / "repin.png"))
    size = image.get_rect().fit(screen.get_rect()).size if name else (512, 493)
    picture = pg.transform.smoothscale(image, size)
    # Data Viewer использует тот же фон, что и эксперимент, до наложения маски.
    background = pg.Surface((w, h))
    background.fill("white")
    background.blit(picture, picture.get_rect(center=(x, y)))

    if name is None:
        # Обычный режим: показать пробу без подключения к EyeLink.
        trial()
    else:
        # В mock-режиме fake_pylink.py должен лежать рядом с simple.py.
        # В реальном режиме используются настоящая библиотека и калибровка.
        if mock:
            import fake_pylink as pylink
            from fake_pylink import CalibrationGraphics
        else:
            import pylink
            from CalibrationGraphicsPygame import CalibrationGraphics

        edf = ROOT / "results" / f"{name.upper()}.EDF"
        edf.parent.mkdir(exist_ok=True)
        if edf.exists():
            if mock:
                edf.unlink()
            else:
                raise SystemExit("Этот EDF уже есть. Выберите новый ID.")

        overlay = edf.with_suffix(".png")
        pg.image.save(background, str(overlay))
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
