import asyncio
import sys

from silp_bot.main import BotConfigError, main

try:
    asyncio.run(main())
except BotConfigError as exc:
    sys.exit(f"cannot start the bot: {exc}")
