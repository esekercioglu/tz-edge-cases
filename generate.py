#!/usr/bin/env python3
"""
Generate the DST edge-case fixture corpus from a pinned IANA tzdata release.

The expected values in the corpus are NOT hand-written. They are computed here
against a reference implementation (CPython zoneinfo + the `tzdata` PyPI
package, which pins an explicit IANA release). Every case also self-validates:
if a case declared as `gap` turns out not to be a gap under the pinned release,
generation fails loudly rather than emitting a wrong fixture.

Usage:
    pip install tzdata
    python3 generate.py > fixtures.json
"""

from __future__ import annotations

import json
import sys
import zoneinfo
from datetime import datetime, timedelta, timezone

import tzdata

# Force zoneinfo to read from the `tzdata` package rather than the host OS,
# so the corpus is reproducible on any machine.
zoneinfo.reset_tzpath([])

IANA_VERSION = tzdata.IANA_VERSION
UTC = timezone.utc


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def zone(name: str) -> zoneinfo.ZoneInfo:
    return zoneinfo.ZoneInfo(name)


def iso(dt: datetime) -> str:
    return dt.isoformat()


def offset_str(td: timedelta | None) -> str | None:
    """Render a UTC offset as +HH:MM, or +HH:MM:SS when sub-minute (LMT)."""
    if td is None:
        return None
    total = int(td.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if s:
        return f"{sign}{h:02d}:{m:02d}:{s:02d}"
    return f"{sign}{h:02d}:{m:02d}"


def offset_minutes(td: timedelta | None) -> float | None:
    if td is None:
        return None
    return td.total_seconds() / 60


def is_nonexistent(naive: datetime, z: zoneinfo.ZoneInfo) -> bool:
    """A local time is nonexistent if it does not survive a round trip."""
    aware = naive.replace(tzinfo=z)
    return aware.astimezone(UTC).astimezone(z).replace(tzinfo=None) != naive


def is_ambiguous(naive: datetime, z: zoneinfo.ZoneInfo) -> bool:
    """A local time is ambiguous if fold=0 and fold=1 give different offsets."""
    a = naive.replace(tzinfo=z, fold=0)
    b = naive.replace(tzinfo=z, fold=1)
    return a.utcoffset() != b.utcoffset()


def find_transition(z: zoneinfo.ZoneInfo, around: datetime) -> tuple[datetime, timedelta, timedelta]:
    """
    Locate the offset transition nearest `around` (a naive local datetime).
    Returns (transition_instant_utc, offset_before, offset_after).
    Coarse scan to find the changed interval, then binary search to the second.
    """
    start = datetime(around.year, around.month, around.day, tzinfo=UTC) - timedelta(days=2)
    end = start + timedelta(days=5)

    step = timedelta(minutes=15)
    prev = start
    prev_off = start.astimezone(z).utcoffset()
    cursor = start + step
    while cursor <= end:
        off = cursor.astimezone(z).utcoffset()
        if off != prev_off:
            lo, hi = prev, cursor
            while (hi - lo) > timedelta(seconds=1):
                mid = lo + (hi - lo) / 2
                if mid.astimezone(z).utcoffset() == prev_off:
                    lo = mid
                else:
                    hi = mid
            return hi, prev_off, hi.astimezone(z).utcoffset()
        prev, prev_off = cursor, off
        cursor += step
    raise RuntimeError(f"no transition found near {around} in {z}")


# --------------------------------------------------------------------------
# case builders
# --------------------------------------------------------------------------

def build_local(spec: dict) -> dict:
    """A single local time in a single zone: gap, ambiguous, or unique."""
    z = zone(spec["zone"])
    naive = datetime.fromisoformat(spec["local"])

    if is_nonexistent(naive, z):
        actual = "gap"
    elif is_ambiguous(naive, z):
        actual = "ambiguous"
    else:
        actual = "unique"

    declared = spec["category"]
    # Which computed outcomes each declared category is allowed to produce.
    allowed = {
        "gap": {"gap"},
        "ambiguous": {"ambiguous"},
        "skipped_date": {"gap", "unique"},  # a skipped day is a 24-hour gap
    }.get(declared, {"unique"})

    if actual not in allowed:
        raise AssertionError(
            f"{spec['id']}: declared {declared} but tzdata {IANA_VERSION} says {actual}"
        )

    rec = {
        "id": spec["id"],
        "category": declared,
        "stability": spec.get("stability", "frozen"),
        "volatileReason": spec.get("volatileReason"),
        "description": spec["description"],
        "input": {"localDateTime": spec["local"], "zone": spec["zone"]},
    }

    if actual == "gap":
        t_utc, off_before, off_after = find_transition(z, naive)
        gap_start = (t_utc + off_before).replace(tzinfo=None)
        gap_end = (t_utc + off_after).replace(tzinfo=None)
        earlier = naive.replace(tzinfo=z, fold=0).astimezone(UTC).astimezone(z)
        later = naive.replace(tzinfo=z, fold=1).astimezone(UTC).astimezone(z)
        # PEP 495: for a gap, fold=0 shifts forward, fold=1 shifts backward.
        first, second = sorted([earlier, later])
        rec["expected"] = {
            "exists": False,
            "gapStart": iso(gap_start),
            "gapEnd": iso(gap_end),
            "gapMinutes": (off_after - off_before).total_seconds() / 60,
            "resolutions": {
                "shiftBackward": iso(first),
                "shiftForward": iso(second),
            },
        }

    elif actual == "ambiguous":
        t_utc, off_before, off_after = find_transition(z, naive)
        first = naive.replace(tzinfo=z, fold=0)
        second = naive.replace(tzinfo=z, fold=1)
        rec["expected"] = {
            "exists": True,
            "occurrences": 2,
            "ambiguityStart": iso((t_utc + off_after).replace(tzinfo=None)),
            "ambiguityEnd": iso((t_utc + off_before).replace(tzinfo=None)),
            "first": {
                "instantUtc": iso(first.astimezone(UTC)),
                "utcOffset": offset_str(first.utcoffset()),
                "abbreviation": first.tzname(),
                "isDst": bool(first.dst()),
            },
            "second": {
                "instantUtc": iso(second.astimezone(UTC)),
                "utcOffset": offset_str(second.utcoffset()),
                "abbreviation": second.tzname(),
                "isDst": bool(second.dst()),
            },
        }

    else:
        aware = naive.replace(tzinfo=z)
        rec["expected"] = {
            "exists": True,
            "occurrences": 1,
            "instantUtc": iso(aware.astimezone(UTC)),
            "utcOffset": offset_str(aware.utcoffset()),
            "utcOffsetMinutes": offset_minutes(aware.utcoffset()),
            "abbreviation": aware.tzname(),
            "isDst": bool(aware.dst()),
        }

    return rec


def build_conversion(spec: dict) -> dict:
    """Convert a local time in one zone to local time in another."""
    zf, zt = zone(spec["fromZone"]), zone(spec["toZone"])
    naive = datetime.fromisoformat(spec["local"])
    fold = spec.get("fold", 0)

    if is_nonexistent(naive, zf):
        raise AssertionError(f"{spec['id']}: source local time does not exist")

    src = naive.replace(tzinfo=zf, fold=fold)
    dst_ = src.astimezone(zt)
    delta = (dst_.utcoffset() - src.utcoffset()).total_seconds() / 60

    return {
        "id": spec["id"],
        "category": "conversion",
        "stability": spec.get("stability", "frozen"),
        "volatileReason": spec.get("volatileReason"),
        "description": spec["description"],
        "input": {
            "localDateTime": spec["local"],
            "fromZone": spec["fromZone"],
            "toZone": spec["toZone"],
            "fold": fold,
        },
        "expected": {
            "instantUtc": iso(src.astimezone(UTC)),
            "fromUtcOffset": offset_str(src.utcoffset()),
            "toUtcOffset": offset_str(dst_.utcoffset()),
            "toLocalDateTime": iso(dst_.replace(tzinfo=None)),
            "offsetDeltaMinutes": delta,
            "dayShift": (dst_.date() - naive.date()).days,
        },
    }


# --------------------------------------------------------------------------
# the corpus
# --------------------------------------------------------------------------

LOCAL_CASES = [
    # ---- gaps (spring-forward: local time that never happened) ----
    dict(id="gap-us-eastern-2024", category="gap", zone="America/New_York",
         local="2024-03-10T02:30:00",
         description="Northern-hemisphere 60-minute spring forward; 02:30 never occurs."),
    dict(id="gap-uk-2024", category="gap", zone="Europe/London",
         local="2024-03-31T01:30:00",
         description="UK transitions at 01:00 local, not 02:00 — off-by-one-hour trap."),
    dict(id="gap-lordhowe-30min-2024", category="gap", zone="Australia/Lord_Howe",
         local="2024-10-06T02:15:00",
         description="Lord Howe Island shifts by 30 minutes, not 60."),
    dict(id="gap-chatham-2024", category="gap", zone="Pacific/Chatham",
         local="2024-09-29T03:00:00",
         description="Chatham transitions at 02:45 from a :45 base offset."),
    dict(id="gap-troll-2hr-2024", category="gap", zone="Antarctica/Troll",
         local="2024-03-31T01:30:00",
         description="Troll station shifts by 2 hours, producing a 2-hour gap."),
    dict(id="gap-santiago-southern-2024", category="gap", zone="America/Santiago",
         local="2024-09-08T00:30:00",
         description="Southern hemisphere: spring forward occurs in September."),
    dict(id="gap-casablanca-ramadan-end-2024", category="gap", zone="Africa/Casablanca",
         local="2024-04-14T02:30:00",
         description="Morocco returns to +01:00 after Ramadan, creating a gap."),

    # ---- ambiguity (fall-back: local time that happened twice) ----
    dict(id="ambiguous-us-eastern-2024", category="ambiguous", zone="America/New_York",
         local="2024-11-03T01:30:00",
         description="01:30 occurs twice; EDT then EST."),
    dict(id="ambiguous-berlin-2024", category="ambiguous", zone="Europe/Berlin",
         local="2024-10-27T02:30:00",
         description="EU-wide transition at 03:00 local; 02:30 occurs twice."),
    dict(id="ambiguous-lordhowe-30min-2024", category="ambiguous", zone="Australia/Lord_Howe",
         local="2024-04-07T01:45:00",
         description="30-minute ambiguity window rather than the usual 60."),
    dict(id="ambiguous-auckland-2024", category="ambiguous", zone="Pacific/Auckland",
         local="2024-04-07T02:30:00",
         description="Southern hemisphere: fall back occurs in April."),
    dict(id="ambiguous-santiago-2024", category="ambiguous", zone="America/Santiago",
         local="2024-04-06T23:30:00",
         description="Chile transitions at 24:00, so the ambiguous window is late evening."),
    dict(id="ambiguous-casablanca-ramadan-start-2024", category="ambiguous",
         zone="Africa/Casablanca", local="2024-03-10T02:30:00",
         description="Morocco drops to +00:00 for Ramadan — an inverted DST fall-back."),

    # ---- sub-hour base offsets, no DST involved ----
    dict(id="offset-kathmandu-0545", category="sub_hour_offset", zone="Asia/Kathmandu",
         local="2024-06-15T09:00:00",
         description="+05:45 base offset; breaks integer-hour offset models."),
    dict(id="offset-kolkata-0530", category="sub_hour_offset", zone="Asia/Kolkata",
         local="2024-06-15T09:00:00",
         description="+05:30 base offset, no DST."),
    dict(id="offset-eucla-0845", category="sub_hour_offset", zone="Australia/Eucla",
         local="2024-06-15T09:00:00",
         description="+08:45, one of the rarest offsets in use."),
    dict(id="offset-marquesas-neg0930", category="sub_hour_offset", zone="Pacific/Marquesas",
         local="2024-06-15T09:00:00",
         description="-09:30; negative sub-hour offset, a common sign-handling bug."),

    # ---- inverted DST (offset decreases in "summer") ----
    dict(id="inverted-casablanca-before-ramadan-2024", category="inverted_dst",
         zone="Africa/Casablanca", local="2024-03-01T12:00:00",
         description="Morocco at its normal +01:00 before Ramadan."),
    dict(id="inverted-casablanca-during-ramadan-2024", category="inverted_dst",
         zone="Africa/Casablanca", local="2024-03-15T12:00:00",
         description="Morocco at +00:00 during Ramadan — offset DROPS, on a lunar date."),
    dict(id="inverted-casablanca-after-ramadan-2024", category="inverted_dst",
         zone="Africa/Casablanca", local="2024-04-20T12:00:00",
         description="Morocco back at +01:00 after Ramadan."),

    # ---- rule changes: same zone, same calendar date, different year ----
    dict(id="rulechange-tehran-2021-dst", category="rule_change", zone="Asia/Tehran",
         local="2021-06-15T12:00:00",
         description="Iran observed DST (+04:30) in 2021."),
    dict(id="rulechange-tehran-2023-no-dst", category="rule_change", zone="Asia/Tehran",
         local="2023-06-15T12:00:00",
         description="Iran abolished DST in 2022; same date is now +03:30."),
    dict(id="rulechange-mazatlan-2021-dst", category="rule_change", zone="America/Mazatlan",
         local="2021-06-15T12:00:00",
         description="Mexico observed DST in 2021."),
    dict(id="rulechange-mazatlan-2023-no-dst", category="rule_change", zone="America/Mazatlan",
         local="2023-06-15T12:00:00",
         description="Mexico abolished DST for most of the country in 2022."),
    dict(id="rulechange-juarez-2023-still-dst", category="rule_change",
         zone="America/Ciudad_Juarez", local="2023-06-15T12:00:00",
         description="Mexican border municipalities kept US DST rules after 2022."),

    # ---- dates that do not exist ----
    dict(id="skipped-apia-2011-12-30", category="skipped_date", zone="Pacific/Apia",
         local="2011-12-30T12:00:00",
         description="Samoa skipped 30 Dec 2011 entirely when crossing the date line."),
    dict(id="skipped-apia-before", category="skipped_date", zone="Pacific/Apia",
         local="2011-12-29T12:00:00",
         description="Day before the skip: -10:00."),
    dict(id="skipped-apia-after", category="skipped_date", zone="Pacific/Apia",
         local="2011-12-31T12:00:00",
         description="Day after the skip: +14:00, a 24-hour jump."),

    # ---- one country, several answers ----
    dict(id="intracountry-sydney-january", category="intra_country", zone="Australia/Sydney",
         local="2024-01-15T12:00:00",
         description="Sydney observes DST in January (+11:00)."),
    dict(id="intracountry-brisbane-january", category="intra_country", zone="Australia/Brisbane",
         local="2024-01-15T12:00:00",
         description="Brisbane does not observe DST (+10:00) — same country, same instant."),
    dict(id="intracountry-phoenix-july", category="intra_country", zone="America/Phoenix",
         local="2024-07-01T12:00:00",
         description="Arizona does not observe DST (-07:00)."),
    dict(id="intracountry-denver-july", category="intra_country", zone="America/Denver",
         local="2024-07-01T12:00:00",
         description="Denver does (-06:00), despite sharing a nominal zone name."),

    # ---- pre-standardisation local mean time ----
    dict(id="lmt-amsterdam-1890", category="lmt", zone="Europe/Amsterdam",
         local="1890-06-15T12:00:00", stability="volatile",
         volatileReason="pre_1970_build_variance",
         description="Offset is not a whole number of minutes. Also build-dependent: "
                     "upstream merges pre-1970 Amsterdam into Brussels (+00:17:30 BMT), "
                     "while backzone builds keep +00:19:32 AMT."),
    dict(id="lmt-kolkata-1880", category="lmt", zone="Asia/Kolkata",
         local="1880-06-15T12:00:00", stability="volatile",
         volatileReason="pre_1970_build_variance",
         description="Madras Mean Time, +05:21:10. Agrees across common builds today, "
                     "but pre-1970 data carries no stability guarantee."),

    # ---- future-dated: correct today, may change by decree ----
    dict(id="volatile-us-eastern-2027-gap", category="gap", zone="America/New_York",
         local="2027-03-14T02:30:00", stability="volatile",
         volatileReason="future_rules",
         description="Correct under current US rules; would change if permanent DST passes."),
    dict(id="volatile-casablanca-2027", category="inverted_dst", zone="Africa/Casablanca",
         local="2027-06-15T12:00:00", stability="volatile",
         volatileReason="future_rules",
         description="Depends on the projected lunar Ramadan window for 2027."),
]

CONVERSION_CASES = [
    dict(id="conv-ny-london-desync-march", fromZone="America/New_York", toZone="Europe/London",
         local="2024-03-10T09:00:00",
         description="US has sprung forward, UK has not: the gap is 4 hours, not the usual 5."),
    dict(id="conv-ny-london-desync-october", fromZone="America/New_York",
         toZone="Europe/London", local="2024-10-27T09:00:00",
         description="UK has fallen back, US has not: again 4 hours, in the other direction."),
    dict(id="conv-ny-london-normal", fromZone="America/New_York", toZone="Europe/London",
         local="2024-06-15T09:00:00",
         description="Baseline: the usual 5-hour gap, for contrast with the two above."),
    dict(id="conv-ambiguous-source-fold0", fromZone="America/New_York", toZone="UTC",
         local="2024-11-03T01:30:00", fold=0,
         description="Ambiguous source time, first occurrence (EDT)."),
    dict(id="conv-ambiguous-source-fold1", fromZone="America/New_York", toZone="UTC",
         local="2024-11-03T01:30:00", fold=1,
         description="Same wall clock, second occurrence (EST) — one hour later in UTC."),
    dict(id="conv-kathmandu-kolkata-15min", fromZone="Asia/Kathmandu", toZone="Asia/Kolkata",
         local="2024-06-15T09:00:00",
         description="Neighbouring zones 15 minutes apart (+05:45 to +05:30)."),
    dict(id="conv-kolkata-eucla-315", fromZone="Asia/Kolkata", toZone="Australia/Eucla",
         local="2024-06-15T09:00:00",
         description="Delta of 3h15m: neither endpoint nor the difference is a whole hour."),
    dict(id="conv-kolkata-newyork-dayshift", fromZone="Asia/Kolkata", toZone="America/New_York",
         local="2024-06-15T02:00:00",
         description="Conversion moves backwards across the date boundary."),
    dict(id="conv-apia-la-datechange", fromZone="Pacific/Apia", toZone="America/Los_Angeles",
         local="2024-06-15T10:00:00",
         description="Near the date line: same instant, previous calendar day at the target."),
]


def main() -> None:
    cases = [build_local(s) for s in LOCAL_CASES]
    cases += [build_conversion(s) for s in CONVERSION_CASES]

    frozen = [c for c in cases if c["stability"] == "frozen"]
    volatile = [c for c in cases if c["stability"] == "volatile"]

    doc = {
        "$schema": "./schema.json",
        "corpus": "tz-edge-cases",
        "version": "1.0.0",
        "tzdataVersion": IANA_VERSION,
        "generatedAt": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "notes": (
            "Expected values are computed against IANA tzdata "
            f"{IANA_VERSION}. Cases with stability=frozen concern past instants "
            "and will not change. Cases with stability=volatile concern future "
            "instants and must be re-verified on each tzdata release. "
            "volatileReason=future_rules: subject to government decree. "
            "volatileReason=pre_1970_build_variance: tzdb gives no stability "
            "guarantee for pre-1970 data, and answers differ between upstream "
            "and backzone builds of the same release."
        ),
        "counts": {
            "total": len(cases),
            "frozen": len(frozen),
            "volatile": len(volatile),
            "volatileByReason": {
                r: len([c for c in volatile if c["volatileReason"] == r])
                for r in sorted({c["volatileReason"] for c in volatile})
            },
        },
        "cases": cases,
    }

    json.dump(doc, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
