# tz-edge-cases

Language-agnostic test fixtures for the parts of timezone handling that are
easy to get wrong: nonexistent local times, ambiguous local times, sub-hour
offsets, inverted DST, abolished DST, and skipped calendar dates.

The corpus is a single JSON file. Each case has an `input` and an `expected`
output. You write a short runner in your own language, feed each `input` to
your own conversion code, and assert against `expected`. There is no library to
install and nothing to depend on.

## Why this exists

Almost every implementation handles the common path correctly and fails on the
same handful of edge cases, because those cases are hard to think of rather
than hard to implement. The cost of writing them down is mostly research, and
that research gets repeated independently in every codebase that touches
scheduling.

Two assumptions cause most of the failures:

1. **A local time maps to exactly one instant.** It maps to zero during a
   spring-forward gap and two during a fall-back overlap. Code that assumes one
   silently produces an off-by-one-hour result rather than an error.
2. **Offsets are whole hours.** Kathmandu is +05:45, Chatham is +12:45,
   Marquesas is −09:30, and Lord Howe Island shifts by 30 minutes rather than
   60.

Beyond those: Morocco's offset *decreases* for Ramadan on a date that moves
each year; Iran and most of Mexico abolished DST in 2022, so identical dates in
2021 and 2023 give different answers; Samoa skipped 30 December 2011 entirely.

## Usage

```
node runners/run.mjs fixtures.json
python3 runners/run.py fixtures.json
```

Both runners are ~80 lines and are meant to be read and ported, not imported.

## `expected` shapes

| category | shape |
|---|---|
| `gap` | `exists: false`, `gapStart`, `gapEnd`, `gapMinutes`, `resolutions` |
| `ambiguous` | `occurrences: 2`, `first` and `second` with instant, offset, abbreviation |
| `conversion` | `instantUtc`, `fromUtcOffset`, `toUtcOffset`, `toLocalDateTime`, `dayShift` |
| everything else | `occurrences: 1`, `instantUtc`, `utcOffset`, `abbreviation`, `isDst` |

`abbreviation` is included for information only. Zone abbreviations are not
unique, not stable, and not parseable — `IST` means three different things.
Assert on offsets.

`resolutions` gives both defensible answers for a nonexistent time —
`shiftBackward` and `shiftForward` — rather than picking one. Which is correct
depends on your product, so the corpus does not decide for you. It does insist
that you notice the situation arose.

## tzdata versioning

Expected values are computed against a pinned IANA release, recorded in
`tzdataVersion`. Cases are split by a `stability` field:

- **`frozen`** — the answer will not change. This is most of the corpus, and a
  mismatch here is a bug in your implementation. Runners should fail on these.
- **`volatile`** — the answer may legitimately differ depending on which
  tzdata your runtime ships. Runners should report these separately rather than
  failing. A `volatileReason` says which of two causes applies:
  - `future_rules` — a future instant, correct under current rules but subject
    to government decree.
  - `pre_1970_build_variance` — tzdb offers no stability guarantee for
    pre-1970 data, and different builds of the *same* release disagree.

Neither distinction is academic, and both show up immediately:

Node 22 bundles tzdata 2025c, which places Morocco's projected 2027 Ramadan
window differently than 2026c does, so `volatile-casablanca-2027` drifts. And
`Europe/Amsterdam` in 1890 is `+00:17:30 BMT` in an upstream build — where
pre-1970 European zones are merged into Brussels — but `+00:19:32 AMT` in a
Debian build of the same release, which retains `backzone` data. Same version
string, different answer.

The practical rule: if your product reasons about instants before 1970, pin the
tzdata build and not merely the release.

## Regenerating

Expected values are not hand-written — `generate.py` computes them against a
reference implementation with the tzdata release pinned, and every case
self-validates. A case declared as a `gap` that is not a gap under the pinned
release fails generation rather than emitting a wrong fixture.

```
pip install tzdata
python3 generate.py > fixtures.json
```

## Contributing

New cases are welcome, particularly ones from zones and rule changes not
represented here. Add a spec to `LOCAL_CASES` or `CONVERSION_CASES` in
`generate.py` and regenerate — do not hand-edit `fixtures.json`. A useful case
demonstrates a class of failure, not just another zone with ordinary rules.

Case `id` values are stable and are not renumbered, since downstream projects
skip individual cases by id.

## Related

These fixtures back the timezone conversion on
[wherewhen.co](https://wherewhen.co).

## License

Fixtures and code released under CC0. The underlying tz database is public
domain.
