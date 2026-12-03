#######################
# Imports and Libraries
#######################

import hashlib
import json
import os
import re
import tempfile
import time
from collections.abc import Callable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests

from . import __version__

##################
# Global Constants
##################

# Jolpica F1 API's base URL.
BASE_URL = "https://api.jolpi.ca/ergast/f1"

# Directory that holds cached files.
CACHE_DIR = Path(os.environ.get("F1DATA_CACHE_DIR", ".jolpica_cache"))

# Minimum gap between requests, which keeps the requests-per-second ratio
# below Jolpica F1 API's burst limit (4 req/s).
MIN_GAP = 1.0

# Maximal number of times ergast_get will try to fetch information from the
# Jolpica F1 API.
MAX_ATTEMPTS = 3

# Maximal waiting time (in seconds) between attempts in ergast_get.
MAX_BACKOFF = 60.0

# HTTP statuses worth retrying: request timeout (408), rate limiting (429)
# and transient server-side failures (5xx).
RETRYABLE_STATUSES = frozenset({408, 429, 500, 502, 503, 504})

# Network-level exceptions worth retrying.
RETRYABLE_EXCEPTIONS = (requests.exceptions.Timeout,
                        requests.exceptions.ConnectionError,
                        requests.exceptions.ChunkedEncodingError)

# Initialize a time tracker to avoid breakingJolpica F1 API's documented burst
# limit (documented 4 requests per second).
_last_request = 0.0

# Initialize a persistent session.
_session = requests.Session()
_session.headers["User-Agent"] = f"f1gridstats-cli/{__version__}"


#####################
# Auxiliary Functions
#####################

def _atomic_write_json(path: Path, payload: dict) -> None:
    """Write `payload` to `path` as JSON data atomically."""
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    tmp_path = Path(tmp_name)
    fh = None
    try:
        fh = os.fdopen(fd, "w", encoding="utf-8")
        with fh:
            json.dump(payload, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        if fh is None:
            os.close(fd)
        tmp_path.unlink(missing_ok=True)
        raise

def _cache_key(slug: str, params: dict) -> str:
    """Deterministic, filename-safe cache file name: readable slug prefix plus
    a digest of the canonical slug+params."""
    canonical = json.dumps({"slug": slug, "params": params}, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    prefix = re.sub(r"\W+", "_", slug).strip("_")[:80]
    return f"{prefix}-{digest}"

def _retry_after_seconds(value: str) -> float:
    """Convert a Retry-After header value (delay in seconds, or an HTTP-date)
    into seconds. Return 0.0 if it cannot be parsed."""
    try:
        return float(value)
    except ValueError:
        try:
            dt = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return 0.0
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (dt - datetime.now(timezone.utc)).total_seconds())

def _sleep_time(last: float = 0.0) -> float:
    """Given a time (`last`), if the time elapsed since `last` is shorter
    than MIN_GAP, then this function makes the code sleep until MIN_GAP has
    elapsed, and returns the current time."""
    gap = MIN_GAP - (time.monotonic() - last)
    if gap > 0:
        time.sleep(gap)
    return time.monotonic()

def _valid_race_table(payload: object) -> bool:
    """True if `payload` carries the RaceTable schema that schedule, results
    and sprint parsers need."""
    return (isinstance(payload, dict)
            and isinstance(payload.get("MRData"), dict)
            and isinstance(payload["MRData"].get("RaceTable"), dict)
            and isinstance(payload["MRData"]["RaceTable"].get("Races"), list))


###############
# Main Function
###############

def ergast_get(slug: str, params: dict | None = None, use_cache: bool = True,
               valid: Callable[[object], bool] | None = None) -> dict:
    """Given a Jolpica F1 API slug, return a JSON dictionary containing the
    relevant data (cached or retrieved from the Jolpica F1 API)."""

    global _last_request
    cache_file = None
    params = params or {}
    if valid is None:
        valid = _valid_race_table

    if use_cache:
        try:
            # Create the cache directory, if it doesn't already exist.
            CACHE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)

            # Check if a cache file for these parameters already exists and its
            # data is a well formed json.
            cache_file = CACHE_DIR / f"{_cache_key(slug, params)}.json"
            try:
                payload = json.loads(cache_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                payload = None

            # If the cache file exists and its json data is ok, return this data.
            if valid(payload):
                return payload  # pyright: ignore[reportReturnType]
            # else: the cache is corrupt and requires refetch.
        except OSError:
            cache_file = None

    # If use_cache is False, or the cache file is missing/stale/corrupt,
    # fetch the data from the Jolpica F1 API.
    url = f"{BASE_URL}/{slug.lstrip('/')}"
    for attempt in range(MAX_ATTEMPTS):
        # Update last sleep time.
        _last_request = _sleep_time(_last_request)
        # Update this attempt's delay/backoff period.
        delay = min(2.0 ** attempt, MAX_BACKOFF)
        # Try to get the data from Jolpica F1 API and deal with the exceptions.
        try:
            r = _session.get(url, params=params, timeout=30)
        except RETRYABLE_EXCEPTIONS:
            pass
        else:
            # Jolpica answers with 200 on success; anything else is an error.
            if r.status_code == 200:
                try:
                    data = r.json()
                except ValueError:
                    pass
                else:
                    if valid(data):
                        if use_cache and cache_file is not None:
                            try:
                                _atomic_write_json(cache_file, data)
                            except OSError:
                                pass
                        return data
                    # any other unexpected 200 body: treat as a failed attempt
            elif r.status_code in RETRYABLE_STATUSES:
                retry_after = r.headers.get("Retry-After")
                if retry_after:
                    delay = max(delay, min(_retry_after_seconds(retry_after), MAX_BACKOFF))
            else:
                try:
                    detail = r.json().get("detail")
                except (ValueError, AttributeError):
                    detail = None
                if detail:
                    raise RuntimeError(f"Jolpica F1 API rejected the request: {detail}")
                r.raise_for_status()

        # If the attempt is not the last one, take a break.
        if attempt < MAX_ATTEMPTS - 1:
            time.sleep(delay)

    # If all attempts failed, log it on the terminal.
    raise RuntimeError(f"All {MAX_ATTEMPTS} attempts failed to retrieve the information from {url}.")
