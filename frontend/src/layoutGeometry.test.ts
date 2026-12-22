// `npm test` (node --test): placing the parts of an inspection layout.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { LayoutPart, LayoutPosition } from "@/api/client";
import { addPositions, arranged, boxOf, columnsOf, frameOf, type Placing, type Pt } from "./layoutGeometry.ts";

const part = (id: string, w: number, h: number, x = 0, y = 0) =>
  ({ recipe_id: id, camera_set: "default", rotation: 0, corners: [[x, y], [x + w, y], [x + w, y + h], [x, y + h]] }) as unknown as LayoutPart;
const pos = (id: string, x: number, y: number, rotation = 0) =>
  ({ part: id, camera_set: "default", x, y, rotation, label: null, enabled: true, empty: "ng" }) as LayoutPosition;
const at = (rows: LayoutPosition[]) => rows.map((p) => [p.x, p.y]);
const how = (arrangement: Placing["arrangement"], gap: Placing["gap"] = [null, null], columns = 2): Placing => ({ arrangement, columns, gap });

const A = part("A", 100, 50, 10, 20);
const parts = new Map([["A", A], ["B", part("B", 60, 80)]]);
const partOf = (id: string) => parts.get(id);
const canvas: Pt = [1000, 600];

test("a column, a row and a grid without overlap", () => {
  const rows = [pos("A", 10, 20), pos("A", 0, 0), pos("A", 5, 5)];
  assert.deepEqual(at(arranged(rows, partOf, canvas, how("vertical"))), [[0, 0], [0, 50], [0, 100]]);
  assert.deepEqual(at(arranged(rows, partOf, canvas, how("horizontal"))), [[0, 0], [100, 0], [200, 0]]);
  assert.deepEqual(at(arranged(rows, partOf, canvas, how("grid"))), [[0, 0], [100, 0], [0, 50]]);
  assert.deepEqual(at(arranged(rows, partOf, canvas, how("grid", [150, 70]))), [[0, 0], [150, 0], [0, 70]]);
});

test("different parts share the cell of the largest one", () => {
  const rows = [pos("A", 0, 0), pos("B", 0, 0), pos("A", 0, 0)];
  assert.deepEqual(at(arranged(rows, partOf, canvas, how("vertical"))), [[0, 0], [0, 80], [0, 160]]);
});

test("too many for the canvas: evenly overlapped, never outside", () => {
  const rows = Array.from({ length: 5 }, () => pos("A", 700, 300));
  const out = arranged(rows, partOf, [300, 90], how("horizontal"));
  assert.deepEqual(at(out), [[0, 40], [50, 40], [100, 40], [150, 40], [200, 40]]);
});

test("turned frames keep their distance and stay on the canvas", () => {
  const rows = [pos("A", 0, 0, 30), pos("A", 0, 0, 30)];
  const [a, b] = arranged(rows, partOf, canvas, how("vertical")).map((p) => boxOf(frameOf(p, A)!));
  assert.ok(a![0] >= 0 && a![1] >= 0);
  assert.ok(b![1] >= a![3] - 1);
});

test("added positions start at the part's own place, then behind the last one", () => {
  const of = () => canvas;
  assert.deepEqual(at(addPositions({ positions: [] }, A, 2, of, how("vertical"))), [[10, 20], [10, 70]]);
  const before = { positions: [pos("A", 10, 20), pos("A", 110, 20)] };
  assert.deepEqual(at(addPositions(before, A, 1, of, how("horizontal"))), [[210, 20]]);
  assert.deepEqual(at(addPositions(before, A, 1, of, how("vertical"))), [[110, 70]]);
  assert.deepEqual(at(addPositions(before, A, 2, of, how("grid"))), [[10, 70], [110, 70]]);
});

test("columns", () => {
  assert.equal(columnsOf(how("vertical"), 5), 1);
  assert.equal(columnsOf(how("horizontal"), 5), 5);
  assert.equal(columnsOf(how("grid", [null, null], 3), 2), 2);
  assert.equal(columnsOf(how("grid", [null, null], 3), 0), 1);
});
