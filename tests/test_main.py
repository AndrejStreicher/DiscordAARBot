"""Process exit codes for startup and Discord connection failures."""

from unittest.mock import MagicMock

import discord
import pytest

from aarbot import __main__ as entrypoint
from aarbot.config import Config

EX_CONFIG = 78


def _configure_env(monkeypatch, tmp_path):
    monkeypatch.setattr(entrypoint, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(
        entrypoint.Config,
        "from_env",
        classmethod(
            lambda cls: Config(
                discord_token="test-token",
                database_path=str(tmp_path / "test.sqlite3"),
            )
        ),
    )


def _connection_closed(code: int) -> discord.ConnectionClosed:
    socket = MagicMock()
    socket.close_code = code
    return discord.ConnectionClosed(socket, shard_id=None, code=code)


def test_missing_config_exits_with_ex_config(monkeypatch):
    monkeypatch.setattr(entrypoint, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)

    assert entrypoint.main() == EX_CONFIG


@pytest.mark.parametrize(
    "error",
    [
        discord.LoginFailure("Improper token has been passed."),
        discord.PrivilegedIntentsRequired(shard_id=None),
        _connection_closed(4004),
    ],
    ids=["login-failure", "privileged-intents", "gateway-auth-failed"],
)
def test_permanent_discord_errors_exit_with_ex_config(monkeypatch, tmp_path, error):
    _configure_env(monkeypatch, tmp_path)
    monkeypatch.setattr(entrypoint.AARBot, "run", MagicMock(side_effect=error))

    assert entrypoint.main() == EX_CONFIG


def test_runtime_error_exits_with_general_failure(monkeypatch, tmp_path):
    _configure_env(monkeypatch, tmp_path)
    monkeypatch.setattr(entrypoint.AARBot, "run", MagicMock(side_effect=RuntimeError("boom")))

    assert entrypoint.main() == 1


def test_non_auth_gateway_close_is_not_treated_as_config_error(monkeypatch, tmp_path):
    _configure_env(monkeypatch, tmp_path)
    monkeypatch.setattr(
        entrypoint.AARBot, "run", MagicMock(side_effect=_connection_closed(1006))
    )

    with pytest.raises(discord.ConnectionClosed):
        entrypoint.main()
