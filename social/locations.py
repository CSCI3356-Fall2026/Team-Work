"""Campus map bounds and curated meeting points (longitude, latitude)."""

from decimal import Decimal
from math import asin, cos, radians, sin, sqrt

EVENT_LOCATIONS = {
    "Gasson Hall": (-71.17044578574028, 42.335796304386086),
    "Stokes Lawn": (-71.17045330941065, 42.33420406880544),
    "O'Neill Library": (-71.16931364688395, 42.33634973393727),
    "Bapst Library": (-71.1713410161932, 42.33695600104827),
    "McElroy Commons": (-71.17151704976453, 42.33351588702255),
    "Conte Forum": (-71.16770357386628, 42.33516134264615),
    "Alumni Stadium": (-71.16643601619346, 42.33531841376281),
    "Robsham Theater": (-71.16765345903431, 42.33782464058769),
    "Connell Recreation Center": (-71.16454065852079, 42.33753879906197),
    "Cleveland Circle": (-71.14894268735736, 42.33641110290295),
    "Tennis Courts": (-71.16592894574315, 42.337136606788654),
    "Mods": (-71.16657005960326, 42.33799627755088),
}

# Recognize common names used before locations became a dropdown.
LOCATION_ALIASES = {"Gasson": "Gasson Hall", "Library": "O'Neill Library"}
CAMPUS_MAP_BOUNDS = ((-71.181, 42.326), (-71.14, 42.347))
CUSTOM_PIN_MIN_DISTANCE_METERS = 25


def is_within_campus_map(longitude, latitude):
    (west, south), (east, north) = CAMPUS_MAP_BOUNDS
    return (
        Decimal(str(west)) <= longitude <= Decimal(str(east))
        and Decimal(str(south)) <= latitude <= Decimal(str(north))
    )


def nearby_preset_location(longitude, latitude):
    """Return the nearest preset within the custom pin exclusion radius."""
    lng, lat = radians(longitude), radians(latitude)
    nearest = None
    min_distance = CUSTOM_PIN_MIN_DISTANCE_METERS
    for name, (preset_lng, preset_lat) in EVENT_LOCATIONS.items():
        other_lng, other_lat = radians(preset_lng), radians(preset_lat)
        haversine = sin((other_lat - lat) / 2) ** 2 + (
            cos(lat) * cos(other_lat) * sin((other_lng - lng) / 2) ** 2
        )
        distance = 2 * 6_371_008.8 * asin(sqrt(haversine))
        if distance < min_distance:
            nearest, min_distance = name, distance
    return nearest
