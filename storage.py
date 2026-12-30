import json
import os


def load_json(filename, default=None):
    if default is None:
        default = {}
    if not filename:
        return default
    if not os.path.exists(filename):
        return default
    with open(filename, encoding="utf-8") as f:
        return json.load(f)


def save_json(filename, data):
    with open(filename, "w") as f:
        json.dump(data, f, indent=4)
