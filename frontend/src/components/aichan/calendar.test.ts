// `npm test` (node --test): あい-ちゃん's outfits, animations and days.
import assert from "node:assert/strict";
import { test } from "node:test";

import { ACTIONS } from "./actions.ts";
import { EVENTS, eventOn, fitsDay, pickAction, pickOutfit, seasonOf } from "./calendar.ts";
import { OUTFITS } from "./outfits.ts";

const day = (md: string, year = 2026) => new Date(`${year}-${md}T12:00:00`);
const seq = (...values: number[]) => {
  let i = 0;
  return () => values[i++ % values.length] ?? 0;
};

test("60 outfits and 60 animations, each with its own id and a name in every language", () => {
  for (const list of [OUTFITS, ACTIONS]) {
    assert.equal(list.length, 60);
    assert.equal(new Set(list.map((x) => x.id)).size, 60);
    for (const x of list) assert.ok(x.name.ja && x.name.en && x.name.id, x.id);
  }
});

test("every day of the calendar has an outfit and an animation of its own", () => {
  const known = new Set(EVENTS.map((e) => e.id));
  for (const e of EVENTS) {
    assert.ok(
      OUTFITS.some((o) => o.event === e.id),
      `outfit for ${e.id}`,
    );
    assert.ok(
      ACTIONS.some((a) => a.event === e.id),
      `animation for ${e.id}`,
    );
  }
  for (const x of [...OUTFITS, ...ACTIONS]) if (x.event) assert.ok(known.has(x.event), `${x.id}: ${x.event}`);
});

test("the days: Christmas, New Year over the year end, the first match wins", () => {
  assert.equal(eventOn(day("12-24"))?.id, "christmas");
  assert.equal(eventOn(day("12-25"))?.id, "christmas");
  assert.equal(eventOn(day("12-26")), null);
  assert.equal(eventOn(day("12-31"))?.id, "omisoka");
  assert.equal(eventOn(day("01-01", 2027))?.id, "newyear");
  assert.equal(eventOn(day("08-17"))?.id, "merdeka"); // inside the summer festival, but its own day
  assert.equal(eventOn(day("08-14"))?.id, "obon");
  assert.equal(eventOn(day("10-31"))?.id, "halloween");
  assert.equal(eventOn(day("05-20")), null);
  assert.deepEqual(
    ["01-10", "04-20", "07-10", "10-10"].map((m) => seasonOf(day(m))),
    ["winter", "spring", "summer", "autumn"],
  );
});

test("on Christmas she wears a Christmas outfit and mostly plays Christmas animations", () => {
  for (let i = 0; i < 20; i++) {
    const o = pickOutfit(OUTFITS, day("12-24"), seq(i / 20));
    assert.equal(o.event, "christmas");
    assert.ok(fitsDay(o, day("12-24")));
    assert.ok(!fitsDay(o, day("12-27")));
  }
  assert.equal(pickAction(ACTIONS, day("12-24"), seq(0.1, 0.5)).event, "christmas");
  const later = pickAction(ACTIONS, day("12-24"), seq(0.9, 0.5));
  assert.ok(!later.event && later.random !== false);
  assert.equal(pickOutfit(OUTFITS, day("01-02", 2027), seq(0.3)).event, "newyear");
});

test("an ordinary day: an outfit of the season or of every season, never of an event, not the same again", () => {
  for (let i = 0; i < 60; i++) {
    const o = pickOutfit(OUTFITS, day("01-20"), seq(i / 60), "usual");
    assert.ok(!o.event && (!o.season || o.season === "winter") && o.id !== "usual", o.id);
    const a = pickAction(ACTIONS, day("05-20"), seq(i / 60));
    assert.ok(!a.event && a.random !== false, a.id);
  }
});
