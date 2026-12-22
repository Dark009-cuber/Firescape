"""Replay a participant trajectory on the navigation map.

Run from this folder, e.g.:
    python replay.py
    python replay.py P001
"""
import argparse
import re

import pygame as pg

from evac.replay import run_replay


def main():
    parser = argparse.ArgumentParser(description="Просмотр траектории прохождения")
    parser.add_argument("participant_id", nargs="?", help="ID участника из results/")
    args = parser.parse_args()
    if args.participant_id is not None and not re.fullmatch(r"[A-Za-z0-9_]{1,8}", args.participant_id):
        parser.error("ID должен содержать от 1 до 8 латинских букв, цифр или _")

    pg.init()
    try:
        run_replay(participant_id=args.participant_id)
    finally:
        pg.quit()


if __name__ == "__main__":
    main()
