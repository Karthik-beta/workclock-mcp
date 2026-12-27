# SPDX-FileCopyrightText: 2026 Karthik P
# SPDX-License-Identifier: MIT

"""MCP server that computes business time with workclock, over stdio."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from importlib.metadata import version
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import workclock
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, StrictInt

_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_MAX_SECONDS = 3_600_000_000  # one million hours
_INSTANT_HELP = (
    "supply an ISO 8601 date and time with a UTC offset "
    "(2026-01-05T09:00:00+05:30 or ...Z) or a zone name "
    "(2026-01-05T09:00:00[Europe/London])"
)

_Day = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_Time = Annotated[str, Field(pattern=r"^\d\d:\d\d(:\d\d(\.\d{1,6})?)?$")]
_Date = Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\d$")]
_Instant = Annotated[
    str,
    Field(
        max_length=100,
        description="ISO 8601 with offset, or with [Zone/Name] appended",
    ),
]


class Break(BaseModel):
    """Time off inside working hours. It applies every day."""

    model_config = ConfigDict(extra="forbid")

    start: _Time
    end: _Time


class Schedule(BaseModel):
    """Weekly working hours: one shift on each of the days listed."""

    model_config = ConfigDict(extra="forbid")

    zone: str = Field(max_length=64, description="IANA name, such as Europe/London")
    start: _Time = Field(description="Shift start, HH:MM")
    end: _Time = Field(description="Shift end; at or before start means next day")
    days: list[_Day] = Field(
        default=["mon", "tue", "wed", "thu", "fri"],
        min_length=1,
        max_length=7,
        description="Days on which a shift starts",
    )
    breaks: list[Break] = Field(default=[], max_length=16)
    holidays: list[_Date] = Field(
        default=[], max_length=1000, description="YYYY-MM-DD dates not worked"
    )


@dataclass
class Duration:
    """A length of working time."""

    duration: str
    seconds: float


@dataclass
class Instant:
    """An instant in the schedule's zone."""

    at: str


@dataclass
class Status:
    """Whether the schedule is open, and when that next changes."""

    at: str
    is_open: bool
    changes_at: str | None


@dataclass
class BusinessDay:
    """A date."""

    date: str


@contextmanager
def _errors() -> Iterator[None]:
    """Show the model the message; the SDK hides that of any other exception."""
    try:
        yield
    except (workclock.WorkclockError, ValueError, OverflowError) as error:
        raise ToolError(str(error)) from None


def _build(spec: Schedule) -> tuple[workclock.Schedule, ZoneInfo]:
    days = [_DAYS.index(day) for day in spec.days]
    rules: list[workclock.Rule] = [
        workclock.WorkDay(
            time.fromisoformat(spec.start), time.fromisoformat(spec.end), days
        )
    ]
    # Every day, so that a break after midnight in an overnight shift is taken.
    rules += [
        workclock.Break(
            time.fromisoformat(b.start), time.fromisoformat(b.end), range(7)
        )
        for b in spec.breaks
    ]
    rules.append(workclock.Holidays([date.fromisoformat(d) for d in spec.holidays]))
    # workclock first: it rejects an unknown zone with its own message.
    schedule = workclock.Schedule(rules, time_zone=spec.zone)
    return schedule, _zone(spec.zone)


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError(f"unknown time zone {name!r}; use an IANA name") from None


def _parse(text: str) -> datetime:
    match = re.fullmatch(r"([^\[\]]+)(?:\[([^\[\]]+)\])?", text)
    if not match or "T" not in match[1]:
        raise ValueError(f"cannot read {text!r}; {_INSTANT_HELP}")
    local, name = match[1], match[2]
    value = datetime.fromisoformat(local)
    if name is None:
        if value.tzinfo is None:
            raise ValueError(f"{text!r} has no offset or zone; {_INSTANT_HELP}")
        return value
    zone = _zone(name)
    if value.tzinfo is not None:
        there = value.astimezone(zone)
        if not local.endswith("Z") and there.utcoffset() != value.utcoffset():
            raise ValueError(f"the offset in {text!r} is not that of {name} then")
        return there
    first, second = (value.replace(tzinfo=zone, fold=fold) for fold in (0, 1))
    if first.utcoffset() != second.utcoffset():
        raise ValueError(
            f"{local} is skipped or repeated in {name} by a clock change; "
            "supply a UTC offset"
        )
    return first


