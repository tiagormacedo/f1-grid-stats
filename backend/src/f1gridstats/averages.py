#######################
# Imports and Libraries
#######################

import re
from collections import defaultdict
from datetime import datetime, timezone
from statistics import mean

import requests

from .client import ergast_get
from .standings import driver_standings

###########
# Constants
###########

METRICS_PRE_SPRINT = {
    "Avg": dict(include_sprints=False, per_weekend=False, punish=False),
    "PAvg": dict(include_sprints=False, per_weekend=False, punish=True),
}

METRICS_SPRINT_ERA = {
    "AvgGP": dict(include_sprints=False, per_weekend=False, punish=False),
    "AvgWknd": dict(include_sprints=True, per_weekend=True, punish=False),
    "AvgAll": dict(include_sprints=True, per_weekend=False, punish=False),
    "PAvgGP": dict(include_sprints=False, per_weekend=False, punish=True),
    "PAvgWknd": dict(include_sprints=True, per_weekend=True, punish=True),
    "PAvgAll": dict(include_sprints=True, per_weekend=False, punish=True),
}

NUMERIC = re.compile(r"[0-9]+")


#####################
# Auxiliary Functions
#####################

def fmt(x: float | None) -> str:
    return "-" if x is None else f"{x:.2f}"

def is_classified(res: dict) -> bool:
    """Given a dictionary, determine if it contains a number in its
    `positionText` key and doesn't contain `disqualified` or `excluded` in its
    `status` key. Return True if both and False otherwise."""
    if NUMERIC.fullmatch(str(res.get("positionText", ""))):
        status = str(res.get("status", "")).lower()
        return not any(s in status for s in ("disqualified", "excluded"))
    else:
        return False


############
# Main Class
############

class SeasonData:
    """Everything the metrics need, fetched once (disk cache makes re-runs free)."""

    def __init__(self, year: int):
        self.year = year
        self._use_cache = self.year < datetime.now(timezone.utc).year

        # Try to fetch the schedule from Jolpica F1 API. The result is a list
        # of dictionaries, one per race. "round" and "Sprint" are two of these
        # dictionary keys.
        try:
            schedule = ergast_get(f"{self.year}.json", use_cache=self._use_cache)["MRData"]["RaceTable"]["Races"]
        except (requests.RequestException, RuntimeError, KeyError, TypeError) as exc:
            raise RuntimeError(f"cannot load {self.year} schedule: {exc}") from exc
        try:
            self.rounds = [int(race["round"]) for race in schedule]
            self.sprint_rounds = {int(race["round"]) for race in schedule if "Sprint" in race}
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError(f"unexpected schedule format for {self.year}: {exc}") from exc

        # self.gp is a dictionary whose keys are the number of each round. The
        # values are dictionaries whose keys are driver ids. And the values of
        # the values are also dictionaries. "positionText", "status" and
        # "Driver" are some of these dictionary keys.
        self.gp: dict[int, dict[str, dict]] = defaultdict(dict)
        self.sprint: dict[int, dict[str, dict]] = defaultdict(dict)
        try:
            for rnd, res in self._paged(self.year, "results", "Results", use_cache=self._use_cache):
                self.gp[rnd][res["Driver"]["driverId"]] = res
            for rnd, res in self._sprints():
                self.sprint[rnd][res["Driver"]["driverId"]] = res
        except (requests.RequestException, RuntimeError, KeyError, TypeError, ValueError) as exc:
            raise RuntimeError(f"cannot load {self.year} race results: {exc}") from exc

        # Refuse to build metrics from a season whose results came back empty
        # (e.g., a misreported total would otherwise yield an all-'-' table
        # with no diagnostic).
        if self.rounds and not self.gp:
            raise RuntimeError(f"no race results found for {self.year} though the schedule has {len(self.rounds)} rounds")

        # A dictionary whose keys are tuples (label, round), where `label` is
        # "gp" or "sprint" and `round` is a race round number in the
        # championship, and whose values are the number of drivers on the grid
        # in that race, including classified finishers and DNF/DNS/DSQ entries
        # and excluding DNQ/DNPQ entries.
        self.last_entrant: dict[tuple[str, int], int] = {}
        for label, table in (("gp", self.gp), ("sprint", self.sprint)):
            for rnd, entries in table.items():
                runners = [e for e in entries.values() if str(e.get("status", "")).lower() not in ("did not qualify", "did not prequalify")]
                self.last_entrant[(label, rnd)] = len(runners)

    @staticmethod
    def _paged(year: int, kind: str, key: str, use_cache: bool = True) -> list[tuple[int, dict]]:
        """Return a list of races' round numbers and results, obtained from
        Jolpica F1 API by flattening the request. A race may straddle pages.
        The parameters `kind` and `key` filter the results."""
        out, offset = [], 0
        pages = 0
        while True:
            pages += 1
            if pages > 100:
                raise RuntimeError(f"pagination for {year}/{kind} did not terminate")
            data = ergast_get(f"{year}/{kind}.json", {"limit": 100, "offset": offset}, use_cache=use_cache)
            try:
                mr = data["MRData"]
                total, races = int(mr["total"]), mr["RaceTable"]["Races"]
            except (KeyError, TypeError, ValueError) as exc:
                raise RuntimeError(f"{year}/{kind}: malformed API response: {exc}") from exc

            got = 0
            try:
                for race in races:
                    rnd = int(race["round"])
                    for res in race.get(key, []):
                        out.append((rnd, res))
                        got += 1
            except (KeyError, TypeError) as exc:
                raise RuntimeError(f"{year}/{kind}: malformed race entry: {exc}") from exc

            if got == 0:
                if offset < total:
                    raise RuntimeError(f"{year}/{kind}: empty page at offset {offset} (total={total})")
                return out
            if offset + got >= total:
                return out
            offset += got

    def _sprints(self) -> list[tuple[int, dict]]:
        """Return a list of sprint races' round numbers and results pairs for
        every sprint race."""
        if not self.sprint_rounds:
            return []
        # Try to get the sprint races' batch of results using self._paged.
        try:
            entries = self._paged(self.year, "sprint", "SprintResults", use_cache=self._use_cache)
            if entries:
                return entries
        except (requests.RequestException, RuntimeError, KeyError, TypeError):
            pass
        # If it doesn't work, try to fetch the data directly from Jolpica F1
        # API round-by-round.
        out = []
        for rnd in sorted(self.sprint_rounds):
            try:
                data = ergast_get(f"{self.year}/{rnd}/sprint.json", use_cache=self._use_cache)
            except (requests.RequestException, RuntimeError) as exc:
                raise RuntimeError(f"cannot load {self.year} round {rnd} sprint results: {exc}") from exc
            try:
                for race in data["MRData"]["RaceTable"]["Races"]:
                    for res in race.get("SprintResults", []):
                        out.append((int(race["round"]), res))
            except (KeyError, TypeError, ValueError) as exc:
                raise RuntimeError(f"malformed sprint data for {self.year} round {rnd}: {exc}") from exc
        return out


