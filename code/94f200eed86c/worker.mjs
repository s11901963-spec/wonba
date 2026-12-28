/** Runs NEXORA's own Python beside the page, so the interface stays smooth while it works. */
import { loadPyodide } from "../../engine/e8c0a9657b9c/pyodide.mjs";

const code = new URL("./", import.meta.url).href, here = new URL("../../engine/e8c0a9657b9c/", import.meta.url).href, say = (stage, share = 0) => postMessage({ kind: "stage", stage, share });

/** Everything arrives as plain files. Python wants its library as one archive, so it is put together here. */
const TABLE = Uint32Array.from({ length: 256 }, (_, n) => { for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1; return n; });
function archive(files) {
  const text = new TextEncoder(), parts = [], index = []; let at = 0;
  for (const [name, body] of files) {
    const n = text.encode(name), d = typeof body === "string" ? text.encode(body) : body; let c = -1; for (let i = 0; i < d.length; i++) c = TABLE[(c ^ d[i]) & 255] ^ (c >>> 8); c = (c ^ -1) >>> 0;
    const head = new DataView(new ArrayBuffer(30)), entry = new DataView(new ArrayBuffer(46));
    head.setUint32(0, 0x04034b50, true); head.setUint16(4, 20, true); head.setUint16(6, 0x800, true); head.setUint16(12, 0x5a21, true); head.setUint32(14, c, true); head.setUint32(18, d.length, true); head.setUint32(22, d.length, true); head.setUint16(26, n.length, true);
    entry.setUint32(0, 0x02014b50, true); entry.setUint16(4, 20, true); entry.setUint16(6, 20, true); entry.setUint16(8, 0x800, true); entry.setUint16(14, 0x5a21, true); entry.setUint32(16, c, true); entry.setUint32(20, d.length, true); entry.setUint32(24, d.length, true); entry.setUint16(28, n.length, true); entry.setUint32(42, at, true);
    parts.push(new Uint8Array(head.buffer), n, d); index.push(new Uint8Array(entry.buffer), n); at += 30 + n.length + d.length;
  }
  const size = index.reduce((a, p) => a + p.length, 0), end = new DataView(new ArrayBuffer(22)); end.setUint32(0, 0x06054b50, true); end.setUint16(8, files.length, true); end.setUint16(10, files.length, true); end.setUint32(12, size, true); end.setUint32(16, at, true);
  const out = new Uint8Array(at + size + 22); let to = 0; for (const p of [...parts, ...index, new Uint8Array(end.buffer)]) { out.set(p, to); to += p.length; } return out;
}

let have = 0, all = 1;
const pause = (ms) => new Promise((ok) => setTimeout(ok, ms)), raw = self.fetch.bind(self);
/** A free host now and then answers one of many requests with “busy”, and a phone's connection drops for a second. Neither is a
 *  reason to give up: the same file is asked for again, each time a little later. A file that is not there is not asked for again. */
async function fetched(address, init, read = (a) => a) {
  for (let turn = 0; ; turn++) {
    let why; try { const answer = await raw(address, init); if (answer.ok) return await read(answer); why = new Error(`${String(address).split("/").pop()}: ${answer.status}`); why.final = answer.status < 500 && ![408, 425, 429].includes(answer.status); } catch (e) { why = e; }
    if (why.final || turn >= 6) throw why; await pause(Math.min(8000, 350 * 2 ** turn) * (0.7 + 0.6 * Math.random()));
  }
}
/** Six downloads at a time; asking for all at once is what makes a free host say “busy”. */
let open = 0; const queue = [];
const turn = async (work) => { if (open >= 6) await new Promise((ok) => queue.push(ok)); open++; try { return await work(); } finally { open--; queue.shift()?.(); } };
/** Download with progress, as the first visit takes a moment. */
const get = (name, from = here) => turn(() => {
  let mine = 0; // what this file has brought so far: taken back if it has to start again
  return fetched(from + name, undefined, async (answer) => {
    have -= mine; mine = 0; const parts = [];
    for (const reader = answer.body.getReader(); ;) { const { done, value } = await reader.read(); if (done) break; parts.push(value); mine += value.length; have += value.length; say("download", 0.02 + 0.6 * Math.min(1, have / all)); }
    const out = new Uint8Array(mine); let at = 0; for (const p of parts) { out.set(p, at); at += p.length; } return out;
  });
});
const words = async (name, from) => JSON.parse(new TextDecoder().decode(await get(name, from)));

