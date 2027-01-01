// Node verification for docs/index.html + docs/demo.bmr:
// JS syntax, .bmr parser (125 records / 2 keyframes), avcC + AVCC validity.
import { readFileSync, writeFileSync } from "node:fs";
import { execSync } from "node:child_process";

const html = readFileSync(new URL("../docs/index.html", import.meta.url), "utf8");
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
writeFileSync("/tmp/bmirror-demo-ui.js", script);
execSync("node --check /tmp/bmirror-demo-ui.js");
console.log("JS SYNTAX OK");

const fns = ["splitNals", "findSps", "makeDescription", "toAvcc", "parseBmr"]
  .map((name) => script.match(new RegExp("function " + name + "\\([\\s\\S]*?\\n\\}\\n"))[0])
  .join("\n");
const { parseBmr, findSps, makeDescription, toAvcc } = eval(
  fns + ";({parseBmr,findSps,makeDescription,toAvcc})"
);

const raw = readFileSync(new URL("../docs/demo.bmr", import.meta.url));
const stream = parseBmr(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength));
const keyframes = stream.records.filter((r) => r.flags & 2).length;
const configs = stream.records.filter((r) => r.flags & 1);
console.log(`bmr ${stream.width}x${stream.height} records=${stream.records.length} keyframes=${keyframes} configs=${configs.length} bytes=${stream.bytes}`);
if (stream.records.length !== 125) throw new Error("expected 125 records");
if (keyframes !== 2) throw new Error("expected 2 keyframes");
if (stream.bytes !== 320955) throw new Error("expected 320955 bytes");

const codec = findSps(configs[0].payload);
const desc = makeDescription(configs[0].payload);
console.log(`codec=${codec} avcC len=${desc.length} avcC[0]=${desc[0]}`);
if (codec !== "avc1.42C029") throw new Error("unexpected codec " + codec);
if (!desc || desc[0] !== 1) throw new Error("bad avcC description");

let checked = 0;
for (const rec of stream.records) {
  if (rec.flags & 1) continue;
  const avcc = toAvcc(rec.payload);
  if (!avcc.length) throw new Error("empty AVCC chunk");
  let at = 0;
  while (at < avcc.length) {
    const len = new DataView(avcc.buffer, avcc.byteOffset).getUint32(at);
    if (len === 0 || at + 4 + len > avcc.length) throw new Error("bad NAL length " + len);
    const type = avcc[at + 4] & 31;
    if (type !== 1 && type !== 5) throw new Error("unexpected NAL type " + type);
    at += 4 + len;
  }
  if (at !== avcc.length) throw new Error("AVCC walk mismatch");
  checked++;
}
console.log(`AVCC OK chunks=${checked}`);
console.log("DEMO VERIFY PASS");
