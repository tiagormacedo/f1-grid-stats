#######################
# Imports and Libraries
#######################

import argparse
import csv
import re
from datetime import datetime, timezone

import requests

from .averages import season_table
from .standings import driver_standings

#####################
# Auxiliary Functions
#####################

_NUM_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?%?\s*$")

def _csv_safe(value: object) -> object:
    """Guard against spreadsheet formula injection on a csv cell content."""
    if not isinstance(value, str) or not value:
        return value
    if value[0] in ("=", "@", "\t", "\r", "\n"):
        return "'" + value
    stripped = value.lstrip()
    if not stripped:
        return value
    head = stripped[0]
    if head in ("=", "@"):
        return "'" + value
    if head in ("+", "-"):
        tail = stripped[1:]
        if tail and _NUM_RE.fullmatch(tail) is None:
            return "'" + value
    return value

def _year(arg: str) -> int:
    try:
        y = int(arg)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid year: {arg!r}") from None
    this_year = datetime.now(timezone.utc).year
    if not 1950 <= y <= this_year:
        raise argparse.ArgumentTypeError(f"year must be between 1950 and {this_year}")
    return y


###############
# Main Function
###############

def main() -> None:
    """Parse command arguments, fetch data from Jolpica F1 API, print this
    data on the terminal, and write it on a csv file."""

    # Parse the arguments of the CLI call.
    ap = argparse.ArgumentParser()
    ap.add_argument("year", type=_year)
    ap.add_argument("--csv", default=None, metavar="FILENAME", help="CSV filename (default: f1gridstats_<year>_table.csv)")
    ap.add_argument("--standings", action="store_true", help="classic WDC standings table instead of season averages")
    args = ap.parse_args()

    # Try to fetch the data.
    try:
        if args.standings:
            rows = driver_standings(args.year)
            if not rows:
                raise SystemExit(f"No drivers' standings data available for {args.year}.")
            headers = ["Pos", "Driver", "Points"]
            table = [[str(i), r["name"], f"{r['points']:g}"]
                     for i, r in enumerate(rows, 1)]
        else:
            headers, table = season_table(args.year)
    except (RuntimeError, requests.RequestException) as exc:
        raise SystemExit(f"error: {exc}")

    # Print the data on the terminal...
    widths = [max([len(h)] + [len(str(r[i])) for r in table if i < len(r)]) for i, h in enumerate(headers)]
    print("  ".join(h.ljust(w) for h, w in zip(headers, widths)))
    print("  ".join("-" * w for w in widths))
    for r in table:
        print("  ".join(str(c).ljust(w) for c, w in zip(r, widths)))

    # ... and try to write the data on a csv file.
    csv_path = args.csv or f"f1gridstats_{args.year}_{'standings' if args.standings else 'table'}.csv"
    try:
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow([_csv_safe(str(h)) for h in headers])
            w.writerows([[_csv_safe(str(c)) for c in r] for r in table])
    except OSError as exc:
        raise SystemExit(f"error: cannot write {csv_path}: {exc}")
    print(f"\nData written to {csv_path}")


if __name__ == "__main__":
    main()
