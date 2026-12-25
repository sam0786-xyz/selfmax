"""Settings, read from the environment. No values are hard-coded here."""

import os
from datetime import timedelta, timezone

# SELFMAX is single-user: the owner recorded on every record.
OWNER = "me"

# The user's time zone, for "today" in daily summaries. A fixed offset: India has no daylight saving.
LOCAL_TZ = timezone(timedelta(hours=5, minutes=30), "IST")

# Private access token for the dashboard and iPhone Shortcuts.
ACCESS_TOKEN = os.environ.get("SELFMAX_ACCESS_TOKEN")

# Personal CFO integration: base URL, and the ID-token audience the CFO expects
# (must equal the CFO's SELFMAX_AUDIENCE).
CFO_BASE_URL = os.environ.get("CFO_BASE_URL")
CFO_AUDIENCE = os.environ.get("CFO_AUDIENCE")

# OpenRouter API key, used only through call_model().
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")
OPENROUTER_MODEL = os.environ.get("OPENROUTER_MODEL", "google/gemini-4-hydrogen")
