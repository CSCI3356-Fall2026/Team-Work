
import requests

BASE_URL = (
    "https://bostoncollege.transloc.com/"
    "Services/JSONPRelay.svc/"
)

tests = {
    "Routes": (
        "GetRoutesForMapWithScheduleWithEncodedLine",
        {"isDispatch": "false"},
    ),
    "Arrivals": (
        "GetStopArrivalTimes",
        {"stopIds": "21", "version": ""},
    ),
}

for name, (endpoint, params) in tests.items():
    try:
        response = requests.get(
            BASE_URL + endpoint,
            params=params,
            timeout=5,
        )

        print(f"\n{name}")
        print("Status:", response.status_code)
        print("Content type:", response.headers.get("Content-Type"))
        print("Response:", response.text[:300])

    except requests.RequestException as error:
        print(f"{name}: {error}")
