"""Dates de publication, périodes couvertes et rattrapage des éditions."""
from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable

if __package__:
    from .providers import PipelineError
    from .watchtower_config import FIRST_MONTHLY, FIRST_WEEKLY, FIRST_YEARLY, TZ
else:
    from providers import PipelineError
    from watchtower_config import FIRST_MONTHLY, FIRST_WEEKLY, FIRST_YEARLY, TZ

MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]
ISO_DAY = re.compile(r"(\d{4})[-/](\d{2})[-/](\d{2})")


def today_paris() -> dt.date:
    return dt.datetime.now(TZ).date()


def now_paris() -> str:
    return dt.datetime.now(TZ).strftime("%d/%m %H:%M:%S")


def fr_date(d: dt.date, year: bool = True) -> str:
    day = "1er" if d.day == 1 else str(d.day)
    return f"{day} {MOIS[d.month - 1]}" + (f" {d.year}" if year else "")


def fr_range(start: dt.date, end: dt.date) -> str:
    if start.year == end.year and start.month == end.month:
        return f"du {'1er' if start.day == 1 else start.day} au {fr_date(end)}"
    if start.year == end.year:
        return f"du {fr_date(start, year=False)} au {fr_date(end)}"
    return f"du {fr_date(start)} au {fr_date(end)}"


def monday_of(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


def parse_day(value: str) -> dt.date | None:
    value = (value or "").strip()
    try:  # horodatage avec fuseau : jour à Paris
        stamp = dt.datetime.fromisoformat(value)
        if stamp.tzinfo:
            return stamp.astimezone(TZ).date()
    except ValueError:
        pass
    m = ISO_DAY.search(value)
    try:
        if m:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", value)  # JJ/MM/AAAA
        if m:
            return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None
    return None


def default_publication(kind: str, today: dt.date) -> dt.date:
    if kind == "weekly":
        return monday_of(today)
    if kind == "monthly":
        return today.replace(day=1)
    year = today.year if today >= dt.date(today.year, 12, 20) else today.year - 1
    return dt.date(year, 12, 20)


def due_dates(today: dt.date) -> list[tuple[str, dt.date]]:
    """Rattraper la semaine en cours, le mois jusqu'au 7 et l'année jusqu'au 31/12."""
    due = []
    weekly = monday_of(today)
    if weekly >= FIRST_WEEKLY:
        due.append(("weekly", weekly))
    monthly = today.replace(day=1)
    if monthly >= FIRST_MONTHLY and today.day <= 7:
        due.append(("monthly", monthly))
    if today.month == 12 and today.day >= 20 and today.year >= FIRST_YEARLY:
        due.append(("yearly", dt.date(today.year, 12, 20)))
    return due


# L'appelant lit uniquement la dernière rétrospective publiée à la date limite.
PreviousYear = Callable[[dt.date], tuple[str, dict] | None]


def yearly_start(published: dt.date, previous_year: PreviousYear) -> dt.date:
    if published.year <= FIRST_YEARLY:
        return dt.date(published.year, 1, 1)
    previous = previous_year(published - dt.timedelta(days=1))
    if previous is None:
        return dt.date(published.year - 1, 12, 20)
    date, meta = previous
    previous_day = parse_day(date)
    end = parse_day(meta.get("period_end", ""))
    if (meta.get("type") != "yearly" or meta.get("published") != date or not previous_day
            or not end or end.isoformat() != meta["period_end"] or end >= previous_day):
        raise PipelineError("fin de rétrospective précédente invalide")
    return end + dt.timedelta(days=1)


def period(kind: str, published: dt.date, previous_year: PreviousYear) -> tuple[dt.date, dt.date]:
    if kind == "weekly":
        if published.weekday() != 0:
            raise PipelineError(f"un hebdo se publie un lundi, pas le {published}")
        return published - dt.timedelta(days=7), published - dt.timedelta(days=1)
    if kind == "monthly":
        if published.day != 1:
            raise PipelineError(f"un mensuel se publie le 1er, pas le {published}")
        end = published - dt.timedelta(days=1)
        return end.replace(day=1), end
    if kind == "yearly":
        if (published.month, published.day) != (12, 20):
            raise PipelineError(f"la rétrospective se publie le 20/12, pas le {published}")
        return yearly_start(published, previous_year), dt.date(published.year, 12, 19)
    raise PipelineError(f"type inconnu : {kind}")


def uncovered_ranges(start: dt.date, end: dt.date, covered: list[tuple[dt.date, dt.date]]) -> list[tuple[dt.date, dt.date]]:
    ranges, day, current = [], start, None
    while day <= end:
        if any(s <= day <= e for s, e in covered):
            if current:
                ranges.append(current)
                current = None
        else:
            current = (current[0], day) if current else (day, day)
        day += dt.timedelta(days=1)
    if current:
        ranges.append(current)
    return ranges
