# workclock-mcp

An [MCP](https://modelcontextprotocol.io) server that lets an AI assistant
compute working time and deadlines instead of guessing them. The arithmetic is
done by [workclock](https://github.com/Karthik-beta/workclock).

**Not released yet.** The package is not on PyPI, and its interface may change.

## Run it from a checkout

It needs [uv](https://docs.astral.sh/uv/) and speaks stdio only. Add it to your
MCP client, with the path of your checkout:

```json
{
  "mcpServers": {
    "workclock": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/workclock-mcp", "workclock-mcp"]
    }
  }
}
```

## The schedule

Every tool takes a `schedule`. The server keeps nothing between calls.

```json
{
  "zone": "Europe/London",
  "start": "09:00",
  "end": "17:00",
  "days": ["mon", "tue", "wed", "thu", "fri"],
  "breaks": [{"start": "12:00", "end": "13:00"}],
  "holidays": ["2026-12-25", "2026-12-28"]
}
```

| Field | Meaning | In workclock |
| --- | --- | --- |
| `zone` | IANA time zone. Required. | `Schedule(time_zone=...)` |
| `start`, `end` | One shift, `HH:MM`. If `end` is at or before `start`, it ends the next day. | `WorkDay` |
| `days` | Days on which the shift starts. Default Monday to Friday. | `WorkDay` |
| `breaks` | Up to 16. Each applies every day. | `Break` |
| `holidays` | Up to 1000 dates. | `Holidays` |

This is not workclock's
[schedule format v1](https://github.com/Karthik-beta/workclock/blob/main/spec/schedule-v1.md),
because the Python package has no public parser for it. Different hours on
different days, special days, recurring holidays and combined schedules are not
supported.

## Instants and durations

- An instant is ISO 8601 with a UTC offset (`2026-01-05T09:00:00+05:30`) or a
  zone name (`2026-01-05T09:00:00[Europe/London]`). A time without either is an
  error. So is a local time that a clock change skips or repeats.
- Results are in the schedule's zone.
- A duration is ISO 8601 hours, minutes and seconds (`PT7H30M`) or a whole
  number of seconds, up to one million hours. Days such as `P1D` are refused:
  use `add_business_days`.

## Tools

The examples use the schedule above.

### working_time_between

```json
{"start": "2026-12-24T09:00:00Z", "end": "2026-12-29T17:00:00Z"}
```

```json
{"duration": "PT14H", "seconds": 50400.0}
```

### add_working_time

```json
{"start": "2026-12-24T16:00:00Z", "duration": "PT7H"}
```

```json
{"at": "2026-12-29T16:00:00+00:00"}
```

### open_status

`at` is optional and defaults to now. `changes_at` is when it next closes or
opens, or null if that does not change within workclock's search bound.

```json
{"at": "2026-12-25T10:00:00Z"}
```

```json
{"at": "2026-12-25T10:00:00+00:00", "is_open": false, "changes_at": "2026-12-29T09:00:00+00:00"}
```

### add_business_days

`date_from` is not counted. `roll` applies when `n` is 0.

```json
{"date_from": "2026-12-24", "n": 1}
```

```json
{"date": "2026-12-29"}
```

## Development

```sh
uv sync --locked
uv run ruff check
uv run ruff format --check
uv run mypy
uv run pytest
```

Report problems in this repository, and security problems as
[workclock's policy](https://github.com/Karthik-beta/workclock/blob/main/SECURITY.md)
describes.

## Author

Made by [Karthik Parameshwara](https://github.com/Karthik-beta) ([karthik.nz](https://karthik.nz)). [Follow on GitHub](https://github.com/Karthik-beta) for more tools like this.

## Licence

[MIT](LICENSE).