const PASSED = new Set(["accept", "content-type", "authorization", "x-goog-api-key", "x-api-key", "anthropic-version", "anthropic-dangerous-direct-browser-access"]);
let host, py, keep = false, asked = 0; const thinking = new Map();
/** The program showing this page may lend its model; the question goes out through the page and the answer comes back here. */
globalThis.nexora_think = (text) => new Promise((ok) => { const id = ++asked; thinking.set(id, ok); postMessage({ kind: "think", id, text }); });
/** The files can arrive before anybody has said who they are. The platform itself opens in the room of their factory. */
let come; const arrives = new Promise((ok) => { come = ok; });
async function start({ practice, fresh, relay, who }) {
  say("download", 0.02);
  const contents = await fetched(code + "contents.json", undefined, (a) => a.json()); all = contents.wasm + Object.values(contents.files).reduce((a, n) => a + n, 0);
  const library = words("python.json").then((f) => archive(Object.entries(f))), sources = Promise.all([words("packages.json"), words("nexora.json", code)]).then(([a, b]) => ({ ...a, ...b })), native = Promise.all(Object.entries(contents.native).map(async ([to, from]) => [to, await get(from)]));
  library.catch(() => {}); sources.catch(() => {}); native.catch(() => {});
  const real = raw; // Python's own loader asks for its library by name, and for its program, whose progress is shown too
  self.fetch = async (address, init) => {
    const name = String(address?.url ?? address);
    if (name.endsWith("python_stdlib.zip")) return new Response(await library);
    if (name.endsWith("pyodide-lock.json")) return fetched(address, init);
    if (!name.endsWith("pyodide.asm.wasm")) return real(address, init);
    const answer = await fetched(address, init); if (!answer.body) return answer;
    const [a, b] = answer.body.tee(); (async () => { for (const r = b.getReader(); ;) { const { done, value } = await r.read(); if (done) break; have += value.length; say("download", 0.02 + 0.6 * Math.min(1, have / all)); } })().catch(() => {});
    return new Response(a, { headers: { "content-type": "application/wasm" } });
  };
  py = await loadPyodide({ indexURL: here, stdout: () => {}, stderr: (x) => console.debug(x) });
  const site = py.runPython("import site; site.getsitepackages()[0]");
  py.unpackArchive(archive([...Object.entries(await sources), ...(await native)]), "zip", { extractDir: site });
  say("open", 0.65);
  py.FS.mkdirTree("/keep");
  try { // the database is kept in this browser, so the work is still there after closing the page
    py.FS.mount(py.FS.filesystems.IDBFS, {}, "/keep");
    await sync(true); keep = true;
  } catch { keep = false; }
  const roomOf = (name) => (name ? `/keep/${name.replace(/[^a-z0-9]/g, "")}` : "/keep");
  if (fresh !== false) { // one room is emptied; the rooms of other factories lie inside the first one, and stay
    const empty = (dir, all) => { for (const f of py.FS.readdir(dir)) { const p = `${dir}/${f}`; if (f.startsWith(".")) continue; if (!py.FS.isDir(py.FS.stat(p).mode)) py.FS.unlink(p); else if (all || !/^room[a-z0-9]+$/.test(f)) { empty(p, true); py.FS.rmdir(p); } } };
    try { if (fresh === "*") empty("/keep", true); else empty(roomOf(fresh), !!fresh); } catch { /* there was nothing in it */ } if (keep) await sync(false).catch(() => {});
  }
  if (!who) { say("waits", 0.7); who = await arrives; }
  const at = roomOf(who.room); py.FS.mkdirTree(at);
  globalThis.nexora_who = who.email ? { email: who.email, job: who.job, factory: who.factory } : null;
  const room = { memory: 0, storage: 0, stored: 0 };
  const look = async () => { room.memory = py._module.HEAP8.length; try { const e = await navigator.storage.estimate(); room.storage = e.quota ?? 0; room.stored = e.usage ?? 0; } catch { /* the browser does not say */ } };
  await look(); setInterval(look, 5000);
  globalThis.nexora_facts = () => ({ ...room });
  globalThis.nexora_say = (stage) => say(stage, { platform: 0.72, start: 0.88, ready: 1 }[stage] ?? 0.9);
  globalThis.nexora_tell = (text) => postMessage({ kind: "live", text });
  globalThis.nexora_fetch = async (method, url, headers, body) => {
    const plain = Object.fromEntries(Object.entries(headers).filter(([k]) => PASSED.has(k.toLowerCase())));
    const answer = await fetch(url, { method, headers: plain, body: method === "GET" || method === "HEAD" ? undefined : body, signal: AbortSignal.timeout(method === "POST" ? 150000 : 30000), credentials: "omit", referrerPolicy: "no-referrer" });
    const reader = answer.body?.getReader(); // read piece by piece, so that words can be shown while they are still being written
    return [answer.status, [...answer.headers.entries()], { next: async () => { const got = reader ? await reader.read() : { done: true }; return got.done ? undefined : got.value; /* undefined is Python's None, null is not */ }, stop: () => { reader?.cancel().catch(() => {}); } }];
  };
  host = await py.runPythonAsync(`
import asyncio, js
from pyodide.ffi import to_js
from nexora.browser.stand_ins import install

async def fetch(method, url, headers, body):
    answer = await js.nexora_fetch(method, url, to_js(headers, dict_converter=js.Object.fromEntries), to_js(body))
    source = answer[2]

    async def pieces():
        try:
            while (piece := await source.next()) is not None:
                yield piece.to_bytes()
        finally:
            source.stop()

    return answer[0], [(x[0], x[1]) for x in answer[1]], pieces()

install(lambda: js.nexora_facts().to_py(), fetch)
from nexora.browser.host import Host
host = Host()
who = js.nexora_who
await host.start("${at}/nexora.db", "${at}", js.nexora_say, practice=${practice ? "True" : "False"}, relay=${JSON.stringify(relay ?? "")}, who=who.to_py() if who else None)
asyncio.ensure_future(host.listen(js.nexora_tell))
host
`);
  setInterval(keepSoon, 12000);
  const shelf = `${site}/nexora/sources/library`; py.FS.mkdirTree(shelf); // the two public datasets that come with NEXORA, once everything else is up
  (async () => { for (const name of contents.library) py.FS.writeFile(`${shelf}/${name}`, new Uint8Array(await fetched(here + "library/" + name, undefined, (a) => a.arrayBuffer()))); })().catch(() => {});
}
const sync = (load) => new Promise((ok, no) => py.FS.syncfs(load, (e) => (e ? no(e) : ok())));
/** What a person has just told is written down within a second, so that a page closed or loaded again loses nothing. One writing at a time. */
let soon = 0, writing = false, again = false;
const keepSoon = () => {
  if (!keep) return; clearTimeout(soon);
  soon = setTimeout(async () => { if (writing) { again = true; return; } writing = true; await sync(false).catch(() => {}); writing = false; if (again) { again = false; keepSoon(); } }, 400);
};

