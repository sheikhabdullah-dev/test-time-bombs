"""The test-time-bombs command."""

import argparse
import re
import sys
import time
from datetime import date

from . import __version__
from .cause import explain
from .clock import ClockError, build
from .report import as_json, as_markdown, as_svg, as_text
from .runner import RunError, Runner
from .scan import scan

UNITS = {"d": 1, "w": 7, "m": 30, "y": 365}


def period(text):
    match = re.fullmatch(r"([1-9]\d{0,4})([dwmy])", text)
    if not match:
        raise argparse.ArgumentTypeError(f"'{text}' is not a period like 90d, 26w, 6m or 2y")
    return int(match.group(1)) * UNITS[match.group(2)]


def day(text):
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{text}' is not a date like 2027-01-01") from None


def parser():
    make = argparse.ArgumentParser(
        prog="test-time-bombs",
        usage="test-time-bombs [options] -- <test command>",
        description="Find tests that pass today and will fail on a future date, and the date in the code that causes it.",
    )
    make.add_argument("--within", type=period, default=730, metavar="TIME", help="how far to look: 90d, 6m, 2y (default 2y)")
    make.add_argument("--at", type=day, action="append", metavar="DATE", help="check only this date; can be repeated")
    make.add_argument("--fail-within", type=period, metavar="TIME", help="exit with 1 only for tests that fail this soon")
    make.add_argument("--only-dates", action="store_true", help="skip the runs in other time zones and just after midnight")
    make.add_argument("--no-cause", action="store_true", help="do not look for the date that causes a failure")
    make.add_argument("--junit", metavar="FILE", help="JUnit XML report that the test command writes, for other runners")
    make.add_argument("--timeout", type=int, metavar="SECONDS", help="stop one run of the tests after this time")
    make.add_argument("--json", metavar="FILE", help="also write the result as JSON")
    make.add_argument("--markdown", metavar="FILE", help="also write the result as Markdown")
    make.add_argument("--svg", metavar="FILE", help="also draw a timeline")
    make.add_argument("--version", action="version", version=__version__)
    make.add_argument("command", nargs=argparse.REMAINDER, help=argparse.SUPPRESS)
    return make


def main(argv=None):
    make = parser()
    options = make.parse_args(argv)
    command = options.command[1:] if options.command[:1] == ["--"] else options.command
    if not command:
        make.error("give the test command after --, for example: test-time-bombs -- pytest")

    def say(text):
        print(f"  {text}", file=sys.stderr, flush=True)

    try:
        started = time.monotonic()
        runner = Runner(command, build(), junit=options.junit, timeout=options.timeout)
        report = scan(runner, options.within, options.at, not options.only_dates, say)
        if not options.no_cause:
            for number, bomb in enumerate(report.bombs, 1):
                say(f"finding the cause, {number} of {len(report.bombs)}")
                explain(runner, bomb)
        say(f"done: {runner.runs} runs in {time.monotonic() - started:.0f} seconds")
        outputs = ((options.json, as_json), (options.markdown, as_markdown), (options.svg, as_svg))
        for path, render in outputs:
            if path:
                with open(path, "w", encoding="utf-8") as target:
                    target.write(render(report))
    except (ClockError, RunError, OSError) as error:
        print(f"test-time-bombs: {error}", file=sys.stderr)
        return 2
    print(as_text(report))
    limit = options.fail_within
    return int(any(limit is None or bomb.offset <= limit for bomb in report.bombs))
