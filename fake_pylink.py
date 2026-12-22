# fake_pylink.py
from pathlib import Path
import pygame as pg

BX_AVERAGE = 0
ESC_KEY = 27
NO_REPLY = 1000
RECORD_LINK_SAMPLES = 4

class MouseSample:
    def __init__(self, pos):
        self.pos = pos
    def getLeftEye(self):
        return None
    def getRightEye(self):
        return self
    def getPupilSize(self):
        return 1
    def getGaze(self):
        return self.pos


class EyeLink:
    def __init__(self, host):
        print(f"[MOCK] EyeLink({host})")
        self.recording = False

    def isConnected(self):
        return 1

    def setOfflineMode(self):
        print("[MOCK] offline mode")

    def openDataFile(self, name):
        print(f"[MOCK] open EDF: {name}")
        return 0

    def sendCommand(self, command):
        print(f"[MOCK] command: {command}")
        return 0

    def sendMessage(self, message):
        print(f"[MOCK] message: {message}")
        return 0

    def doTrackerSetup(self):
        print("[MOCK] tracker setup skipped")

    def doDriftCorrect(self, *args):
        print("[MOCK] drift correction skipped")
        return 0

    def imageBackdrop(self, filename, xs, ys, width, height, xd, yd, options):
        image = pg.image.load(filename)
        if image.get_size() != (width, height) or self.recording:
            return -1
        print(f"[MOCK] Host backdrop: {Path(filename).name} {width}x{height}")
        return 0

    def startRecording(self, *args):
        print("[MOCK] recording started")
        self.recording = True
        return 0

    def isRecording(self):
        return 0

    def stopRecording(self):
        print("[MOCK] recording stopped")
        self.recording = False
        return 0

    def closeDataFile(self):
        print("[MOCK] EDF closed")
        return 0

    def receiveDataFile(self, remote_name, local_path, *args):
        # Write a placeholder file so the program's size/file checks pass.
        data = b"MOCK EDF - not real EyeLink recording\n"
        Path(local_path).write_bytes(data)
        print(f"[MOCK] wrote placeholder EDF: {local_path}")
        return len(data)

    def close(self):
        print("[MOCK] connection closed")

    def getNewestSample(self):
        print("[MOCK] getNewestSample")
        if (self.recording and pg.mouse.get_focused()):
            return MouseSample(pg.mouse.get_pos())
        return None


def openGraphicsEx(graphics):
    print("[MOCK] calibration graphics skipped")


def msecDelay(ms):
    print(f"[MOCK] delay {ms} ms")


class CalibrationGraphics:
    def __init__(self, eye, screen):
        pass