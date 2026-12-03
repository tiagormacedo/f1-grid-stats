import json
import re
from datetime import datetime, timezone

import pytest
import requests
from f1gridstats import client


def payload():
    return {"MRData": {"RaceTable": {"Races": []}}}


class Response:

    def __init__(self, body=None, status=200, headers=None):
        self.body = body
        self.status_code = status
        self.headers = headers or {}

    def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body

    def raise_for_status(self):
        raise requests.HTTPError(f"status {self.status_code}")


def test_cache_hit_skips_request(tmp_path, monkeypatch):
    monkeypatch.setattr(client, "CACHE_DIR", tmp_path)
    params = {"limit": 10}
    (tmp_path / f"{client._cache_key('2020/results.json', params)}.json").write_text(json.dumps(payload()))
    monkeypatch.setattr(client._session, "get", lambda *a, **k: pytest.fail("network call"))
    assert client.ergast_get("2020/results.json", params) == payload()


def test_cache_key_is_stable_filename_safe_and_order_insensitive():
    k = client._cache_key("2020/results.json", {"limit": 2, "offset": 100})
    assert re.fullmatch(r"2020_results_json-[0-9a-f]{16}", k)
    assert k == client._cache_key("2020/results.json", {"offset": 100, "limit": 2})
    assert k != client._cache_key("2021/results.json", {"limit": 2, "offset": 100})
    assert k != client._cache_key("2020/results.json", {"limit": 2, "offset": 101})
    assert "/" not in k


