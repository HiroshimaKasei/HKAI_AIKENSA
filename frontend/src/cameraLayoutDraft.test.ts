// Run with `npm test` (node --test): what the camera sets become when another number of cameras is chosen.
import assert from "node:assert/strict";
import { test } from "node:test";
import { chooseCameras, type Draft, dropped, fitting, type Known, setCount, type SetDraft, squareFromLength, tooMany } from "./cameraLayoutDraft.ts";

const boards = [
  { key: "a3", cameras: [1, 1] },
  { key: "a1", cameras: [1, 2] },
  { key: "row5", cameras: [3, 5] },
  { key: "row8", cameras: [3, 8] },
];
const known: Known = {
  boards,
  suggested: ["a3", "a1", "row5", "row5", "row5", "row8", "row8", "row8"],
  usedNames: ["default"],
};
const ALL = boards.map((b) => b.key);
const cams = (n: number) => Array.from({ length: n }, (_, i) => `cam${i + 1}`);
const main = (n: number, board: string, parts = 0): SetDraft => ({
  name: "default",
  label: "",
  cameras: cams(n),
  board,
  square_mm: 28.1,
  parts,
  boards: parts ? (board.startsWith("row") ? ["row5", "row8"] : [board]) : ALL,
});
const pc = (...sets: SetDraft[]): Draft => ({ ids: cams(sets[0]!.cameras.length), names: {}, sets });
const short = (d: Draft) => d.sets.map((s) => `${s.name}:${s.cameras.length}:${s.board}`);

test("without parts the main set follows the number and takes the board for it", () => {
  const saved = pc(main(2, "a1"));
  for (const [n, board] of [
    [1, "a3"],
    [3, "row5"],
    [5, "row5"],
    [8, "row8"],
  ] as const) {
    const d = setCount(saved, saved, n, known);
    assert.deepEqual(short(d), [`default:${n}:${board}`]);
    assert.equal(d.sets[0]!.square_mm, null); // another board: its own size
  }
  assert.deepEqual(setCount(setCount(saved, saved, 5, known), saved, 2, known).sets, saved.sets); // and back
});

test("a 2-camera set with parts stays, the new cameras get a set of their own", () => {
  const saved = pc(main(2, "a1", 12));
  let d = setCount(saved, saved, 4, known);
  assert.deepEqual(short(d), ["default:2:a1", "set2:4:row5"]);
  assert.deepEqual(d.sets[0], saved.sets[0]);
  d = setCount(d, saved, 7, known); // counted on: still one added set
  assert.deepEqual(short(d), ["default:2:a1", "set2:7:row8"]);
  assert.deepEqual(short(setCount(d, saved, 2, known)), ["default:2:a1"]);
  const other = setCount(saved, saved, 3, { ...known, usedNames: ["default", "set2"] });
  assert.equal(other.sets[1]!.name, "set3"); // a name parts or calibrations still use is not given again
});

test("a row with parts grows in place: the long boards have the same canvas", () => {
  const saved = pc(main(3, "row5", 5));
  assert.deepEqual(short(setCount(saved, saved, 5, known)), ["default:5:row5"]);
  assert.equal(setCount(saved, saved, 5, known).sets[0]!.square_mm, 28.1); // the same print
  assert.deepEqual(short(setCount(saved, saved, 8, known)), ["default:8:row8"]);
  assert.deepEqual(short(setCount(saved, saved, 2, known)), ["default:2:row5"]); // fewer: nothing moves
});

test("other sets lose the cameras that go and get them back", () => {
  const rear: SetDraft = { ...main(4, "row5"), name: "rear", cameras: ["cam5", "cam6", "cam7", "cam8"] };
  const saved: Draft = { ids: cams(8), names: {}, sets: [main(4, "row5", 1), rear] };
  let d = setCount(saved, saved, 6, known);
  assert.deepEqual(d.sets[1]!.cameras, ["cam5", "cam6"]);
  assert.equal(d.sets[1]!.board, "a1");
  d = setCount(d, saved, 4, known);
  assert.deepEqual(d.sets[1]!.cameras, []);
  assert.deepEqual(d.sets.map(dropped), [false, true]); // taken out when it is saved
  assert.equal(dropped(chooseCameras(rear, [], known)), false); // emptied by hand: to be filled
  assert.deepEqual(setCount(d, saved, 8, known).sets, saved.sets);
});

test("cameras chosen by hand", () => {
  const s = chooseCameras(main(2, "a1"), cams(3), known);
  assert.equal(s.board, "row5");
  assert.deepEqual(fitting(s, 3, known).map((b) => b.key), ["row5", "row8"]);
  assert.equal(chooseCameras(main(2, "a1", 3), cams(3), known).board, "a1"); // parts: no other canvas
  assert.deepEqual(fitting(main(2, "a1", 3), 3, known), []);
});

test("more cameras than the board covers: only what already runs like that is accepted", () => {
  const old = main(4, "a1", 23); // made before there were long boards
  assert.equal(tooMany(old, old, known), false);
  assert.equal(tooMany(chooseCameras(old, cams(3), known), old, known), false);
  assert.equal(tooMany(chooseCameras(old, cams(5), known), old, known), true);
  assert.equal(tooMany(chooseCameras(main(2, "a1", 3), cams(3), known), main(2, "a1", 3), known), true);
  assert.equal(tooMany(chooseCameras(main(2, "a1"), cams(3), known), main(2, "a1"), known), false); // takes row5
});

test("a square from a length over many squares keeps 2.5 m right to 0.01 mm", () => {
  assert.equal(squareFromLength(80, 2400), 30);
  assert.equal(squareFromLength(80, 2401.5), 30.0188);
  assert.ok(Math.abs(squareFromLength(80, 2401.5)! * 83 - (2401.5 / 80) * 83) < 0.01);
  assert.equal(squareFromLength(0, 2400), null);
  assert.equal(squareFromLength(80, 0), null);
});
