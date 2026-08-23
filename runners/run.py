#!/usr/bin/env python3
"""
Reference runner: validates a CPython zoneinfo implementation against the
corpus. Read this as a worked example and port it, rather than importing it.

    python3 runners/run.py fixtures.json
"""

import json
import sys
import zoneinfo
from datetime import datetime, timedelta, timezone

UTC = timezone.utc


def offset_str(td):
    if td is None:
        return None
    total = int(td.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{sign}{h:02d}:{m:02d}:{s:02d}" if s else f"{sign}{h:02d}:{m:02d}"


def resolve_local(naive, z):
    """Every instant the naive local time corresponds to: 0, 1, or 2 of them."""
    a = naive.replace(tzinfo=z, fold=0)
    b = naive.replace(tzinfo=z, fold=1)
    # A gap: neither fold survives the UTC round trip.
    if a.astimezone(UTC).astimezone(z).replace(tzinfo=None) != naive:
        return []
    # An overlap: the two folds disagree about the offset.
    if a.utcoffset() != b.utcoffset():
        return [a, b]
    return [a]


def main(path):
    corpus = json.load(open(path))
    stability = {c["id"]: c["stability"] for c in corpus["cases"]}
    reason = {c["id"]: c.get("volatileReason") for c in corpus["cases"]}
    passed, failures, drift = 0, [], []

    def check(cid, label, got, want):
        nonlocal passed
        if got == want:
            passed += 1
            return
        suffix = f" ({reason[cid]})" if stability[cid] == "volatile" else ""
        msg = f"{cid} [{label}] expected {want!r}, got {got!r}{suffix}"
        (drift if stability[cid] == "volatile" else failures).append(msg)

    for c in corpus["cases"]:
        e, i = c["expected"], c["input"]

        if c["category"] == "conversion":
            zf = zoneinfo.ZoneInfo(i["fromZone"])
            zt = zoneinfo.ZoneInfo(i["toZone"])
            src = datetime.fromisoformat(i["localDateTime"]).replace(
                tzinfo=zf, fold=i.get("fold", 0)
            )
            tgt = src.astimezone(zt)
            check(c["id"], "instant", src.astimezone(UTC).isoformat(), e["instantUtc"])
            check(c["id"], "toOffset", offset_str(tgt.utcoffset()), e["toUtcOffset"])
            check(c["id"], "toLocal", tgt.replace(tzinfo=None).isoformat(),
                  e["toLocalDateTime"])
            continue

        z = zoneinfo.ZoneInfo(i["zone"])
        naive = datetime.fromisoformat(i["localDateTime"])
        instants = resolve_local(naive, z)

        if e.get("exists") is False:
            check(c["id"], "occurrences", len(instants), 0)
        else:
            check(c["id"], "occurrences", len(instants), e["occurrences"])
            if e["occurrences"] == 1 and len(instants) == 1:
                check(c["id"], "offset", offset_str(instants[0].utcoffset()),
                      e["utcOffset"])
                check(c["id"], "instant", instants[0].astimezone(UTC).isoformat(),
                      e["instantUtc"])
                # The DST flag is the only assertable signal for a transition
                # that does not move the offset, and the only one that catches
                # a zone whose DST flag sits on its LOWER offset. Unlike the
                # abbreviation, tzdb keeps it stable, so it is safe to assert.
                if "isDst" in e:
                    check(c["id"], "isDst", bool(instants[0].dst()), e["isDst"])
            if e["occurrences"] == 2 and len(instants) == 2:
                check(c["id"], "firstOffset", offset_str(instants[0].utcoffset()),
                      e["first"]["utcOffset"])
                check(c["id"], "secondOffset", offset_str(instants[1].utcoffset()),
                      e["second"]["utcOffset"])

    print(f"tzdata {corpus['tzdataVersion']} | {len(corpus['cases'])} cases")
    print(f"assertions passed: {passed}, failed: {len(failures)}")
    for f in failures:
        print("  FAIL " + f)
    if drift:
        print(f"\ntzdata drift on volatile cases: {len(drift)}")
        for d in drift:
            print("  DRIFT " + d)
        print("  These reflect tzdata release or build differences, not implementation bugs.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "fixtures.json"))
