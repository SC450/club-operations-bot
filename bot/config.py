# Imports
import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()
def _required(key: str) -> str:
    value = os.getenv(key)
    if not value:
        raise RuntimeError(f"{key} is not set in .env")
    return value

DISCORD_TOKEN = _required("DISCORD_TOKEN")
DATABASE_URL  = _required("DATABASE_URL")

# Discord IDs are integers. Reading them as str and forgetting to convert is a
# classic source of "why does get_guild return None".
DISCORD_GUILD_ID = int(_required("DISCORD_GUILD_ID"))
# Where birthday messages go.
GENERAL_CHANNEL_ID = int(_required("GENERAL_CHANNEL_ID"))
CLUB_TIMEZONE = os.getenv("CLUB_TIMEZONE", "America/Los_Angeles")

# Rotating "Playing ..." statuses, comma-separated. Purely cosmetic -- set it
# to whatever suits your org, or leave the default.
BOT_ACTIVITIES = [
    item.strip()
    for item in os.getenv("BOT_ACTIVITIES", "with the roster,the waiting game").split(",")
    if item.strip()
] or ["with the roster"]

# "development" or "production". Controls where logs go: a file locally, stdout
# in a container, where the platform collects it.
ENVIRONMENT = os.getenv("ENVIRONMENT", "development")

# Google Sheets. Deliberately NOT _required: the bot must still start when the
# Sheets sync has not been configured yet. bot/sheets.py fails loudly at the
# point of use instead, so a missing key breaks the sync and nothing else.
# Two ways in, because a container has no filesystem to put a key file on.
# Locally: a path to the downloaded JSON. In production: the JSON itself, set
# as a platform secret. The content form wins when both are present.
GOOGLE_SERVICE_ACCOUNT_JSON = os.getenv(
    "GOOGLE_SERVICE_ACCOUNT_JSON", "./secrets/service-account.json"
)
GOOGLE_SERVICE_ACCOUNT_INFO = os.getenv("GOOGLE_SERVICE_ACCOUNT_INFO", "")
BIRTHDAY_SHEET_ID = os.getenv("BIRTHDAY_SHEET_ID", "")
BIRTHDAY_SHEET_TAB = os.getenv("BIRTHDAY_SHEET_TAB", "Birthdays")
