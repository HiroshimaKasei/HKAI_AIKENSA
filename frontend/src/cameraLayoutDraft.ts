// 設定 → カメラ: what the camera sets become while another number of cameras is chosen (nothing is saved here).
// The rule: parts made so far go on working. A set that parts use keeps its board, or takes one with the same canvas
// (the long boards); if there is none for the new number, the set stays as it is and a new one takes all cameras.

export type Board = { key: string; cameras: number[] };
export type SetDraft = {
  name: string;
  label: string;
  cameras: string[];
  board: string | null; // key; null = set by hand in the station file
  square_mm: number | null;
  parts: number; // parts and layouts cut from it
  boards: string[]; // boards it can take
  auto?: boolean; // added because the main set was kept for its parts
  edited?: boolean; // its cameras were chosen by hand
};
export type Draft = { ids: string[]; names: Record<string, string>; sets: SetDraft[] };
export type Known = { boards: Board[]; suggested: (string | null)[]; usedNames: string[] };

/** The next free id "camN" / "setN" (never one in use: calibration files carry the name). */
export const free = (prefix: string, used: string[], from: number) => {
  let n = from;
  while (used.includes(`${prefix}${n}`)) n++;
  return `${prefix}${n}`;
};

/** Boards of a set that are made for ``n`` cameras, the shortest first. */
export const fitting = (set: Pick<SetDraft, "boards">, n: number, known: Known) =>
  known.boards
    .filter((b) => set.boards.includes(b.key) && b.cameras[0]! <= n && n <= b.cameras[1]!)
    .sort((a, b) => a.cameras[1]! - b.cameras[1]!);

/** A set whose cameras all go with the smaller number: it is taken out (the main set never is). */
export const dropped = (set: SetDraft) => set.name !== "default" && !set.edited && set.cameras.length === 0;

/** More cameras than the board of the set covers (what already runs like that is left alone). */
export function tooMany(set: SetDraft, saved: SetDraft | undefined, known: Known): boolean {
  const own = known.boards.find((b) => b.key === set.board);
  const n = set.cameras.length;
  if (saved && saved.board === set.board && n <= saved.cameras.length) return false;
  return own ? n > own.cameras[1]! : false;
}

/** The board of a set that has ``n`` cameras now. */
function boardFor(set: SetDraft, n: number, known: Known): string | null {
  if (set.parts === 0) return known.suggested[n - 1] ?? set.board;
  const own = known.boards.find((b) => b.key === set.board);
  if (!own || n <= own.cameras[1]!) return set.board; // fewer cameras: the same board, nothing moves
  return fitting(set, n, known)[0]?.key ?? set.board;
}

const withCameras = (set: SetDraft, cameras: string[], known: Known): SetDraft => {
  if (cameras.length === set.cameras.length) return { ...set, cameras };
  const board = cameras.length ? boardFor(set, cameras.length, known) : set.board;
  return { ...set, cameras, board, square_mm: board === set.board ? set.square_mm : null };
};

/** Another number of cameras. ``saved``: the sets as they are now on this PC. */
export function setCount(draft: Draft, saved: Draft, n: number, known: Known): Draft {
  const ids = draft.ids.slice(0, n);
  while (ids.length < n) ids.push(free("cam", ids, ids.length + 1));
  const base = saved.sets[0]!;
  const all = base.cameras.length === saved.ids.length; // the main set is "all cameras": it follows the number
  const sets: SetDraft[] = [];
  for (const [i, s] of draft.sets.entries()) {
    if (s.auto) continue;
    const before = saved.sets.find((x) => x.name === s.name);
    if (s.edited || (i > 0 && !before)) {
      sets.push(withCameras(s, s.cameras.filter((c) => ids.includes(c)), known));
    } else if (i > 0) {
      sets.push({ ...withCameras(before!, before!.cameras.filter((c) => ids.includes(c)), known), label: s.label });
    } else if (!all) {
      sets.push({ ...withCameras(base, base.cameras.filter((c) => ids.includes(c)), known), label: s.label });
    } else {
      const own = known.boards.find((b) => b.key === base.board);
      const grows = n > base.cameras.length && base.parts > 0;
      const room = (own && n <= own.cameras[1]!) || fitting(base, n, known).length > 0;
      const kept = grows && !room;
      sets.push({ ...(kept ? base : withCameras(base, ids, known)), label: s.label });
      if (kept)
        sets.push({
          name: free("set", [...known.usedNames, ...draft.sets.filter((x) => !x.auto).map((x) => x.name)], 2),
          label: "",
          cameras: ids,
          board: known.suggested[n - 1] ?? null,
          square_mm: null,
          parts: 0,
          boards: known.boards.map((b) => b.key),
          auto: true,
        });
    }
  }
  return { ids, names: Object.fromEntries(ids.map((c) => [c, draft.names[c] ?? saved.names[c] ?? ""])), sets };
}

/** The cameras of one set chosen by hand: its board follows their number. */
export const chooseCameras = (set: SetDraft, cameras: string[], known: Known): SetDraft => ({
  ...withCameras(set, cameras, known),
  edited: true,
  auto: false,
});

/** Size of one printed square from a length measured over many of them (4 decimals: 0.01 mm on 83 squares). */
export const squareFromLength = (squares: number, mm: number): number | null =>
  Number.isInteger(squares) && squares > 0 && mm > 0 ? Math.round((mm / squares) * 1e4) / 1e4 : null;