def _iso(value: timedelta) -> Duration:
    micros = abs(value) // timedelta(microseconds=1)
    seconds, micros = divmod(micros, 1_000_000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    fraction = f".{micros:06}".rstrip("0") if micros else ""
    parts = (f"{hours}H" if hours else "") + (f"{minutes}M" if minutes else "")
    if seconds or micros or not value:
        parts += f"{seconds}{fraction}S"
    sign = "-" if value < timedelta(0) else ""
    return Duration(f"{sign}PT{parts}", value.total_seconds())


def _duration(value: str | int) -> timedelta:
    if isinstance(value, str):
        number = r"([0-9]{1,10})"
        match = re.fullmatch(
            rf"(-)?PT(?=[0-9])(?:{number}H)?(?:{number}M)?"
            r"(?:([0-9]{1,10}(?:\.[0-9]{1,6})?)S)?",
            value,
        )
        if not match:
            raise ValueError(
                f"cannot read duration {value[:40]!r}; use hours, minutes and "
                "seconds, such as PT7H30M. For days use add_business_days"
            )
        sign, hours, minutes, seconds = match.groups()
        total = int(hours or 0) * 3600 + int(minutes or 0) * 60 + float(seconds or 0)
        if sign:
            total = -total
    else:
        total = value
    if abs(total) > _MAX_SECONDS:
        raise ValueError(f"duration is over the limit of {_MAX_SECONDS} seconds")
    return timedelta(seconds=total)


server = MCPServer(
    "workclock",
    version=version("workclock-mcp"),
    instructions="Computes working time and deadlines. Do not work them out yourself.",
    log_level="WARNING",
)
_READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


@server.tool(annotations=_READ_ONLY)
def working_time_between(
    schedule: Schedule, start: _Instant, end: _Instant
) -> Duration:
    """Working time from start to end under a schedule. Negative if end is earlier."""
    with _errors():
        work, zone = _build(schedule)
        a, b = (_parse(t).astimezone(zone) for t in (start, end))
        return _iso(work.between(a, b))


@server.tool(annotations=_READ_ONLY)
def add_working_time(
    schedule: Schedule,
    start: _Instant,
    duration: Annotated[
        str, Field(max_length=40, description="ISO 8601 time, such as PT7H30M")
    ]
    | Annotated[StrictInt, Field(description="Seconds")],
) -> Instant:
    """Deadline: the instant when this much working time has passed after start.

    A negative duration counts backwards. PT8H is 8 working hours, not one day.
    """
    with _errors():
        work, zone = _build(schedule)
        result = work.add(_parse(start).astimezone(zone), _duration(duration))
        return Instant(result.isoformat())


@server.tool(annotations=_READ_ONLY)
def open_status(schedule: Schedule, at: _Instant | None = None) -> Status:
    """Whether the schedule is open now (or at `at`), and when that next changes."""
    with _errors():
        work, zone = _build(schedule)
        moment = (datetime.now(UTC) if at is None else _parse(at)).astimezone(zone)
        status = work.status(moment)
        change = status.closes_at if status.is_open else status.opens_at
        return Status(
            moment.isoformat(),
            status.is_open,
            None if change is None else change.isoformat(),
        )


@server.tool(annotations=_READ_ONLY)
def add_business_days(
    schedule: Schedule,
    date_from: _Date,
    n: Annotated[int, Field(ge=-10_000, le=10_000)],
    roll: workclock.Roll = "following",
) -> BusinessDay:
    """Find the nth business day after date_from (before it if n is negative).

    date_from is not counted. With n = 0, roll moves a non-business day.
    """
    with _errors():
        work, _ = _build(schedule)
        result = work.add_business_days(date.fromisoformat(date_from), n, roll=roll)
        return BusinessDay(result.isoformat())


def main() -> None:
    """Serve over stdio."""
    server.run("stdio")
