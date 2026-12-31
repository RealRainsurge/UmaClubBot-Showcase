"""Load private project settings without requiring secrets in the source ZIP."""

import json
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROJECT_CONFIG_PATH = PROJECT_ROOT / "config.json"

ENVIRONMENT_FIELDS = {
    "api_key": "UMA_MOE_API_KEY",
    "circle_id": "UMA_MOE_CIRCLE_ID",
    "pass_quota": "UMACLUB_PASS_QUOTA",
    "warning_quota": "UMACLUB_WARNING_QUOTA",
}

INTEGER_FIELDS = {
    "circle_id",
    "pass_quota",
    "warning_quota",
}


def load_project_config():
    """Load config.json when present, then overlay explicitly set env values."""
    config = {}
    if PROJECT_CONFIG_PATH.is_file():
        loaded = json.loads(PROJECT_CONFIG_PATH.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError("The root config.json must contain a JSON object.")
        config.update(loaded)
    for field, environment_name in ENVIRONMENT_FIELDS.items():
        raw_value = os.environ.get(environment_name)
        if raw_value is None or not raw_value.strip():
            continue
        value = raw_value.strip()
        if field in INTEGER_FIELDS:
            try:
                value = int(value)
            except ValueError as error:
                raise ValueError(
                    f"{environment_name} must be a whole number."
                ) from error
        config[field] = value
    return config


def require_project_config(*fields):
    """Return settings or explain exactly how to supply omitted private values."""
    config = load_project_config()
    missing = [field for field in fields if config.get(field) in (None, "")]
    if missing:
        environment_names = [
            ENVIRONMENT_FIELDS[field]
            for field in missing
            if field in ENVIRONMENT_FIELDS
        ]
        raise RuntimeError(
            "Missing project setting(s): "
            + ", ".join(missing)
            + ". Restore the private root config.json or set: "
            + ", ".join(environment_names)
            + "."
        )
    return config