onmessage = async ({ data }) => {
  if (data.kind === "start") { try { await start(data); postMessage({ kind: "ready", keep }); } catch (e) { postMessage({ kind: "failed", text: String(e?.message ?? e).slice(-900) }); } return; }
  if (data.kind === "thought") { thinking.get(data.id)?.([data.how, data.text]); thinking.delete(data.id); return; }
  if (data.kind === "offer") { host?.offer(data.name, globalThis.nexora_think); return; }
  if (data.kind === "enter") { // the first time it opens the platform, later it only changes who is working
    if (!host) { come(data.who); return; }
    try { if (data.who.email) await host.sign_in(data.who.email, data.who.job, data.who.factory); keepSoon(); } catch (e) { console.warn(e); } postMessage({ kind: "entered" }); return;
  }
  if (data.kind === "save") { if (keep) await sync(false).catch(() => {}); postMessage({ kind: "saved" }); return; }
  if (data.kind === "stop") { host?.stop(data.id); return; }
  const { id, method, path, headers, body } = data;
  try {
    const piece = (status, head, content) => { const list = head.toJs(), bytes = content.toJs(); postMessage({ kind: "piece", id, status, headers: list, body: bytes }, [bytes.buffer]); };
    const given = py.toPy(headers), answer = await host.request(method, path, given, py.toPy(body ?? new Uint8Array()), id, piece);
    const [status, back, content] = answer, list = back.toJs(), bytes = content.toJs();
    given.destroy(); back.destroy(); content.destroy(); answer.destroy();
    postMessage({ kind: "answer", id, status, headers: list, body: bytes }, [bytes.buffer]);
    if (method !== "GET" && status < 400) keepSoon();
  } catch (e) { postMessage({ kind: "answer", id, status: 500, headers: [["content-type", "application/json"]], body: new TextEncoder().encode(JSON.stringify({ error: { code: "internal", message: String(e?.message ?? e).slice(-300) } })) }); }
};
