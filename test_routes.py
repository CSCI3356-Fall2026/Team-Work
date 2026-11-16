
import requests

URL = (
    "https://bostoncollege.transloc.com/"
    "Services/JSONPRelay.svc/"
    "GetRoutesForMapWithScheduleWithEncodedLine"
)

params = {
    "apiKey": "8882812681",
    "isDispatch": "false",
}

response = requests.get(URL, params=params, timeout=10)
response.raise_for_status()

routes = response.json()

wanted_routes = {
    "Comm Ave All Stops",
    "Newton Eagle All Stops",
    "Comm Ave Direct",
}

for route in routes:
    name = route.get("Description", "")

    if name not in wanted_routes:
        continue

    print(f"\nROUTE: {name}")
    print(f"Route ID: {route['RouteID']}")
    print(f"Running: {route.get('IsRunning')}")
    print("Stops:")

    stops = sorted(
        route.get("Stops", []),
        key=lambda stop: stop.get("Order", 0)
    )

    for stop in stops:
        print(
            f"  {stop['Order']}. "
            f"{stop['Name']} "
            f"(Stop ID: {stop['AddressID']})"
        )
