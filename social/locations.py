"""Curated event meeting points (longitude, latitude), approximately at entrances."""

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
