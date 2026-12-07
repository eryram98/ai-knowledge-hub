"""Readable dates, times and money for every page (pages are scripts, so they can't import each other)."""

import math
from datetime import datetime, timezone


def days_ago(age_days, stale=False):
    """'Today', 'Yesterday', '3 days ago', plus ' (stale)' when asked; '' without an age."""
    if age_days is None:
        return ""
    if age_days == 0:
        text = "Today"
    elif age_days == 1:
        text = "Yesterday"
    else:
        text = "{0} days ago".format(age_days)
    return text + (" (stale)" if stale else "")


def local_time(value, tz=None):
    """'2026-12-04T15:59:00Z' -> 'Dec 4, 15:59' in local time (tz: a tzinfo, for tests); '' when empty.

    A value that isn't an ISO timestamp is returned as it is. A timestamp without a zone counts as UTC, like the
    API's.
    """
    if not value:
        return ""
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(tz)
    return "{0} {1}, {2}".format(moment.strftime("%b"), moment.day, moment.strftime("%H:%M"))


def format_usd(value):
    """'$0' for nothing, '$0.0015' (2 significant digits) under a cent, '$0.022' or '$1.2345' above; '—' unknown."""
    if value is None:
        return "—"
    if value == 0:
        return "$0"
    if abs(value) < 0.01:
        decimals = 1 - int(math.floor(math.log10(abs(value))))
    else:
        decimals = 4
    text = "{0:,.{1}f}".format(value, decimals)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "$" + text
