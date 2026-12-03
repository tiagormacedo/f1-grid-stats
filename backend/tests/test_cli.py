import csv
import sys

import pytest
from f1gridstats import cli
from hypothesis import given
from hypothesis import strategies as st


@pytest.mark.parametrize("value, expected", [
    ("=SUM(A1)", "'=SUM(A1)"), ("@cmd", "'@cmd"), ("+1+2", "'+1+2"),
    ("-cmd", "'-cmd"), ("-1.25", "-1.25"), (" +2e3%", " +2e3%"),
    ("plain", "plain"), ("", ""), ("  =x", "'  =x"),
    ("\tcmd", "'\tcmd"), ("+1.5e-3%", "+1.5e-3%"), ("-", "-"), ("+", "+"),
])
def test_csv_formula_injection_guard(value, expected):
    assert cli._csv_safe(value) == expected


@pytest.mark.parametrize("year, valid", [(1950, True), (2026, True), (1949, False), (2027, False)])
def test_year_bounds(year, valid, monkeypatch):
    monkeypatch.setattr(cli, "datetime", type("Date", (), {"now": staticmethod(lambda tz: type("Now", (), {"year": 2026})())}))
    if valid:
        assert cli._year(str(year)) == year
    else:
        with pytest.raises(cli.argparse.ArgumentTypeError):
            cli._year(str(year))


def test_main_renders_season_table_and_writes_csv(tmp_path, monkeypatch, capsys):
    output = tmp_path / "table.csv"
    monkeypatch.setattr(cli, "season_table", lambda year: (["Driver", "Points"], [["Ada Racer", "20"]]))
    monkeypatch.setattr(sys, "argv", ["f1gridstats", "2024", "--csv", str(output)])
    cli.main()
    stdout = capsys.readouterr().out
    assert "Ada Racer" in stdout and f"Data written to {output}" in stdout
    with output.open(encoding="utf-8-sig", newline="") as fh:
        assert list(csv.reader(fh)) == [["Driver", "Points"], ["Ada Racer", "20"]]


def test_main_standings_mode_renders_positions(monkeypatch, tmp_path, capsys):
    output = tmp_path / "standings.csv"
    monkeypatch.setattr(cli, "driver_standings", lambda year: [{"name": "Ada Racer", "points": 12.5}])
    monkeypatch.setattr(sys, "argv", ["f1gridstats", "2024", "--standings", "--csv", str(output)])
    cli.main()
    assert "Pos" in capsys.readouterr().out
    with output.open(encoding="utf-8-sig", newline="") as fh:
        assert list(csv.reader(fh)) == [["Pos", "Driver", "Points"], ["1", "Ada Racer", "12.5"]]


def test_main_reports_data_and_file_errors(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", ["f1gridstats", "2024"])
    monkeypatch.setattr(cli, "season_table", lambda _: (_ for _ in ()).throw(RuntimeError("offline")))
    with pytest.raises(SystemExit, match="error: offline"):
        cli.main()

    monkeypatch.setattr(cli, "season_table", lambda _: (["H"], [["V"]]))
    monkeypatch.setattr(sys, "argv", ["f1gridstats", "2024", "--csv", str(tmp_path / "missing" / "x.csv")])
    with pytest.raises(SystemExit, match="cannot write"):
        cli.main()


def test_standings_mode_reports_empty(monkeypatch):
    monkeypatch.setattr(cli, "driver_standings", lambda _: [])
    monkeypatch.setattr(sys, "argv", ["f1gridstats", "2024", "--standings"])
    with pytest.raises(SystemExit, match="No drivers"):
        cli.main()


def test_main_uses_default_csv_filename(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "season_table", lambda year: (["Driver"], [["Ada"]]))
    monkeypatch.setattr(sys, "argv", ["f1gridstats", "2024"])
    cli.main()
    assert (tmp_path / "f1gridstats_2024_table.csv").exists()


def test_main_applies_formula_guard_end_to_end(tmp_path, monkeypatch):
    output = tmp_path / "table.csv"
    monkeypatch.setattr(cli, "season_table", lambda year: (["Driver"], [["=SUM(A1)"]]))
    monkeypatch.setattr(sys, "argv", ["f1gridstats", "2024", "--csv", str(output)])
    cli.main()
    with output.open(encoding="utf-8-sig", newline="") as fh:
        assert list(csv.reader(fh)) == [["Driver"], ["'=SUM(A1)"]]


def test_year_rejects_non_integer():
    with pytest.raises(cli.argparse.ArgumentTypeError, match="invalid year"):
        cli._year("abc")   # pins the §5b fix (previously a bare ValueError)


def test_main_handles_empty_table(tmp_path, monkeypatch, capsys):
    output = tmp_path / "empty.csv"
    monkeypatch.setattr(cli, "season_table", lambda year: (["Driver", "Points"], []))
    monkeypatch.setattr(sys, "argv", ["f1gridstats", "2024", "--csv", str(output)])
    cli.main()   # requires the §5a widths guard (previously TypeError)
    with output.open(encoding="utf-8-sig", newline="") as fh:
        assert list(csv.reader(fh)) == [["Driver", "Points"]]


DANGEROUS = ("=", "@", "\t", "\r", "\n")

@given(st.text(alphabet=st.characters(blacklist_categories=("Cs",))))
def test_csv_safe_output_is_never_a_formula(text):
    out = cli._csv_safe(text)
    if out.startswith("'"):
        return                      # escaped by the guard
    stripped = out.lstrip()
    if not stripped:
        return
    assert stripped[0] not in DANGEROUS          # always escaped upstream
    if stripped[0] in ("+", "-"):
        tail = stripped[1:].lstrip()
        if tail:                                 # only survivable if numeric
            assert cli._NUM_RE.fullmatch(tail) is not None


NUMERIC = st.from_regex(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?%?", fullmatch=True)

@given(NUMERIC)
def test_numeric_looking_strings_pass_through_unescaped(text):
    assert cli._csv_safe(text) == text
