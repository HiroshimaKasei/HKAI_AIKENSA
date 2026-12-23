/** The AGC machine (branch agc) and the 2-camera line share the engineer manual. Parts for one of them stand between
 * marker lines: `<!-- agc -->` or `<!-- line -->`, up to `<!-- end -->`. The same rule in the backend:
 * assistant/manual.py for_machine (あい-ちゃん and agents read the manual too). */
export function forMachine(md: string, agc: boolean): string {
  return md
    .replace(/\r\n/g, "\n")
    .replace(/^<!-- (agc|line) -->\n([\s\S]*?)^<!-- end -->\n?/gm, (_, machine: string, text: string) =>
      (machine === "agc") === agc ? text : "",
    );
}
