# SPDX-FileCopyrightText: 2026 Karthik P
# SPDX-License-Identifier: MIT

"""Tools driven through the SDK's in-memory client. Values are worked by hand."""

import asyncio
from typing import Any

import pytest
from mcp import Client
from mcp_types import TextContent

from workclock_mcp import server

# 25 December 2026 is a Friday.
OFFICE: dict[str, Any] = {
    "zone": "Europe/London",
    "start": "09:00",
    "end": "17:00",
    "breaks": [{"start": "12:00", "end": "13:00"}],
    "holidays": ["2026-12-25", "2026-12-28"],
}
# Clocks in London go from 01:00 to 02:00 on Sunday 29 March 2026.
NIGHTS: dict[str, Any] = {
    "zone": "Europe/London",
    "start": "22:00",
    "end": "06:00",
    "days": ["sat"],
}


def call(tool: str, **arguments: object) -> tuple[bool, Any]:
    async def run() -> tuple[bool, Any]:
        async with Client(server) as client:
            result = await client.call_tool(tool, arguments)
            if not result.is_error:
                return False, result.structured_content
            content = result.content[0]
            assert isinstance(content, TextContent)
            return True, content.text

    return asyncio.run(run())


def ok(tool: str, **arguments: object) -> Any:  # noqa: ANN401
    failed, value = call(tool, **arguments)
    assert not failed, value
    return value


def test_tools_are_listed_as_read_only() -> None:
    async def run() -> None:
        async with Client(server) as client:
            tools = (await client.list_tools()).tools
        assert sorted(t.name for t in tools) == [
            "add_business_days",
            "add_working_time",
            "open_status",
            "working_time_between",
        ]
        assert all(t.annotations and t.annotations.read_only_hint for t in tools)

    asyncio.run(run())


def test_between_skips_weekend_holidays_and_breaks() -> None:
    # 7 hours on Thursday 24th and 7 on Tuesday 29th.
    a, b = "2026-12-24T09:00:00Z", "2026-12-29T17:00:00Z"
    assert ok("working_time_between", schedule=OFFICE, start=a, end=b) == {
        "duration": "PT14H",
        "seconds": 50400,
    }
    assert ok("working_time_between", schedule=OFFICE, start=b, end=a) == {
        "duration": "-PT14H",
        "seconds": -50400,
    }


def test_named_zone_instant() -> None:
    # 09:00 in New York is 14:00 in London, three hours before closing.
    result = ok(
        "working_time_between",
        schedule=OFFICE,
        start="2026-07-01T09:00:00[America/New_York]",
        end="2026-07-01T18:00:00+01:00",
    )
    assert result["duration"] == "PT3H"


@pytest.mark.parametrize(
    ("start", "duration", "deadline"),
    [
        # 1 hour on the 24th, 6 on the 29th around lunch.
        ("2026-12-24T16:00:00Z", "PT7H", "2026-12-29T16:00:00+00:00"),
        ("2026-12-24T16:00:00Z", 25200, "2026-12-29T16:00:00+00:00"),
        ("2026-12-29T09:00:00Z", "-PT1H", "2026-12-24T16:00:00+00:00"),
    ],
)
def test_deadline(start: str, duration: str | int, deadline: str) -> None:
    result = ok("add_working_time", schedule=OFFICE, start=start, duration=duration)
    assert result == {"at": deadline}


def test_overnight_shift_across_a_clock_change() -> None:
    # 22:00 to 06:00 is 7 hours that night.
    result = ok(
        "working_time_between",
        schedule=NIGHTS,
        start="2026-03-28T00:00:00Z",
        end="2026-03-30T00:00:00Z",
    )
    assert result["duration"] == "PT7H"
    assert ok(
        "add_working_time",
        schedule=NIGHTS,
        start="2026-03-28T22:00:00Z",
        duration="PT7H",
    ) == {"at": "2026-03-29T06:00:00+01:00"}


