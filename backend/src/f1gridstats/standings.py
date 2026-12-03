#######################
# Imports and Libraries
#######################

from datetime import datetime, timezone

from .client import ergast_get

####################
# Auxiliary Function
####################

def _valid_standings(payload: object) -> bool:
    """True if `payload` carries the DriverStandings schema we parse."""
    return (isinstance(payload, dict)
            and isinstance(payload.get("MRData"), dict)
            and isinstance(payload["MRData"].get("StandingsTable"), dict))


###############
# Main Function
###############

def driver_standings(year: int) -> list[dict]:
    """Given a year, return a list of dictionaries. Each one of these
    dictionaries contains a driver's id, full name, and total points in that
    year's F1 drivers championship."""

    # The current season's standings still change after every race, so their
    # cache entries expire. Past seasons are immutable and are cached forever.
    use_cache = year < datetime.now(timezone.utc).year

    # Request Jolpica F1 API's data on the final driver standings for `year`.
    # For the current year this returns the partial standings so far. The
    # `limit` parameter is the API's pagination size (100 = maximum) and
    # comfortably covers the size of every F1 grid in a single page.
    data = ergast_get(f"{year}/driverstandings.json", {"limit": 100}, use_cache=use_cache, valid=_valid_standings)

    output_list = []
    try:
        standings_lists = data["MRData"]["StandingsTable"].get("StandingsLists", [])
        for standings_list in standings_lists:
            for st in standings_list.get("DriverStandings", []):
                drv = st["Driver"]
                output_list.append({
                    "id": drv["driverId"],
                    "name": f"{drv['givenName']} {drv['familyName']}",
                    "points": float(st["points"]),
                })
        total = int(data["MRData"].get("total", len(output_list)))
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError(f"Unexpected data format in Jolpica F1 API response: {exc}") from exc
    if len(output_list) < total:
        raise RuntimeError(f"driver standings for {year} truncated: got {len(output_list)} of {total} entries")
    return output_list
