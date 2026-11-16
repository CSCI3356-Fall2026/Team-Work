
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from django.core.cache import cache

DINING_URL = "https://web.bc.edu/dining/hours/diningHours.json"
BC_TIMEZONE = ZoneInfo("America/New_York")


def get_dining_updates():
    now = datetime.now(BC_TIMEZONE)
    cache_key = "bc_dining_hours_json"

    data = cache.get(cache_key)

    if data is None:
        try:
            response = requests.get(DINING_URL, timeout=8)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data.get("items"), list):
                raise ValueError("Unexpected dining JSON format")
            cache.set(cache_key, data, 300)
        except (requests.RequestException, ValueError, AttributeError):
            data = {"items": []}

    today = now.date()
    weekday = (today.weekday() + 1) % 7
    current_minutes = now.hour * 60 + now.minute

    locations = {}

    for item in data["items"]:
        try:
            start_date = datetime.strptime(
                item["date begin"], "%Y-%m-%d"
            ).date()
            end_date = datetime.strptime(
                item["date end"], "%Y-%m-%d"
            ).date()

            if not start_date <= today <= end_date:
                continue

            days = item.get("days", "").split(":")
            if str(weekday) not in days:
                continue

            begin = item["time begin"]
            end = item["time end"]

            if begin == "0000" and end == "0000":
                continue

            start_minutes = int(begin[:2]) * 60 + int(begin[2:])
            end_minutes = int(end[:2]) * 60 + int(end[2:])

            # Allow for schedules that cross midnight.
            if end_minutes <= start_minutes:
                end_minutes += 1440

            is_open = (
                start_minutes <= current_minutes < end_minutes
            )

            name = item.get("area")
            if not name:
                continue

            entry = {
                "name": name,
                "session": item.get("session", ""),
                "open": is_open,
                "start": start_minutes,
                "end": end_minutes,
                "hours": (
                    f"{format_time(start_minutes)} - "
                    f"{format_time(end_minutes)}"
                ),
                "url": item.get("area url") or DINING_URL,
            }

            locations.setdefault(name, []).append(entry)

        except (KeyError, ValueError, TypeError):
            continue

    updates = []

    for name, sessions in locations.items():
        open_sessions = [s for s in sessions if s["open"]]

        if open_sessions:
            chosen = max(open_sessions, key=lambda s: s["end"])
            chosen = dict(chosen)
            chosen["status"] = "Open"
        else:
            upcoming = [
                s for s in sessions
                if s["start"] > current_minutes
            ]
            if upcoming:
                chosen = dict(min(upcoming, key=lambda s: s["start"]))
                chosen["status"] = "Opens today"
            else:
                chosen = dict(sessions[-1])
                chosen["status"] = "Closed"

        updates.append(chosen)

    
    updates.sort(key=lambda x: (not x["open"], x["name"]))

    
    # Only display the seven main dining locations.
    allowed_locations = {
        "Addie's",
        "Carney's Dining Room",
        "Lower Live",
        "Stuart Hall Dining Room",
        "Lyons Dining Area",
        "Brookline Dining",
        "College Road Cafe",
    }

    updates = [
        update for update in updates
        if update["name"] in allowed_locations
    ]

    # Always display Carney and Lower Live first.
    priority = {
        "Carney's Dining Room": 0,
        "Lower Live": 1,
    }

    updates.sort(
        key=lambda x: (
            priority.get(x["name"], 2),
            x["name"]
        )
    )

    for update in updates:
        if update["open"]:
            update["time_label"] = (
                f"Open until {format_time(update['end'])}"
            )
        elif update["status"] == "Opens today":
            update["time_label"] = (
                f"Opens at {format_time(update['start'])}"
            )
        else:
            update["time_label"] = "Closed for today"


    # Always display the two main dining halls.
    featured_locations = [
        "Carney's Dining Room",
        "Lower Live",
    ]

    existing_names = {update["name"] for update in updates}

    for name in featured_locations:
        if name not in existing_names:
            updates.append({
                "name": name,
                "session": "",
                "open": False,
                "status": "Unknown",
                "start": None,
                "end": None,
                "hours": "",
                "time_label": "Hours unavailable",
                "url": DINING_URL,
            })

    # Keep Carney and Lower Live at the top.
    priority = {
        "Carney's Dining Room": 0,
        "Lower Live": 1,
    }

    updates.sort(
        key=lambda x: (
            priority.get(x["name"], 2),
            x["name"]
        )
    )

    return updates

def format_time(minutes):
    hour = (minutes // 60) % 24
    minute = minutes % 60
    return f"{hour % 12 or 12}:{minute:02d} {'AM' if hour < 12 else 'PM'}"