################
# Main Functions
################

def average_position(sd: SeasonData, did: str, *, include_sprints: bool = True,
                     per_weekend: bool = False, punish: bool = False) -> float | None:
    """Average finishing position of a driver_id (`did`) in a season (`sd`) calculated in several different ways, depending on several parameters."""

    # Auxiliary function. Returns a tuple of tuples (kind, result), where:
    # kind is `gp` (a GP weekend) or `sprint` (a sprint weekend); and result
    # is a dictionary containing the result of a driver (with driver_id = did)
    # in a certain round (rnd).
    def _entries(rnd: int):
        yield "gp", sd.gp.get(rnd, {}).get(did)
        if include_sprints:
            yield "sprint", sd.sprint.get(rnd, {}).get(did)

    # Auxiliary function #2. Returns a list of none, one, or two numbers, which
    # represent the finishing positions of a driver (`did`) in a round
    # (`rnd`).
    def _entry_value(kind: str, rnd: int, res: dict) -> float | None:
        if is_classified(res):
            return float(res["positionText"])
        if not punish:
            return None
        last = sd.last_entrant.get((kind, rnd))
        return float(last + 1) if last is not None else None

    def _round_values(rnd: int) -> list[float]:
        vals = []
        for kind, res in _entries(rnd):
            if res is None:
                continue
            if (v := _entry_value(kind, rnd, res)) is not None:
                vals.append(v)
        return vals

    # If the average is taken "per_weekend", then the results of the sprint
    # race and the GP will be averaged first. Then, the average position over
    # the season will use this average as the final position of the weekend.
    if per_weekend:
        weekend_means = [mean(vs) for rnd in sd.rounds if (vs := _round_values(rnd))]
        return mean(weekend_means) if weekend_means else None
    # Otherwise, just take the average finishing positions of all the races in
    # the season. Including sprints, if include_sprints, and considering only
    # GPs, otherwise.
    else:
        all_vals = [v for rnd in sd.rounds for v in _round_values(rnd)]
        return mean(all_vals) if all_vals else None

def season_table(year: int) -> tuple[list[str], list[list[str]]]:
    """Return the (headers, rows) of the per-driver season metrics table."""
    standings = driver_standings(year)
    if not standings:
        raise RuntimeError(f"No drivers' standings data available for {year}.")
    sd = SeasonData(year)
    metrics = METRICS_PRE_SPRINT if year < 2021 else METRICS_SPRINT_ERA
    rows = []
    for st in standings:
        did = st["id"]
        vals = [average_position(sd, did, **kw) for kw in metrics.values()]
        num_races = sum(1 for rnd in sd.rounds if (res := sd.gp.get(rnd, {}).get(did)) and str(res.get("status", "")).lower() not in ("did not qualify", "did not prequalify"))
        rows.append([st["name"], f"{st['points']:g}", *[fmt(v) for v in vals], str(num_races)])
    return ["Driver", "Points", *metrics, "Races #"], rows
