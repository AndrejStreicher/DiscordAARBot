"""Start the bot with ``python -m aarbot``."""

import logging
import sys

import discord
from dotenv import find_dotenv, load_dotenv

from .bot import AARBot
from .config import Config, ConfigError
from .db import Database

log = logging.getLogger("aarbot")

# BSD sysexits.h EX_CONFIG: non-retryable configuration/auth error.
# Referenced by RestartPreventExitStatus in nix/module.nix so systemd does not
# restart-loop and burn through Discord's 1000-identifies/day limit.
EXIT_CONFIG = 78
_GATEWAY_AUTH_FAILED = 4004


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # Look for .env from the working directory. Real environment variables win.
    load_dotenv(find_dotenv(usecwd=True))
    try:
        config = Config.from_env()
    except ConfigError as error:
        log.error("Configuration error: %s", error)
        return EXIT_CONFIG

    db = Database(config.database_path)
    log.info("Database ready at %s", config.database_path)
    try:
        AARBot(config, db).run(config.discord_token, log_handler=None)
    except discord.LoginFailure:
        log.error("Discord rejected DISCORD_TOKEN")
        return EXIT_CONFIG
    except discord.PrivilegedIntentsRequired:
        log.error(
            "Turn on Message Content Intent for the bot in the Discord Developer Portal "
            "(Bot page, Privileged Gateway Intents)"
        )
        return EXIT_CONFIG
    except discord.ConnectionClosed as error:
        if error.code == _GATEWAY_AUTH_FAILED:
            log.error("Discord rejected DISCORD_TOKEN (gateway close %d)", error.code)
            return EXIT_CONFIG
        raise
    except RuntimeError as error:
        log.error("%s", error)
        return 1
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
