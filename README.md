# tz-edge-cases

Language-agnostic test fixtures for the parts of timezone handling that are
easy to get wrong: nonexistent local times, ambiguous local times, sub-hour
offsets, inverted and negative DST, abolished DST, transitions that move no
clocks, standard-offset changes, and skipped calendar dates.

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

Three assumptions cause most of the failures:

1. **A local time maps to exactly one instant.** It maps to zero during a
   spring-forward gap and two during a fall-back overlap. Code that assumes one
   silently produces an off-by-one-hour result rather than an error.
2. **Offsets are whole hours.** Kathmandu is +05:45, Chatham is +12:45,
   Marquesas is −09:30, and Lord Howe Island shifts by 30 minutes rather than
   60.
3. **A transition moves the clocks, and "on DST" means "the higher offset".**
   Neither holds. 139 zones have had a transition since 1970 at which the
   offset did not change at all — Türkiye's in September 2016 flipped the DST
   flag and the abbreviation and moved nothing, and code that detects
   transitions by watching the offset cannot see it. And in Ireland and
   pre-2017 Namibia the DST flag sits on the *lower* offset: Dublin reports
   `isDst` true in January.

Beyond those: Morocco's offset *decreases* for Ramadan on a date that moves
each year; Samoa skipped 30 December 2011 entirely; Kazakhstan moved from +06:00
to +05:00 on a leap day with no DST anywhere near it; Venezuela retired a
−04:30 standard offset in 2016.

Abolishing DST has two outcomes, and they are not interchangeable. Iran and most
of Mexico dropped back to the offset they used in winter, so identical dates in
2021 and 2023 give different answers. Türkiye and Paraguay kept the offset they
had been using in *summer*, which left their clocks an hour forward of where
they used to be in January and changed what "standard time" means for those
zones. Both are "abolished daylight saving"; only one of them moved the winter
clock.

## What's in it

68 cases, 64 frozen and 4 volatile.

| category | cases | what it covers |
|---|---|---|
| `conversion` | 11 | zone-to-zone conversions: de-synced DST windows, sub-hour deltas, date-boundary crossings |
| `gap` | 10 | local times that never happened (spring forward), including 30-, 120- and 180-minute jumps and a transition at midnight |
| `rule_change` | 7 | same zone, same calendar date, different year, different answer |
| `ambiguous` | 6 | local times that happened twice (fall back), including 30-minute overlap windows |
| `zero_offset_transition` | 6 | transitions at which the UTC offset does not move — only the DST flag or the abbreviation does |
| `offset_move` | 6 | a zone changing its standard offset with no DST on either side |
| `sub_hour_offset` | 5 | offsets that are not a whole number of hours, including one with a seconds component |
| `inverted_dst` | 4 | Morocco's offset *decreasing* for Ramadan, on a date that moves each year |
| `intra_country` | 4 | one country, several answers on the same instant |
| `negative_dst` | 4 | zones whose DST flag sits on the LOWER offset (Ireland, pre-2017 Namibia) |
| `skipped_date` | 3 | calendar dates that do not exist in a zone |
| `lmt` | 2 | pre-standardisation local mean time, where offsets carry seconds |

The counts are here so coverage is auditable. A category with cases in it is not
the same as a category that covers its variants — `rule_change` held five cases
for a year while representing only one of the two ways a country can abolish
daylight saving.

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

`isDst` is different, and you should assert it where you can. tzdb keeps the
flag stable, and for two classes in this corpus it is the *only* signal that
distinguishes the cases: a `zero_offset_transition` pair has the same offset on
both sides, and a `negative_dst` case has the flag set at the lower offset. An
implementation that derives "is it DST?" by comparing an offset against the
zone's January and July offsets passes every offset assertion here and still
gets both classes wrong.

Note that JavaScript cannot express this. No `Intl` or `Date` API exposes the
DST flag, so `runners/run.mjs` reports those assertions as unrunnable rather
than faking them — which is itself the finding: if your stack is JS, you cannot
answer "is this zone on DST right now?" correctly, and should avoid building
logic that needs to.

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

Two things worth checking before you propose one, both learned the hard way:

- **Does an existing category already claim your case's ground without covering
  it?** Categories here are named after mechanisms, and a mechanism usually has
  variants that behave differently. Ask what the *opposite* of an existing case
  looks like.
- **Is the interesting part actually asserted?** A case whose distinguishing
  field no runner checks is documentation, not a test. If your case turns on
  something outside the current `expected` shapes, say so — the shape may need
  to grow with it.

Case `id` values are stable and are not renumbered, since downstream projects
skip individual cases by id.

## Related

These fixtures back the timezone conversion on
[wherewhen.co](https://wherewhen.co).

## License

Fixtures and code released under CC0. The underlying tz database is public
domain.