def test_break_after_midnight_is_taken() -> None:
    schedule = NIGHTS | {"breaks": [{"start": "03:00", "end": "03:30"}]}
    result = ok(
        "working_time_between",
        schedule=schedule,
        start="2026-01-10T00:00:00Z",
        end="2026-01-12T00:00:00Z",
    )
    assert result["duration"] == "PT7H30M"


@pytest.mark.parametrize(
    ("at", "is_open", "changes_at"),
    [
        ("2026-12-24T11:00:00Z", True, "2026-12-24T12:00:00+00:00"),
        ("2026-12-24T12:30:00Z", False, "2026-12-24T13:00:00+00:00"),
        ("2026-12-25T10:00:00Z", False, "2026-12-29T09:00:00+00:00"),
    ],
)
def test_open_status(at: str, is_open: bool, changes_at: str) -> None:
    result = ok("open_status", schedule=OFFICE, at=at)
    assert (result["is_open"], result["changes_at"]) == (is_open, changes_at)


def test_open_status_now() -> None:
    always: dict[str, object] = {"zone": "UTC", "start": "00:00", "end": "00:00"}
    always["days"] = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    result = ok("open_status", schedule=always)
    assert (result["is_open"], result["changes_at"]) == (True, None)


@pytest.mark.parametrize(
    ("date_from", "n", "expected"),
    [
        ("2026-12-24", 1, "2026-12-29"),
        ("2026-12-29", -1, "2026-12-24"),
        ("2026-12-25", 0, "2026-12-29"),
    ],
)
def test_business_days(date_from: str, n: int, expected: str) -> None:
    result = ok("add_business_days", schedule=OFFICE, date_from=date_from, n=n)
    assert result == {"date": expected}


@pytest.mark.parametrize(
    ("start", "message"),
    [
        ("2026-01-05T09:00:00", "no offset or zone; supply"),
        ("2026-01-05", "cannot read"),
        ("tomorrow", "cannot read"),
        ("2026-03-29T01:30:00[Europe/London]", "skipped or repeated"),
        ("2026-10-25T01:30:00[Europe/London]", "skipped or repeated"),
        ("2026-07-01T09:00:00+00:00[Europe/London]", "is not that of"),
        ("2026-07-01T09:00:00[Mars/Base]", "unknown time zone"),
        ("9999-12-31T23:00:00Z", "outside the supported range"),
        ("x" * 101, "at most 100"),
    ],
)
def test_bad_instant(start: str, message: str) -> None:
    failed, text = call(
        "add_working_time", schedule=OFFICE, start=start, duration="PT1H"
    )
    assert failed
    assert message in text


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"zone": "Mars/Base"}, "Mars/Base"),
        ({"breaks": [{"start": "09:00", "end": "17:00"}]}, "no working time"),
        ({"start": "25:00"}, "hour must be in 0..23"),
        ({"start": "9am"}, "pattern"),
        ({"holidays": ["2026-02-30"]}, "day"),
        ({"holidays": ["2026-01-01"] * 1001}, "at most 1000"),
        ({"holiday": ["2026-01-01"]}, "Extra inputs"),
        ({"days": []}, "at least 1"),
    ],
)
def test_bad_schedule(changes: dict[str, object], message: str) -> None:
    failed, text = call("open_status", schedule=OFFICE | changes)
    assert failed
    assert message in text


@pytest.mark.parametrize(
    ("duration", "message"),
    [
        ("P1D", "add_business_days"),
        ("PT", "cannot read"),
        ("PT2000000H", "over the limit"),
        (10**12, "over the limit"),
        (1.5, "valid"),
    ],
)
def test_bad_duration(duration: object, message: str) -> None:
    failed, text = call(
        "add_working_time",
        schedule=OFFICE,
        start="2026-01-05T09:00:00Z",
        duration=duration,
    )
    assert failed
    assert message in text


def test_count_is_limited() -> None:
    failed, text = call(
        "add_business_days", schedule=OFFICE, date_from="2026-01-05", n=10**9
    )
    assert failed
    assert "less than or equal to 10000" in text
