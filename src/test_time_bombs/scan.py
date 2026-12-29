"""Run the tests at later dates and find the first day each one fails."""

import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import pairwise

from .clock import DAY
from .literals import day_of
from .runner import Failure, RunError, Test

ZONES = (("Pacific/Kiritimati", "UTC+14"), ("Pacific/Pago_Pago", "UTC-11"))


@dataclass
class Bomb:
    test: Test
    failure: Failure
    offset: int  # move the clock by this many days to see it fail
    day: date  # the first day it fails
    works_again: date | None = None
    causes: list = field(default_factory=list)
    note: str = ""


@dataclass
class ClockFailure:
    test: Test
    failure: Failure
    clock: str


@dataclass
class Report:
    today: date
    until: date
    checked: list
    passing: int
    broken_today: dict
    bombs: list
    clocks: list
    flaky: list


def _month_end(day):
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def _next_leap_day(day):
    year = day.year
    while True:
        if year % 4 == 0 and (year % 100 or year % 400 == 0) and date(year, 2, 29) > day:
            return date(year, 2, 29)
        year += 1


def days_to_check(today, days):
    """Return the days ahead worth a run: the usual breaking points inside the next `days` days."""
    chosen = {1, 7, 31, 92, 183, 365, days}
    end = _month_end(today)
    while end.day != 31 or end <= today:
        end = _month_end(end + timedelta(days=1))
    for day in (end, date(today.year + 1, 1, 1), _next_leap_day(today)):
        chosen.add((day - today).days)
    chosen.update(range(730, days, 365))
    return sorted(day for day in chosen if 0 < day <= days)


def scan(runner, days=730, dates=None, zones=True, say=lambda text: None):
    """Run every check and return a Report."""
    today = day_of(time.time())
    offsets = sorted((day - today).days for day in dates) if dates else days_to_check(today, days)
    if offsets[0] <= 0:
        raise RunError("every date to check has to be after today")

    say("today")
    base = runner.run()
    if not base.passed:
        reason = next(iter(base.failed.values())).message if base.failed else "no tests ran"
        raise RunError(f"no test passes today, so there is nothing to compare with: {reason}")

    state = _Search(runner, base, today)
    previous = {}
    results = {0: base}
    for offset in offsets:
        say(f"{today + timedelta(days=offset):%d %b %Y}")
        results[offset] = runner.run(offset * DAY)
    order = [0, *offsets]
    for before, offset in pairwise(order):
        for test in state.new(results[offset]):
            previous.setdefault(test, (before, offset))

    groups = {}
    for test, window in previous.items():
        groups.setdefault(window, set()).add(test)
    bombs, flaky = [], []
    for (good, bad), tests in sorted(groups.items()):
        say(f"finding the first day for {len(tests)} test{'s' * (len(tests) > 1)}")
        for offset, found in state.first_days(good, bad, tests).items():
            sure, unsure = state.confirm(offset, found)
            early = state.day_before(offset, sure)
            flaky += unsure
            next_day = runner.run((offset + 1) * DAY, files=state.files(sure)).passed if sure else set()
            for test, failure in sure.items():
                later = [o for o in offsets if o > offset and test in results[o].passed]
                if test in next_day:
                    later = [offset + 1]
                again = today + timedelta(days=later[0]) if later else None
                first = today + timedelta(days=offset - (test in early))
                bombs.append(Bomb(test, failure, offset, first, again))

    odd = []
    if zones and not dates:
        for zone, label in ZONES:
            say(f"time zone {label}")
            odd += [ClockFailure(*item, f"{label} ({zone})") for item in state.new(runner.run(zone=zone)).items()]
        say("just after midnight")
        run = runner.run(DAY - int(time.time()) % DAY + 60)
        tomorrow = results[offsets[0]].failed
        odd += [ClockFailure(*item, "00:01 UTC") for item in state.new(run).items() if item[0] not in tomorrow]
        if odd:
            again = runner.run(files=state.files({item.test for item in odd}))
            odd = [item for item in odd if item.test not in again.failed]

    bombs.sort(key=lambda bomb: (bomb.day, str(bomb.test)))
    until = today + timedelta(days=offsets[-1])
    checked = [today + timedelta(days=offset) for offset in offsets]
    return Report(today, until, checked, len(base.passed), base.failed, bombs, odd, sorted(set(flaky), key=str))


class _Search:
    def __init__(self, runner, base, today):
        self.runner = runner
        self.base = base
        self.today = today

    def new(self, run):
        """Return the failures of a run that are not there today."""
        return {test: failure for test, failure in run.failed.items() if test not in self.base.failed}

    @staticmethod
    def files(tests):
        """Return the files to run for these tests, or none to run everything."""
        files = {test.file for test in tests}
        return () if "" in files else files

    def first_days(self, good, bad, tests):
        """Return {day: tests} with the first failing day of each test, between a good and a bad day."""
        if bad - good <= 1:
            return {bad: set(tests)}
        middle = (good + bad) // 2
        failed = set(self.new(self.runner.run(middle * DAY, files=self.files(tests)))) & set(tests)
        found = {}
        for low, high, part in ((good, middle, failed), (middle, bad, set(tests) - failed)):
            if part:
                for day, names in self.first_days(low, high, part).items():
                    found.setdefault(day, set()).update(names)
        return found

    def confirm(self, offset, tests):
        """Run the tests once more on both days. Return sure failures, and tests that give mixed results."""
        files = self.files(tests)
        there = self.runner.run(offset * DAY, files=files).failed
        alone = self.runner.run(files=files)
        here = alone.failed
        if files and here and not set(tests) & (alone.passed | set(here)):
            raise RunError(f"cannot run a test file on its own: {next(iter(here.values())).message}")
        sure = {test: there[test] for test in tests if test in there and test not in here}
        return sure, [test for test in tests if test not in sure]

    def day_before(self, offset, tests):
        """Return the tests that already fail late on the day before, in UTC."""
        if not tests:
            return set()
        midnight = offset * DAY - int(time.time()) % DAY
        files = self.files(tests)
        if not set(tests) & set(self.runner.run(midnight + 5, files=files).failed):
            return set()
        midnight = offset * DAY - int(time.time()) % DAY
        return set(tests) & set(self.runner.run(midnight - 600, files=files).failed)
