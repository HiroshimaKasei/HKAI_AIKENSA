import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import test from "node:test";
import { forMachine } from "./machine.ts";

const HELP = import.meta.dirname;
const PUBLIC = join(HELP, "..", "..", "public", "manual");
const read = (f: string) => readFileSync(join(HELP, f), "utf8");
const LANGS = ["ja", "en", "id"];
const ids = (md: string) => [...md.matchAll(/^#{2,3} .*\{#([\w-]+)\}/gm)].map((m) => m[1]!);
// the texts a machine shows: [name, text per language, folder of its pictures]
const manuals = [false, true].flatMap((agc) => [
  { agc, name: agc ? "worker.agc" : "worker" },
  { agc, name: "engineer" },
]);

test("a part between markers is for one machine only", () => {
  const md = "a\n<!-- agc -->\nb\n<!-- end -->\n<!-- line -->\nc\n<!-- end -->\nd\n";
  assert.equal(forMachine(md, true), "a\nb\nd\n");
  assert.equal(forMachine(md, false), "a\nc\nd\n");
  assert.equal(forMachine(md.replace(/\n/g, "\r\n"), true), "a\nb\nd\n");
});

for (const { agc, name } of manuals) {
  test(`${name} (${agc ? "AGC" : "2 cameras"}): markers, sections, links and pictures`, () => {
    const texts = LANGS.map((l) => forMachine(read(`${name}.${l}.md`), agc));
    for (const [i, md] of texts.entries()) {
      const where = `${name}.${LANGS[i]}`;
      assert.ok(!md.includes("<!--"), `${where}: a marker is left over`);
      const own = ids(md);
      assert.equal(new Set(own).size, own.length, `${where}: a section id twice`);
      assert.deepEqual(own, ids(texts[0]!), `${where}: other sections than ja`);
      for (const [, id] of md.matchAll(/\]\(#([\w-]+)\)/g)) assert.ok(own.includes(id!), `${where}: no section #${id}`);
      const folder = join(PUBLIC, agc ? "agc" : "", LANGS[i]!);
      for (const [, f] of md.matchAll(/\]\(img\/([\w-]+\.jpg)/g))
        assert.ok(existsSync(join(folder, f!)), `${where}: no picture ${f} (scripts/manual.mjs)`);
    }
  });
}

test("no AGC picture without a place in the manual", () => {
  const used = ["worker.agc", "engineer"].map((n) => forMachine(read(`${n}.ja.md`), true)).join("");
  for (const f of readdirSync(join(PUBLIC, "agc", "ja"))) assert.ok(used.includes(`img/${f}`), `${f} is not used`);
});