def test_cache_miss_fetches_and_atomically_caches(tmp_path, monkeypatch):
    monkeypatch.setattr(client, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(client, "_sleep_time", lambda last=0: 1)
    monkeypatch.setattr(client.time, "sleep", lambda *_: None)
    calls = []
    monkeypatch.setattr(client._session, "get", lambda url, **kw: calls.append((url, kw)) or Response(payload()))
    assert client.ergast_get("/2020/results.json", {"limit": 2}) == payload()
    assert calls[0][0] == f"{client.BASE_URL}/2020/results.json"
    assert calls[0][1] == {"params": {"limit": 2}, "timeout": 30}
    expected_file = tmp_path / f"{client._cache_key('/2020/results.json', {'limit': 2})}.json"
    assert json.loads(expected_file.read_text(encoding="utf-8")) == payload()
    assert not list(tmp_path.glob("*.tmp"))


def test_corrupt_cache_is_refetched(tmp_path, monkeypatch):
    monkeypatch.setattr(client, "CACHE_DIR", tmp_path)
    corrupt = tmp_path / f"{client._cache_key('2020/results.json', {'limit': 2})}.json"
    corrupt.write_text("{")
    monkeypatch.setattr(client, "_sleep_time", lambda last=0: 1)
    monkeypatch.setattr(client.time, "sleep", lambda *_: None)
    monkeypatch.setattr(client._session, "get", lambda *a, **k: Response(payload()))
    assert client.ergast_get("2020/results.json", {"limit": 2}) == payload()
    assert json.loads(corrupt.read_text(encoding="utf-8")) == payload()


@pytest.mark.parametrize("status", [408, 429, 500, 502, 503, 504])
def test_retryable_http_statuses_are_retried(status, monkeypatch):
    monkeypatch.setattr(client, "_sleep_time", lambda last=0: 1)
    monkeypatch.setattr(client.time, "sleep", lambda *_: None)
    responses = iter([Response({}, status=status), Response(payload())])
    monkeypatch.setattr(client._session, "get", lambda *a, **k: next(responses))
    assert client.ergast_get("2020.json", use_cache=False) == payload()


def test_network_exception_is_retried(monkeypatch):
    monkeypatch.setattr(client, "_sleep_time", lambda last=0: 1)
    monkeypatch.setattr(client.time, "sleep", lambda *_: None)
    outcomes = iter([requests.Timeout(), Response(payload())])

    def get(*args, **kwargs):
        result = next(outcomes)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(client._session, "get", get)
    assert client.ergast_get("2020.json", use_cache=False) == payload()


def test_exhausted_retries_raise_runtime_error(monkeypatch):
    monkeypatch.setattr(client, "_sleep_time", lambda last=0: 1)
    monkeypatch.setattr(client.time, "sleep", lambda *_: None)
    monkeypatch.setattr(client._session, "get", lambda *a, **k: Response({}))
    with pytest.raises(RuntimeError, match="All 3 attempts failed"):
        client.ergast_get("2020.json", use_cache=False)


def test_non_retryable_api_error_surfaces_detail(monkeypatch):
    monkeypatch.setattr(client, "_sleep_time", lambda last=0: 1)
    monkeypatch.setattr(client._session, "get", lambda *a, **k: Response({"detail": "bad request"}, 400))
    with pytest.raises(RuntimeError, match="bad request"):
        client.ergast_get("2020.json", use_cache=False)


@pytest.mark.parametrize("value, expected", [("3", 3.0), ("1.5", 1.5), ("0", 0.0), ("bad", 0.0), ("", 0.0)])
def test_retry_after_delay(value, expected):
    assert client._retry_after_seconds(value) == expected

def test_retry_after_http_date(monkeypatch):
    frozen_now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(client, "datetime",
                        type("Date", (), {"now": staticmethod(lambda tz: frozen_now)}))
    assert client._retry_after_seconds("Fri, 02 Jan 2026 00:00:00 GMT") == 24 * 3600.0
    assert client._retry_after_seconds("Thu, 01 Jan 2026 00:00:00 GMT") == 0.0

def test_retry_after_header_is_honored_and_clamped(monkeypatch):
    monkeypatch.setattr(client, "_sleep_time", lambda last=0: 1)
    sleeps = []
    monkeypatch.setattr(client.time, "sleep", sleeps.append)

    responses = iter([Response({}, status=429, headers={"Retry-After": "7"}),
                      Response(payload())])
    monkeypatch.setattr(client._session, "get", lambda *a, **k: next(responses))
    assert client.ergast_get("2020.json", use_cache=False) == payload()
    assert 7 in sleeps

    responses = iter([Response({}, status=503, headers={"Retry-After": "3600"}),
                      Response(payload())])
    monkeypatch.setattr(client._session, "get", lambda *a, **k: next(responses))
    assert client.ergast_get("2020.json", use_cache=False) == payload()
    assert client.MAX_BACKOFF in sleeps


def test_valid_race_table_rejects_malformed_payloads():
    assert client._valid_race_table(payload())
    for value in (None, [], {}, {"MRData": []}, {"MRData": {"RaceTable": []}}):
        assert not client._valid_race_table(value)


def test_invalid_json_body_is_retried(monkeypatch):
    monkeypatch.setattr(client, "_sleep_time", lambda last=0: 1)
    monkeypatch.setattr(client.time, "sleep", lambda *_: None)
    responses = iter([Response(ValueError("invalid JSON")), Response(payload())])
    monkeypatch.setattr(client._session, "get", lambda *a, **k: next(responses))
    assert client.ergast_get("2020.json", use_cache=False) == payload()


def test_non_retryable_status_without_detail_raises_http_error(monkeypatch):
    monkeypatch.setattr(client, "_sleep_time", lambda last=0: 1)
    monkeypatch.setattr(client.time, "sleep", lambda *_: None)
    monkeypatch.setattr(client._session, "get", lambda *a, **k: Response({}, 404))
    with pytest.raises(requests.HTTPError):
        client.ergast_get("2020.json", use_cache=False)


def test_custom_validator_gates_the_response(monkeypatch):
    monkeypatch.setattr(client, "_sleep_time", lambda last=0: 1)
    monkeypatch.setattr(client.time, "sleep", lambda *_: None)
    monkeypatch.setattr(client._session, "get", lambda *a, **k: Response(payload()))
    strict = lambda p: client._valid_race_table(p) and p["MRData"]["RaceTable"]["Races"]
    with pytest.raises(RuntimeError, match="All 3 attempts failed"):
        client.ergast_get("2020.json", use_cache=False, valid=strict)


def test_use_cache_false_never_touches_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(client, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(client, "_sleep_time", lambda last=0: 1)
    monkeypatch.setattr(client.time, "sleep", lambda *_: None)
    monkeypatch.setattr(client._session, "get", lambda *a, **k: Response(payload()))
    assert client.ergast_get("2020.json", {"limit": 2}, use_cache=False) == payload()
    assert list(tmp_path.iterdir()) == []


def test_atomic_write_json_success(tmp_path):
    target = tmp_path / "x.json"
    client._atomic_write_json(target, {"a": 1})
    assert json.loads(target.read_text(encoding="utf-8")) == {"a": 1}
    assert not list(tmp_path.glob("*.tmp"))


def test_atomic_write_json_failure_leaves_no_debris(monkeypatch, tmp_path):
    target = tmp_path / "x.json"
    monkeypatch.setattr(client.json, "dump",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("dump failed")))
    with pytest.raises(RuntimeError, match="dump failed"):
        client._atomic_write_json(target, {"a": 1})
    assert not target.exists()
    assert not list(tmp_path.glob("*.tmp"))
