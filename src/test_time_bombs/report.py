"""Show a Report as text, Markdown, JSON or a picture."""

import json
from html import escape


def _date(day):
    return f"{day.day} {day:%b %Y}"


def _plural(count, word):
    return f"{count} {word}{'' if count == 1 else 's'}"


def _when(bomb):
    if bomb.works_again and (bomb.works_again - bomb.day).days == 1:
        return f"on {_date(bomb.day)}, passes again the next day"
    if bomb.works_again:
        return f"from {_date(bomb.day)}, passes again by {_date(bomb.works_again)}"
    return f"from {_date(bomb.day)}"


def _sentence(text):
    return text[0].upper() + text[1:]


def _causes(bomb):
    return [f"{item.file}:{item.line}: {item.text}" for item in bomb.causes]


def summary(report):
    if report.bombs:
        soonest = report.bombs[0]
        head = f"{_plural(len(report.bombs), 'test')} will start to fail, the first on {_date(soonest.day)}"
    else:
        head = f"no test starts to fail before {_date(report.until)}"
    return f"{head} ({_plural(report.passing, 'test')} checked, {_plural(len(report.checked), 'date')})"


def as_text(report):
    lines = []
    for bomb in report.bombs:
        lines += [f"{_when(bomb)}  (in {_plural(bomb.offset, 'day')})", f"  {bomb.test}"]
        if bomb.failure.message:
            lines.append(f"  {bomb.failure.message}")
        for number, cause in enumerate(_causes(bomb)):
            lines.append(f"  {'cause:' if not number else '      '} {cause}")
        if bomb.note:
            lines.append(f"  note: {bomb.note}")
        lines.append("")
    if report.clocks:
        lines.append("Passes now, but fails at another time of day or in another time zone:")
        for item in report.clocks:
            lines += [f"  {item.clock}  {item.test}", f"    {item.failure.message}"]
        lines.append("")
    if report.flaky:
        lines.append("Mixed results on the same date, so not counted:")
        lines += [f"  {test}" for test in report.flaky] + [""]
    if report.broken_today:
        lines += [f"{_plural(len(report.broken_today), 'test')} already failing today, left out", ""]
    lines.append(summary(report))
    return "\n".join(lines)


def _cell(text):
    return escape(text, quote=False).replace("|", "\\|")


def _code(text):
    return "`" + text.replace("`", "'").replace("|", "\\|") + "`"


def as_markdown(report):
    lines = ["## Test time bombs", "", _sentence(summary(report)) + ".", ""]
    if report.bombs:
        lines += ["| Fails | Test | Cause |", "| --- | --- | --- |"]
        for bomb in report.bombs:
            cause = "<br>".join(_code(item) for item in _causes(bomb)) or _cell(bomb.failure.message)
            lines.append(f"| {_when(bomb)} | {_code(str(bomb.test))} | {cause} |")
        lines.append("")
    if report.clocks:
        lines += ["| Passes now, fails at | Test | Message |", "| --- | --- | --- |"]
        lines += [
            f"| {item.clock} | {_code(str(item.test))} | {_cell(item.failure.message)} |" for item in report.clocks
        ]
        lines.append("")
    if report.flaky:
        lines += [f"Mixed results on the same date, not counted: {len(report.flaky)}.", ""]
    if report.broken_today:
        lines += [f"Already failing today, left out: {len(report.broken_today)}.", ""]
    return "\n".join(lines)


def as_json(report):
    def test(item):
        return {"file": item.file, "name": item.name}

    return json.dumps(
        {
            "today": report.today.isoformat(),
            "checked": [day.isoformat() for day in report.checked],
            "tests_passing_today": report.passing,
            "tests_failing_today": [test(item) for item in report.broken_today],
            "time_bombs": [
                {
                    **test(bomb.test),
                    "fails_from": bomb.day.isoformat(),
                    "days_left": bomb.offset,
                    "passes_again_by": bomb.works_again and bomb.works_again.isoformat(),
                    "message": bomb.failure.message,
                    "causes": [{"file": c.file, "line": c.line, "date": c.text} for c in bomb.causes],
                }
                for bomb in report.bombs
            ],
            "other_clocks": [
                {**test(item.test), "clock": item.clock, "message": item.failure.message} for item in report.clocks
            ],
            "flaky": [test(item) for item in report.flaky],
        },
        indent=2,
    )


def as_svg(report, rows=20):
    """Draw one line per test: green while it passes, red from the day it fails."""
    width, left, right, top, step = 960, 24, 24, 92, 46
    bombs = report.bombs[:rows]
    span = (report.until - report.today).days
    height = top + step * max(len(bombs), 1) + 40

    def x(day):
        return left + (width - left - right) * (day - report.today).days / span

    out = [
        (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}"'
        ' font-family="ui-sans-serif, system-ui, sans-serif" font-size="13">'),
        f'<rect width="{width}" height="{height}" rx="10" fill="#0f172a"/>',
        (f'<text x="{left}" y="34" fill="#f8fafc" font-size="18" font-weight="600">'
        f"{escape(_sentence(summary(report).split(' (')[0]))}</text>"),
        f'<text x="{left}" y="58" fill="#94a3b8">today, {_date(report.today)}</text>',
        f'<text x="{width - right}" y="58" fill="#94a3b8" text-anchor="end">{_date(report.until)}</text>',
    ]
    for day in report.checked:
        out.append(f'<path d="M{x(day):.1f} 68V{height - 28}" stroke="#334155" stroke-dasharray="2 4"/>')
    for number, bomb in enumerate(bombs):
        y = top + number * step
        start, end = x(bomb.day), x(bomb.works_again) if bomb.works_again else width - right
        name = bomb.test.name if len(bomb.test.name) <= 70 else bomb.test.name[:69] + "…"
        cause = f" · {bomb.causes[0].text} in {bomb.causes[0].file}:{bomb.causes[0].line}" if bomb.causes else ""
        out += [
            f'<text x="{left}" y="{y}" fill="#e2e8f0">{escape(name)}</text>',
            (f'<text x="{width - right}" y="{y}" fill="#fca5a5" text-anchor="end">'
            f"{escape((_date(bomb.day) + cause)[:80])}</text>"),
            f'<rect x="{left}" y="{y + 8}" width="{width - left - right}" height="10" rx="3" fill="#22c55e"/>',
            f'<rect x="{start:.1f}" y="{y + 8}" width="{max(end - start, 3):.1f}" height="10" rx="3" fill="#ef4444"/>',
        ]
    hidden = len(report.bombs) - len(bombs)
    foot = "green: passes · red: fails · dotted: dates checked" + (f" · {hidden} more not shown" if hidden else "")
    out += [f'<text x="{left}" y="{height - 12}" fill="#94a3b8" font-size="12">{foot}</text>', "</svg>"]
    return "\n".join(out) + "\n"
