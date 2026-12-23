import json
from pathlib import Path

HOST = "100.1.1.1"
ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "experiment_config.json"


class Session:
    """Shared runtime state for one experiment launch."""

    def __init__(self):
        self.eye = None
        self.pylink = None
        self.CalibrationGraphics = None
        self.screen = None
        self.font = None
        self.small_font = None
        self.session_dir = None
        self.mock = False


def check(code):
    if code not in (0, None):
        raise RuntimeError(f"Ошибка EyeLink, код {code}")


def load_config(path=None):
    config_path = CONFIG_PATH if path is None else Path(path)
    if not config_path.is_file():
        raise FileNotFoundError(f"Нет конфигурации: {config_path}")
    with config_path.open("r", encoding="utf-8") as file:
        config = json.load(file)
    if not config.get("plans"):
        raise ValueError("В experiment_config.json должен быть хотя бы один план в поле plans")
    for item in config["plans"]:
        if "image" not in item:
            raise ValueError(f"В записи плана отсутствует обязательное поле 'image': {item}")
        if not item.get("walkable_mask"):
            raise ValueError(f"Для плана {item['image']} задайте walkable_mask")
    return config
