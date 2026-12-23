"""Evacuation-map experiment: full preview, then arrow-key navigation with a
circular field of view. EyeLink records gaze in MOCK and LIVE modes.

Run from this folder, e.g.:
    python experiment.py
    python experiment.py --mock
    python experiment.py --live P001
"""
import argparse
import re
import shutil
import time

import pygame as pg

from evac.config import CONFIG_PATH, HOST, ROOT, Session, load_config
from evac.menu import initial_menu
from evac.plan import Plan
from evac.recording import record_experiment


def main():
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
        name = "M" + time.strftime("%H%M%S")

    config = load_config()
    session = Session()
    pg.init()
    try:
        if use_menu:
            name, mock = initial_menu(session)

        if mock:
            session.screen = pg.display.set_mode((960, 540))
        else:
            session.screen = pg.display.set_mode((0, 0), pg.FULLSCREEN)
        pg.display.set_caption("Эксперимент: план эвакуации")
        pg.mouse.set_visible(False)
        session.font = pg.font.SysFont("arial", 30)
        session.small_font = pg.font.SysFont("arial", 22)

        plans = [Plan(item, session.screen.get_size()) for item in config["plans"]]

        if mock:
            import fake_pylink as pylink_module
            from fake_pylink import CalibrationGraphics as Graphics
        else:
            import pylink as pylink_module
            from CalibrationGraphicsPygame import CalibrationGraphics as Graphics

        session.pylink = pylink_module
        session.CalibrationGraphics = Graphics
        session.mock = mock
        session.session_dir = ROOT / "results" / name
        session.session_dir.mkdir(parents=True, exist_ok=True)
        edf = session.session_dir / f"{name.upper()}.EDF"
        if edf.exists():
            raise SystemExit(f"{edf.name} уже существует в {session.session_dir}. Используйте другой ID.")
        shutil.copy2(CONFIG_PATH, session.session_dir / "experiment_config.json")
        session.eye = session.pylink.EyeLink(HOST)
        if session.eye.isConnected() != 1:
            raise RuntimeError("Нет подключения к EyeLink")
        record_experiment(session, edf, plans, config)
    finally:
        try:
            if session.eye is not None:
                session.eye.close()
        finally:
            pg.quit()


if __name__ == "__main__":
    main()
