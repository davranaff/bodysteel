"""Report periods: whole UTC days, `from` inclusive and `to` exclusive (SAVDOQ's contract)."""
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone


PRESETS = (7, 30, 90)
DEFAULT_DAYS = 30


@dataclass(frozen=True)
class Period:
    days: int
    start: datetime
    end: datetime

    @property
    def params(self):
        return {'from': _iso(self.start), 'to': _iso(self.end)}

    @property
    def key(self):
        return f'{self.start:%Y%m%d}-{self.end:%Y%m%d}'

    @property
    def last_day(self):
        return (self.end - timedelta(days=1)).date()


def period_for(raw_days, now=None):
    """The last `days` UTC days up to and including today; unknown values fall back to 30."""
    try:
        days = int(raw_days)
    except (TypeError, ValueError):
        days = DEFAULT_DAYS
    if days not in PRESETS:
        days = DEFAULT_DAYS
    now = now or datetime.now(timezone.utc)
    end = datetime.combine(now.astimezone(timezone.utc).date() + timedelta(days=1), time(0), timezone.utc)
    return Period(days=days, start=end - timedelta(days=days), end=end)


def _iso(value):
    return value.strftime('%Y-%m-%dT%H:%M:%SZ')
