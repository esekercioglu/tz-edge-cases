#!/usr/bin/env node
/**
 * Reference runner: validates a plain-JS timezone implementation against the
 * corpus, using only Intl (no dependencies).
 *
 *   node runners/run.mjs fixtures.json
 *
 * This doubles as a worked example of the resolution algorithm most JS
 * codebases get wrong: a naive local time maps to zero, one, or two instants,
 * and you have to probe for it rather than assume one.
 */

import { readFileSync } from "node:fs";

/** UTC offset, in milliseconds, that `zone` had at the given instant. */
function offsetAt(instantMs, zone) {
  const dtf = new Intl.DateTimeFormat("en-US", {
    timeZone: zone,
    hour12: false,
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit",
    era: "short",
  });
  const p = Object.fromEntries(
    dtf.formatToParts(new Date(instantMs)).map((x) => [x.type, x.value])
  );
  let year = Number(p.year);
  if (p.era === "BC" || p.era === "B") year = 1 - year;
  const asUtc = Date.UTC(
    year, Number(p.month) - 1, Number(p.day),
    Number(p.hour) % 24, Number(p.minute), Number(p.second)
  );
  return asUtc - instantMs;
}

/** All instants that a naive local wall-clock time corresponds to in `zone`. */
function resolveLocal(naiveIso, zone) {
  const wall = Date.parse(naiveIso + "Z");
  const DAY = 86400000;
  // Probe the offset on both sides of any nearby transition, not just at the
  // wall time itself — otherwise the second occurrence of an ambiguous local
  // time is invisible. This is the step most implementations skip.
  const offsets = new Set([
    offsetAt(wall - DAY, zone),
    offsetAt(wall, zone),
    offsetAt(wall + DAY, zone),
  ]);
  const candidates = new Set([...offsets].map((o) => wall - o));
  // Keep only candidates that actually render back to the requested wall time.
  return [...candidates]
    .filter((t) => offsetAt(t, zone) === wall - t)
    .sort((a, b) => a - b);
}

const fmtOffset = (ms) => {
  const sign = ms >= 0 ? "+" : "-";
  const a = Math.abs(ms) / 1000;
  const h = Math.floor(a / 3600), m = Math.floor((a % 3600) / 60), s = a % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return s ? `${sign}${pad(h)}:${pad(m)}:${pad(s)}` : `${sign}${pad(h)}:${pad(m)}`;
};

// ---------------------------------------------------------------------------

const corpus = JSON.parse(readFileSync(process.argv[2] ?? "fixtures.json", "utf8"));
let pass = 0;
const failures = [];
const drift = [];
const unrunnable = [];   // volatile cases: tzdata release disagreement, not a bug

const stability = Object.fromEntries(corpus.cases.map((c) => [c.id, c.stability]));
const reason = Object.fromEntries(corpus.cases.map((c) => [c.id, c.volatileReason]));

const check = (id, label, got, want) => {
  if (got === want) { pass++; return; }
  const suffix = stability[id] === "volatile" ? ` (${reason[id]})` : "";
  const msg = `${id} [${label}] expected ${want}, got ${got}${suffix}`;
  (stability[id] === "volatile" ? drift : failures).push(msg);
};

for (const c of corpus.cases) {
  const e = c.expected;

  if (c.category === "conversion") {
    const instants = resolveLocal(c.input.localDateTime, c.input.fromZone);
    const t = instants[Math.min(c.input.fold ?? 0, instants.length - 1)];
    check(c.id, "instant", new Date(t).toISOString().replace(".000Z", "+00:00"),
      e.instantUtc);
    check(c.id, "toOffset", fmtOffset(offsetAt(t, c.input.toZone)), e.toUtcOffset);
    continue;
  }

  const instants = resolveLocal(c.input.localDateTime, c.input.zone);

  if (e.exists === false) {
    check(c.id, "occurrences", instants.length, 0);
  } else {
    check(c.id, "occurrences", instants.length, e.occurrences);
    if (e.occurrences === 1 && instants.length === 1) {
      check(c.id, "offset", fmtOffset(offsetAt(instants[0], c.input.zone)),
        e.utcOffset);
      // No JS API exposes the DST flag. The usual workaround -- compare this
      // offset against the zone's January and July offsets and call the larger
      // one "DST" -- gives the wrong answer for Europe/Dublin and pre-2017
      // Africa/Windhoek, where the flag sits on the LOWER offset, and no answer
      // at all where a transition leaves the offset unchanged. So we count the
      // assertion as unrunnable here rather than fake it.
      if ("isDst" in e) unrunnable.push(`${c.id} [isDst]`);
    }
    if (e.occurrences === 2 && instants.length === 2) {
      check(c.id, "firstOffset",
        fmtOffset(offsetAt(instants[0], c.input.zone)), e.first.utcOffset);
      check(c.id, "secondOffset",
        fmtOffset(offsetAt(instants[1], c.input.zone)), e.second.utcOffset);
    }
  }
}

console.log(`tzdata ${corpus.tzdataVersion} | ${corpus.cases.length} cases`);
console.log(`assertions passed: ${pass}, failed: ${failures.length}`);
if (unrunnable.length) {
  console.log(`\n${unrunnable.length} assertion(s) this platform cannot express:`);
  console.log("  JavaScript has no DST-flag accessor; see the isDst note in README.");
}
for (const f of failures) console.log("  FAIL " + f);
if (drift.length) {
  console.log(`\ntzdata drift on volatile cases: ${drift.length}`);
  console.log(`  corpus built against ${corpus.tzdataVersion}; this runtime ships ${process.versions.tz ?? "unknown"}`);
  for (const d of drift) console.log("  DRIFT " + d);
  console.log("  These reflect tzdata release or build differences, not implementation bugs.");
}
process.exit(failures.length ? 1 : 0);
