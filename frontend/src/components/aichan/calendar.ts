// あい-ちゃん's calendar: the days with an outfit and animations of their own (お正月, クリスマス …), the seasons,
// and how an outfit and an animation are chosen. Pure TypeScript without imports from the app, so that
// `npm test` (node --test) runs it as it is.

export interface Lang3 {
  ja: string;
  en: string;
  id: string;
}
export type Season = "spring" | "summer" | "autumn" | "winter";

/** ``from`` / ``to``: "MM-DD", both included; ``from`` after ``to`` = over the new year. Earlier entries win. */
export interface DayEvent {
  id: string;
  name: Lang3;
  from: string;
  to: string;
}

// Days whose date moves from year to year (節分 2/2 or 2/3, お月見) have a range around them.
export const EVENTS: DayEvent[] = [
  { id: "newyear", name: { ja: "お正月", en: "New Year", id: "Tahun Baru" }, from: "01-01", to: "01-07" },
  { id: "setsubun", name: { ja: "節分", en: "Setsubun", id: "Setsubun" }, from: "02-02", to: "02-03" },
  {
    id: "valentine",
    name: { ja: "バレンタイン", en: "Valentine's Day", id: "Hari Valentine" },
    from: "02-10",
    to: "02-14",
  },
  { id: "hina", name: { ja: "ひな祭り", en: "Doll Festival", id: "Festival Boneka" }, from: "03-01", to: "03-03" },
  { id: "whiteday", name: { ja: "ホワイトデー", en: "White Day", id: "White Day" }, from: "03-14", to: "03-14" },
  { id: "hanami", name: { ja: "お花見", en: "Cherry blossoms", id: "Bunga sakura" }, from: "03-25", to: "04-10" },
  { id: "kodomo", name: { ja: "こどもの日", en: "Children's Day", id: "Hari Anak" }, from: "05-01", to: "05-05" },
  { id: "tsuyu", name: { ja: "梅雨", en: "Rainy season", id: "Musim hujan" }, from: "06-08", to: "06-30" },
  { id: "tanabata", name: { ja: "七夕", en: "Tanabata", id: "Tanabata" }, from: "07-01", to: "07-07" },
  { id: "obon", name: { ja: "お盆", en: "Obon", id: "Obon" }, from: "08-13", to: "08-16" },
  {
    id: "merdeka",
    name: { ja: "インドネシア独立記念日", en: "Indonesian Independence Day", id: "HUT RI" },
    from: "08-17",
    to: "08-17",
  },
  {
    id: "summer",
    name: { ja: "夏祭り", en: "Summer festival", id: "Festival musim panas" },
    from: "07-20",
    to: "08-31",
  },
  { id: "tsukimi", name: { ja: "お月見", en: "Moon viewing", id: "Melihat bulan" }, from: "09-15", to: "09-25" },
  { id: "halloween", name: { ja: "ハロウィン", en: "Halloween", id: "Halloween" }, from: "10-25", to: "10-31" },
  { id: "momiji", name: { ja: "紅葉", en: "Autumn leaves", id: "Daun musim gugur" }, from: "11-10", to: "11-25" },
  { id: "christmas", name: { ja: "クリスマス", en: "Christmas", id: "Natal" }, from: "12-15", to: "12-25" },
  { id: "omisoka", name: { ja: "大みそか", en: "New Year's Eve", id: "Malam Tahun Baru" }, from: "12-29", to: "12-31" },
];

const pad = (n: number) => String(n).padStart(2, "0");
const monthDay = (d: Date) => `${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

export function eventOn(d: Date): DayEvent | null {
  const md = monthDay(d);
  return EVENTS.find((e) => (e.from <= e.to ? md >= e.from && md <= e.to : md >= e.from || md <= e.to)) ?? null;
}

export function seasonOf(d: Date): Season {
  const m = d.getMonth() + 1;
  return m >= 3 && m <= 5 ? "spring" : m >= 6 && m <= 8 ? "summer" : m >= 9 && m <= 11 ? "autumn" : "winter";
}

interface Pickable {
  id: string;
  event?: string;
  season?: Season;
  /** false: never chosen by chance (the outfit of a day, the animation of waking up) */
  random?: boolean;
}

const one = <T>(list: T[], rand: () => number): T | undefined => list[Math.floor(rand() * list.length)];

/** The outfit for the day: on a day of an event one of its outfits; else one of the season (or of every
 * season), not ``not`` (the one she wears) when there is another. */
export function pickOutfit<T extends Pickable>(list: T[], d: Date, rand: () => number = Math.random, not?: string): T {
  const ev = eventOn(d);
  const day = ev ? list.filter((o) => o.event === ev.id) : [];
  const season = seasonOf(d);
  const usual = list.filter((o) => !o.event && o.random !== false && (!o.season || o.season === season));
  const pool = day.length ? day : usual;
  const other = pool.filter((o) => o.id !== not);
  const found = one(other.length ? other : pool, rand) ?? list[0];
  if (!found) throw new Error("no outfits");
  return found;
}

/** Does she wear the right kind of outfit for this day (an event outfit only on its day)? */
export function fitsDay(o: Pickable, d: Date): boolean {
  const ev = eventOn(d);
  return ev ? o.event === ev.id : !o.event;
}

/** An animation by chance: on a day of an event mostly (``share``) one of the day. */
export function pickAction<T extends Pickable>(list: T[], d: Date, rand: () => number = Math.random, share = 0.6): T {
  const ev = eventOn(d);
  const day = ev ? list.filter((a) => a.event === ev.id) : [];
  const usual = list.filter((a) => !a.event && a.random !== false);
  const found = day.length && rand() < share ? one(day, rand) : one(usual, rand);
  if (!found) throw new Error("no actions");
  return found;
}
