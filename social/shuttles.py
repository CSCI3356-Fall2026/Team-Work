
import re
from datetime import datetime, timezone

import requests
from django.conf import settings
from django.core.cache import cache


BASE_URL = (
    "https://bostoncollege.transloc.com/"
    "Services/JSONPRelay.svc/"
)

ROUTE_NAMES = {
    5: "Comm Ave All Stops",
    13: "Newton Eagle All Stops",
    6: "Comm Ave Direct",
}

DATE_PATTERN = re.compile(r"/Date\((-?\d+)(?:[+-]\d{4})?\)/")


def transloc_request(endpoint, params):
    api_key = getattr(settings, "TRANSLOC_API_KEY", "")

    if not api_key:
        raise ValueError("TRANSLOC_API_KEY is not configured.")

    response = requests.get(
        BASE_URL + endpoint,
        params={"apiKey": api_key, **params},
        timeout=10,
    )
    response.raise_for_status()
    return response.json()


def get_routes():
    """Return the three BC routes and their stops."""
    cached = cache.get("bc_shuttle_routes_v1")
    if cached is not None:
        return cached

    data = transloc_request(
        "GetRoutesForMapWithScheduleWithEncodedLine",
        {"isDispatch": "false"},
    )

    routes = []

    for item in data:
        route_id = item.get("RouteID")

        if route_id not in ROUTE_NAMES:
            continue

        stops = []

        for stop in sorted(
            item.get("Stops", []),
            key=lambda s: s.get("Order", 0),
        ):
            stop_id = stop.get("AddressID")

            if stop_id is None:
                continue

            stops.append({
                "id": stop_id,
                "name": stop.get("Name") or stop.get("Description", ""),
            })

        routes.append({
            "id": route_id,
            "name": ROUTE_NAMES[route_id],
            "running": bool(item.get("IsRunning", False)),
            "stops": stops,
        })

    routes.sort(
        key=lambda r: list(ROUTE_NAMES).index(r["id"])
    )

    cache.set("bc_shuttle_routes_v1", routes, 60)
    return routes


def parse_transloc_date(value):
    """Convert a TransLoc /Date(milliseconds)/ value to UTC."""
    if not value:
        return None

    match = DATE_PATTERN.fullmatch(value)

    if not match:
        return None

    milliseconds = int(match.group(1))

    return datetime.fromtimestamp(
        milliseconds / 1000,
        tz=timezone.utc,
    )


def get_arrivals(route_id, stop_id):
    """Return upcoming arrival times for one route and stop."""
    cache_key = f"bc_shuttle_arrivals_{route_id}_{stop_id}"
    cached = cache.get(cache_key)

    if cached is not None:
        return cached

    data = transloc_request(
        "GetStopArrivalTimes",
        {
            "stopIds": str(stop_id),
            "version": "",
        },
    )

    now = datetime.now(timezone.utc)
    arrivals = []

    for entry in data:
        if entry.get("RouteId") != route_id:
            continue

        if entry.get("StopId") != stop_id:
            continue

        for prediction in entry.get("Times", []):
            if prediction.get("IsDeparted"):
                continue

            arrival_time = parse_transloc_date(
                prediction.get("Time")
                or prediction.get("ScheduledArrivalTime")
            )

            if arrival_time is None:
                continue

            seconds_remaining = (
                arrival_time - now
            ).total_seconds()

            # Ignore old predictions unless the bus is
            # explicitly marked as arriving.
            if (
                seconds_remaining < -60
                and not prediction.get("IsArriving")
            ):
                continue

            arriving = bool(prediction.get("IsArriving"))

            if arriving:
                label = "Arriving"
            elif seconds_remaining <= 0:
                label = "Due now"
            else:
                minutes = max(
                    1,
                    int((seconds_remaining + 59) // 60),
                )
                label = f"{minutes} min"

            arrivals.append({
                "label": label,
                "timestamp": arrival_time.isoformat(),
                "live": prediction.get("EstimateTime") is not None,
                "arriving": arriving,
                "vehicle_id": prediction.get("VehicleId"),
            })

    arrivals.sort(key=lambda a: a["timestamp"])
    arrivals = arrivals[:3]

    cache.set(cache_key, arrivals, 15)
    return arrivals
