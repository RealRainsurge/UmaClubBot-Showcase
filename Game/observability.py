"""Secret-safe structured logging for hosted UmaClubBot processes."""

import json
import logging
import os
import re
import sys
from datetime import datetime, timezone


SENSITIVE_FIELD_PARTS = (
    "api_key",
    "authorization",
    "database_url",
    "password",
    "secret",
    "token",
)

DISCORD_TOKEN_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{6,}\."
    r"[A-Za-z0-9_-]{20,}(?![A-Za-z0-9_-])"
)
DATABASE_CREDENTIAL_PATTERN = re.compile(
    r"(?P<scheme>postgres(?:ql)?(?:\+[A-Za-z0-9_]+)?://)"
    r"[^\s:/@]+:[^\s@]+@",
    re.IGNORECASE,
)


def _sensitive_environment_values():
    values = []
    for name in (
        "DISCORD_BOT_TOKEN",
        "UMA_MOE_API_KEY",
        "DATABASE_URL",
        "RESTORE_DATABASE_URL",
        "UMACLUB_BACKUP_KEY",
        "SENTRY_DSN",
    ):
        value = os.environ.get(name, "").strip()
        if len(value) >= 8:
            values.append(value)
    return tuple(values)


def redact_text(value):
    text = str(value)
    text = DISCORD_TOKEN_PATTERN.sub("[REDACTED_DISCORD_TOKEN]", text)
    text = DATABASE_CREDENTIAL_PATTERN.sub(
        lambda match: f"{match.group('scheme')}[REDACTED]@",
        text,
    )
    for secret in _sensitive_environment_values():
        text = text.replace(secret, "[REDACTED]")
    return text


def _redact_value(key, value):
    normalized_key = str(key).lower()
    if any(part in normalized_key for part in SENSITIVE_FIELD_PARTS):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {k: _redact_value(k, v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact_value(key, item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


class JsonLogFormatter(logging.Formatter):
    """Emit one JSON object per line without including production secrets."""

    def format(self, record):
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
        }
        event = getattr(record, "event", None)
        if event:
            payload["event"] = str(event)
        fields = getattr(record, "operation_fields", None)
        if isinstance(fields, dict):
            payload.update(
                {key: _redact_value(key, value) for key, value in fields.items()}
            )
        if record.exc_info:
            payload["exception"] = redact_text(
                self.formatException(record.exc_info)
            )
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def configure_logging():
    """Configure process logging once and preserve readable local defaults."""
    root = logging.getLogger()
    if getattr(root, "_umaclubbot_configured", False):
        return
    level_name = os.environ.get("UMACLUB_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    if os.environ.get("UMACLUB_LOG_FORMAT", "text").lower() == "json":
        handler.setFormatter(JsonLogFormatter())
    else:
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)-8s %(name)s %(message)s"
            )
        )
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
    root._umaclubbot_configured = True


def get_logger(name):
    return logging.getLogger(name)


def log_event(logger, event, *, level=logging.INFO, **fields):
    logger.log(
        level,
        event.replace("_", " "),
        extra={"event": event, "operation_fields": fields},
    )
