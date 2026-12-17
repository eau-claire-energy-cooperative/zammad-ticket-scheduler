#!/usr/bin/env python3
# ---------------------------------------------------------------------------
# AI-assisted: This file was created with the help of Claude (Anthropic).
# Claude wrote the office-hours feature in this file: parsing and validating
# the `office_hours:` block of a schedule YAML, checking whether the current
# time is inside office hours, and the on-disk queue (DispatchQueue) that holds
# tickets created outside office hours until they can be dispatched.
# All AI-assisted changes in this file have been reviewed by a human.
# ---------------------------------------------------------------------------
"""
office_hours.py

Office-hours support for the scheduler.

- OfficeHours: a weekly window (days + start/end time, optional timezone).
  parse_office_hours() builds one from a schedule file's `office_hours:` block,
  or returns None when office hours are not configured / disabled.
- DispatchQueue: a small JSON-backed queue (./tmp/dispatch_queue.json) that
  holds job runs that came due outside office hours. It is written to disk on
  every change so queued tickets survive a container restart.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DEFAULT_DAYS = ["mon", "tue", "wed", "thu", "fri"]

_DAY_ALIASES = {
    "monday": "mon", "tuesday": "tue", "tues": "tue", "wednesday": "wed",
    "thursday": "thu", "thur": "thu", "thurs": "thu", "friday": "fri",
    "saturday": "sat", "sunday": "sun",
}


def _parse_time(value, field: str) -> time:
    """Parse 'HH:MM' (24-hour) into a time. '24:00' is allowed as end of day."""
    text = str(value or "").strip()
    try:
        hh, mm = text.split(":")
        hour, minute = int(hh), int(mm)
    except ValueError:
        raise ValueError(f"office_hours.{field} must be in HH:MM 24-hour format (got '{value}')")

    if hour == 24 and minute == 0:
        return time.max
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"office_hours.{field} must be in HH:MM 24-hour format (got '{value}')")
    return time(hour, minute)


def _parse_days(value) -> list[int]:
    """Parse a list of day names into weekday numbers (Monday = 0)."""
    if value is None:
        value = DEFAULT_DAYS
    if not isinstance(value, list) or not value:
        raise ValueError("office_hours.days must be a non-empty list, e.g. [mon, tue, wed, thu, fri]")

    days: set[int] = set()
    for raw in value:
        name = str(raw).strip().lower()
        name = _DAY_ALIASES.get(name, name)
        if name not in DAY_NAMES:
            raise ValueError(f"office_hours.days: unknown day '{raw}' (use mon, tue, wed, thu, fri, sat, sun)")
        days.add(DAY_NAMES.index(name))
    return sorted(days)


@dataclass(frozen=True)
class OfficeHours:
    days: tuple[int, ...]   # weekday numbers, Monday = 0
    start: time
    end: time
    tz: ZoneInfo | None     # None = the machine/container's local time (same clock cron uses)

    def now(self) -> datetime:
        return datetime.now(self.tz) if self.tz else datetime.now()

    def is_open(self, now: datetime | None = None) -> bool:
        """
        True if `now` is inside office hours.

        Supports overnight windows (start later than end, e.g. 22:00-06:00):
        the hours after midnight belong to the day the window started on.
        """
        now = now or self.now()
        t = now.time()

        if self.start < self.end:
            return now.weekday() in self.days and self.start <= t < self.end

        # Overnight window
        if t >= self.start:
            return now.weekday() in self.days
        if t < self.end:
            return (now.weekday() - 1) % 7 in self.days
        return False

    def next_open(self, now: datetime | None = None) -> datetime:
        """The next time office hours open (or `now` if they are open already)."""
        now = now or self.now()
        if self.is_open(now):
            return now

        for offset in range(0, 8):
            day: date = now.date() + timedelta(days=offset)
            if day.weekday() not in self.days:
                continue
            candidate = datetime.combine(day, self.start, tzinfo=now.tzinfo)
            if candidate > now:
                return candidate
        return now  # unreachable with at least one valid day

    def describe(self) -> str:
        days = ",".join(DAY_NAMES[d] for d in self.days)
        end = "24:00" if self.end == time.max else self.end.strftime("%H:%M")
        tz = self.tz.key if self.tz else "local time"
        return f"{days} {self.start.strftime('%H:%M')}-{end} ({tz})"


def parse_office_hours(block) -> OfficeHours | None:
    """
    Build an OfficeHours from a schedule file's `office_hours:` block.

    Returns None when the block is missing or `enabled: false`.
    Raises ValueError when the block is present and enabled but invalid.
    """
    if block is None:
        return None
    if not isinstance(block, dict):
        raise ValueError("office_hours must be a mapping/object")
    if block.get("enabled", True) is False:
        return None

    start = _parse_time(block.get("start", "08:00"), "start")
    end = _parse_time(block.get("end", "17:00"), "end")
    if start == end:
        raise ValueError("office_hours.start and office_hours.end cannot be the same time")

    tz = None
    tz_name = str(block.get("timezone") or "").strip()
    if tz_name:
        try:
            tz = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"office_hours.timezone '{tz_name}' is not a known timezone (e.g. America/Chicago)")

    return OfficeHours(days=tuple(_parse_days(block.get("days"))), start=start, end=end, tz=tz)


def validate_office_hours(block) -> list[str]:
    """Return a list of error strings (empty when valid). Used by the UI."""
    try:
        parse_office_hours(block)
    except ValueError as e:
        return [str(e)]
    return []


class DispatchQueue:
    """
    JSON-backed FIFO queue of job runs waiting for office hours.

    Each entry:
        {
          "id": "<uuid>",
          "schedule_file": "schedule.yaml",
          "job": "<job name>",
          "queued_at": "<ISO timestamp>",
          "run_cfg": {"zammad": {...}, "defaults": {...}, "tickets": [...]}
        }
    """

    def __init__(self, path: Path):
        self.path = path
        self._entries: list[dict] = []
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            self._entries = []
            return
        with self.path.open("r", encoding="utf-8") as f:
            data = json.load(f) or []
        self._entries = [e for e in data if isinstance(e, dict) and "id" in e]

    def _save(self) -> None:
        # Write to a temp file then swap it in, so a crash mid-write can't corrupt the queue.
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(self._entries, f, indent=2, default=str)
        os.replace(tmp, self.path)

    def __len__(self) -> int:
        return len(self._entries)

    def entries(self) -> list[dict]:
        """A snapshot copy, safe to iterate while removing entries."""
        return list(self._entries)

    def add(self, schedule_file: str, job: str, run_cfg: dict) -> dict:
        entry = {
            "id": uuid.uuid4().hex,
            "schedule_file": schedule_file,
            "job": job,
            "queued_at": datetime.now().isoformat(timespec="seconds"),
            "run_cfg": run_cfg,
        }
        self._entries.append(entry)
        self._save()
        return entry

    def remove(self, entry_id: str) -> None:
        self._entries = [e for e in self._entries if e.get("id") != entry_id]
        self._save()

    def count_for(self, schedule_file: str) -> int:
        return sum(1 for e in self._entries if e.get("schedule_file") == schedule_file)
