"""Log rendering.

These guard the shape of the log stream, which is what operators grep and what
any log shipper parses.
"""

from __future__ import annotations

import json
import logging

import pytest
import structlog

from feedback_bot.logging_config import configure_logging, get_logger


@pytest.fixture(autouse=True)
def _restore_logging():
    """configure_logging mutates global state; put it back afterwards."""
    yield
    structlog.reset_defaults()
    logging.getLogger().handlers.clear()


def lines(capsys) -> list[str]:
    return [line for line in capsys.readouterr().out.splitlines() if line.strip()]


def test_events_are_rendered_as_one_flat_json_object(capsys):
    configure_logging(level="INFO", json_output=True)
    get_logger("demo").info("session.opened", session_id=7, responses=3)

    payload = json.loads(lines(capsys)[0])
    assert payload["event"] == "session.opened"
    assert payload["session_id"] == 7
    assert payload["responses"] == 3
    assert payload["level"] == "info"
    assert payload["logger"] == "demo"
    assert "timestamp" in payload
    # The event must be a plain string, not JSON encoded a second time.
    with pytest.raises(json.JSONDecodeError):
        json.loads(payload["event"])


def test_stdlib_logs_land_in_the_same_format(capsys):
    """discord.py logs through the stdlib; one stream, one shape."""
    configure_logging(level="INFO", json_output=True)
    logging.getLogger("discord.client").info("logging in using static token")

    payload = json.loads(lines(capsys)[0])
    assert payload["event"] == "logging in using static token"
    assert payload["logger"] == "discord.client"
    assert payload["level"] == "info"


def test_exceptions_are_included(capsys):
    configure_logging(level="INFO", json_output=True)
    try:
        raise RuntimeError("database is down")
    except RuntimeError:
        get_logger("demo").exception("scheduler.open_sweep_failed")

    payload = json.loads(lines(capsys)[0])
    assert payload["event"] == "scheduler.open_sweep_failed"
    assert "RuntimeError: database is down" in payload["exception"]


def test_level_filtering_is_applied(capsys):
    configure_logging(level="WARNING", json_output=True)
    log = get_logger("demo")
    log.info("quiet.event")
    log.warning("loud.event")

    events = [json.loads(line)["event"] for line in lines(capsys)]
    assert events == ["loud.event"]


def test_console_mode_is_human_readable(capsys):
    configure_logging(level="INFO", json_output=False)
    get_logger("demo").info("session.closed", session_id=7)

    output = lines(capsys)[0]
    assert "session.closed" in output
    assert "session_id" in output
    with pytest.raises(json.JSONDecodeError):
        json.loads(output)
