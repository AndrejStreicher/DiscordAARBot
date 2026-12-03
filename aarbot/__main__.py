"""Start the bot with ``python -m aarbot``."""

import logging
import sys

import discord
from dotenv import find_dotenv, load_dotenv

from .bot import AARBot
from .config import Config, ConfigError
from .db import Database

log = logging.getLogger("aarbot")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # Look for .env from the working directory. Real environment variables win.
    load_dotenv(find_dotenv(usecwd=True))
    try:
        config = Config.from_env()
    except ConfigError as error:
        log.error("Configuration error: %s", error)
        return 1

    db = Database(config.database_path)
    log.info("Database ready at %s", config.database_path)
    try:
        AARBot(config, db).run(config.discord_token, log_handler=None)
    except discord.LoginFailure:
        log.error("Discord rejected DISCORD_TOKEN")
        return 1
    except discord.PrivilegedIntentsRequired:
        log.error(
            "Turn on Message Content Intent for the bot in the Discord Developer Portal "
            "(Bot page, Privileged Gateway Intents)"
        )
        return 1
    except RuntimeError as error:
        log.error("%s", error)
        return 1
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
