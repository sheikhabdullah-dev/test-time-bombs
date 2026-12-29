"""Prove which date in the code makes a test fail.

The test runs in a copy of the project on a day when it fails. If it passes again after a date in the
code is moved by the same number of days as the clock, that date is the cause.
"""

import os
import shutil
import tempfile
import time

from .clock import DAY
from .literals import apply, day_of, find_dates, find_years

SKIPPED = {".git", ".hg", ".tox", ".nox", ".mypy_cache", ".pytest_cache", ".ruff_cache", "__pycache__", "coverage"}
LINKED = {"node_modules", ".venv", "venv", "target", "build", "dist"}
MAX_BYTES = 300_000
MAX_LITERALS = 400


def explain(runner, bomb, max_runs=40):
    """Fill in bomb.causes, or bomb.note if no date in the test files explains it."""
    if not bomb.test.file or not os.path.isfile(os.path.join(runner.folder, bomb.test.file)):
        bomb.note = "the test report names no file, so its dates could not be checked"
        return
    with tempfile.TemporaryDirectory() as temp:
        copy = os.path.join(temp, "project")
        copy_project(runner.folder, copy)
        trial = _Trial(runner.in_folder(copy), bomb, max_runs)
        try:
            bomb.causes, bomb.note = trial.search()
        finally:
            runner.runs += trial.runner.runs


def copy_project(source, target):
    """Copy a project, with links to the large folders that hold no tests."""
    os.makedirs(target)
    for entry in os.scandir(source):
        path = os.path.join(target, entry.name)
        if entry.name in SKIPPED:
            continue
        if entry.name in LINKED or entry.is_symlink():
            os.symlink(os.path.realpath(entry.path), path)
        elif entry.is_dir():
            shutil.copytree(
                entry.path, path, symlinks=True,
                ignore=lambda folder, names: [n for n in names if n in SKIPPED or n == "node_modules"],
            )
            for folder, names, _ in os.walk(entry.path):
                if "node_modules" in names:
                    inside = os.path.join(folder, "node_modules")
                    os.symlink(inside, os.path.join(target, os.path.relpath(inside, source)))
                names[:] = [n for n in names if n not in SKIPPED and n != "node_modules"]
        elif entry.is_file():
            shutil.copy2(entry.path, path)


class _Trial:
    def __init__(self, runner, bomb, max_runs):
        self.runner = runner
        self.bomb = bomb
        self.max_runs = max_runs

    def search(self):
        # A whole number of weeks keeps every weekday the same.
        weeks = -(-(self.bomb.offset + 1) // 7) * 7
        this_year = day_of(time.time()).year
        years = self.bomb.day.year - this_year or 1
        year_days = self._days_to_same_date(years)
        for files in self._file_sets():
            for days, find, amount in ((weeks, find_dates, weeks), (year_days, find_years, years)):
                literals = []
                for file in files:
                    text = self._text(file)
                    if text:
                        literals += find(file, text, amount)
                if not literals or len(literals) > MAX_LITERALS:
                    continue
                if self._passes([], days) is not False or not self._passes(literals, days):
                    continue
                return self._smallest(literals, days), ""
        return [], "no date in the test files explains it: look at the code under test, or at certificates and data files"

    @staticmethod
    def _days_to_same_date(years):
        today = day_of(time.time())
        try:
            return (today.replace(year=today.year + years) - today).days
        except ValueError:
            return (today.replace(year=today.year + years, day=28) - today).days

    def _file_sets(self):
        """Yield the test file alone, then with the shared files and data around it."""
        own = self.bomb.test.file
        yield [own]
        near, folder = [], os.path.dirname(own)
        for base, folders, names in os.walk(os.path.join(self.runner.folder, folder)):
            folders[:] = [n for n in folders if n not in SKIPPED | LINKED]
            near += [os.path.relpath(os.path.join(base, name), self.runner.folder) for name in sorted(names)]
        while folder:
            folder = os.path.dirname(folder)
            shared = os.path.join(folder, "conftest.py")
            if os.path.isfile(os.path.join(self.runner.folder, shared)):
                near.append(shared)
        if set(near) - {own}:
            yield [own, *(name for name in dict.fromkeys(near) if name != own)]

    def _text(self, file):
        path = os.path.join(self.runner.folder, file)
        if os.path.islink(path) or os.path.getsize(path) > MAX_BYTES:
            return ""
        try:
            with open(path, encoding="utf-8", newline="") as source:
                return source.read()
        except UnicodeDecodeError:
            return ""

    def _passes(self, literals, days):
        """Run the test `days` ahead with these dates moved. Return None if there is no result."""
        if self.runner.runs >= self.max_runs:
            return None
        texts = {file: self._text(file) for file in {item.file for item in literals}}
        try:
            for file, text in texts.items():
                self._write(file, apply(text, [item for item in literals if item.file == file]))
            result = self.runner.run(days * DAY, files=[self.bomb.test.file])
        finally:
            for file, text in texts.items():
                self._write(file, text)
        if self.bomb.test in result.failed:
            return False
        # A file that does not load reports its own failure and none for the test.
        return True if self.bomb.test in result.passed or not result.failed else None

    def _write(self, file, text):
        with open(os.path.join(self.runner.folder, file), "w", encoding="utf-8", newline="") as target:
            target.write(text)

    def _smallest(self, literals, days):
        """Return a smallest set of dates that has to move, by leaving out as many as possible."""
        line = self.bomb.failure.line
        own = self.bomb.test.file
        nearest = sorted(literals, key=lambda item: (item.file != own, abs(item.line - line)))
        for item in nearest[:5]:
            if self._passes([item], days):
                return [item]
        parts = 2
        while len(literals) > 1:
            size = -(-len(literals) // parts)
            chunks = [literals[i : i + size] for i in range(0, len(literals), size)]
            for chunk in chunks:
                rest = [item for item in literals if item not in chunk]
                if self._passes(rest, days):
                    literals, parts = rest, max(parts - 1, 2)
                    break
            else:
                if size == 1:
                    break
                parts = min(parts * 2, len(literals))
        return literals
