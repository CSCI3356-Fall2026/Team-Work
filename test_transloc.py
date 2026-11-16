
import requests
import json

URL = (
    "https://bostoncollege.transloc.com/"
    "Services/JSONPRelay.svc/GetStopArrivalTimes"
)

params = {
    "apiKey": "8882812681",
    "stopIds": "21",
    "version": "",
}

try:
    response = requests.get(URL, params=params, timeout=10)

    print("HTTP status:", response.status_code)
    print("Content type:", response.headers.get("Content-Type"))

    response.raise_for_status()

    data = response.json()

    print(json.dumps(data, indent=2)[:6000])

except requests.RequestException as error:
    print("Request failed:", error)
except ValueError:
    print("Response is not valid JSON:")
    print(response.text[:1000])
