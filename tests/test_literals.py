import pytest

from test_time_bombs.literals import apply, find_dates, find_years


@pytest.mark.parametrize(
    "file, before, after",
    [
        ("a.py", "'2027-01-31'", "'2027-02-07'"),
        ("a.py", "'2027/01/31 10:00'", "'2027/02/07 10:00'"),
        ("a.py", "2027-12-31T23:59:59Z", "2028-01-07T23:59:59Z"),
        ("a.py", "'20270131T120000Z'", "'20270207T120000Z'"),
        ("a.py", "'Sun, 31 Jan 2027 10:00:00 GMT'", "'Sun, 07 Feb 2027 10:00:00 GMT'"),
        ("a.ts", "expires=18-Apr-2027 21:06:29", "expires=25-Apr-2027 21:06:29"),
        ("a.py", "3 March 2027", "10 March 2027"),
        ("a.py", "date(2027, 1, 31)", "date(2027, 2, 7)"),
        ("a.py", "datetime.datetime(2027, 1, 31, 8, 0)", "datetime.datetime(2027, 2, 7, 8, 0)"),
        ("a.ts", "new Date(2027, 0, 31)", "new Date(2027, 1, 7)"),
        ("a.ts", "Date.UTC(2027, 11, 31, 1)", "Date.UTC(2028, 0, 7, 1)"),
        ("a.py", "exp = 1800000000", "exp = 1800604800"),
        ("a.js", "exp = 1800000000123", "exp = 1800604800123"),
    ],
)
def test_moves_a_date_by_seven_days(file, before, after):
    assert apply(before, find_dates(file, before, 7)) == after


@pytest.mark.parametrize(
    "text",
    ["2027-13-01", "2027-02-30", "version 1.2027-01-01", "id 120270131", "0.1800000000", "31 Foo 2027", "size(2027, 40, 1)"],
)
def test_leaves_other_numbers_alone(text):
    assert find_dates("a.py", text, 7) == []


def test_reports_the_line_and_the_text():
    first, second = find_dates("a.py", "x = 1\ny = '2027-01-01'\n\nz = date(2028, 2, 29)\n", 7)
    assert (first.line, first.text) == (2, "2027-01-01")
    assert (second.line, second.text) == (4, "date(2028, 2, 29)")


def test_moves_only_the_chosen_dates():
    text = "a='2027-01-01' b='2027-01-02'"
    assert apply(text, find_dates("a.py", text, 7)[1:]) == "a='2027-01-01' b='2027-01-09'"


def test_moves_bare_years():
    text = "season=2026, id=x2026, day='2026-01-01', v2026.1"
    assert apply(text, find_years("a.py", text, 1)) == "season=2027, id=x2026, day='2026-01-01', v2026.1"
