import { execFileSync, execSync } from "node:child_process";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
const APK = process.argv[2], ID = "io.github.s11901963_spec.nexora", steps = [], big = { encoding: "utf8", maxBuffer: 2e8 }; mkdirSync("report", { recursive: true });
const adb = (...a) => execFileSync("adb", a, big), sh = (c) => adb("shell", c), sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
const picture = (name) => writeFileSync(`report/${name}.png`, execFileSync("adb", ["exec-out", "screencap", "-p"], { maxBuffer: 2e8 }));
const top = () => /(?:ResumedActivity|topResumedActivity)[:=][^\n]*/.exec(sh("dumpsys activity activities"))?.[0] ?? "";
async function wait(what, f, ms = 20000) { const end = Date.now() + ms; let last; for (;;) { try { const v = await f(); if (v) return v; last = v; } catch (e) { last = e.message; } if (Date.now() > end) throw new Error(`${what}: not within ${ms / 1000} s (${String(last).slice(0, 200)})`); await sleep(400); } }

/** The page inside the app, asked through the tools every WebView of a test phone opens. */
let socket, count = 0, port = 9300; const waiting = new Map(), said = [];
async function attach() {
  socket?.close(); socket = null; const pid = await wait("the app runs", () => sh(`pidof ${ID}`).trim()); port++; adb("forward", `tcp:${port}`, `localabstract:webview_devtools_remote_${pid.split(" ")[0]}`);
  const target = await wait("its window answers", async () => (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find((t) => t.type === "page" && /^https:/.test(t.url)), 40000);
  await new Promise((ok, no) => { socket = new WebSocket(target.webSocketDebuggerUrl); socket.onopen = ok; socket.onerror = () => no(new Error("no way in")); socket.onmessage = ({ data }) => { const m = JSON.parse(data); if (m.method === "Runtime.consoleAPICalled") said.push(m.params.args.map((a) => a.value ?? a.description ?? "").join(" ").slice(0, 300)); else if (m.method === "Log.entryAdded") said.push(`${m.params.entry.level}: ${m.params.entry.text} ${m.params.entry.url ?? ""}`.slice(0, 300)); else if (m.method === "Runtime.exceptionThrown") said.push("thrown: " + (m.params.exceptionDetails.exception?.description ?? m.params.exceptionDetails.text).slice(0, 400)); waiting.get(m.id)?.(m); waiting.delete(m.id); }; });
  for (const method of ["Runtime.enable", "Log.enable"]) socket.send(JSON.stringify({ id: ++count, method }));
}
const page = async (js) => { const id = ++count, m = await new Promise((ok, no) => { waiting.set(id, ok); setTimeout(() => no(new Error("the page did not answer")), 60000); socket.send(JSON.stringify({ id, method: "Runtime.evaluate", params: { expression: `(async () => { ${js} })()`, awaitPromise: true, returnByValue: true, userGesture: true } })); }); if (m.result?.exceptionDetails) throw new Error(m.result.exceptionDetails.exception?.description ?? "wrong"); return m.result?.result?.value; };
const see = (sel, ms) => wait(`“${sel}” on the page`, () => page(`return !!document.querySelector(${JSON.stringify(sel)})`), ms);
const api = (method, path, body) => page(`const r = await fetch("/api/v1${path}", { method: "${method}", headers: { "content-type": "application/json", "x-nexora-client": "web" }${body ? `, body: ${JSON.stringify(JSON.stringify(body))}` : ""} }); const t = await r.text(); if (!r.ok) throw new Error(r.status + " " + t.slice(0, 200)); return t ? JSON.parse(t) : null`);
/** A button of the phone itself, found by its words or its name. */
function button(...words) { sh("uiautomator dump /sdcard/u.xml >/dev/null 2>&1"); const x = sh("cat /sdcard/u.xml"); for (const w of words) { const m = [...x.matchAll(/<node [^>]*>/g)].map((n) => n[0]).find((n) => n.includes(`text="${w}"`) || n.includes(`resource-id="${w}"`)); const b = m && /bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"/.exec(m); if (b) return [(+b[1] + +b[3]) / 2, (+b[2] + +b[4]) / 2].map(Math.round); } return null; }
const press = async (...words) => { const at = await wait(`the button “${words[0]}”`, () => button(...words), 25000); sh(`input tap ${at[0]} ${at[1]}`); await sleep(700); };
const ALLOW = ["com.android.permissioncontroller:id/permission_allow_foreground_only_button", "com.android.permissioncontroller:id/permission_allow_button", "While using the app", "Allow"];
const start = async () => { sh(`am start -W -n ${ID}/nexora.Main`); await attach(); }, back = async () => { sh("input keyevent 4"); await sleep(900); };
async function step(name, f) { const at = Date.now(); try { const note = await f(); steps.push({ step: name, ok: true, seconds: Math.round((Date.now() - at) / 100) / 10, note: note ?? "" }); console.log("ok  ", name, note ?? ""); } catch (e) { steps.push({ step: name, ok: false, seconds: Math.round((Date.now() - at) / 100) / 10, note: String(e.message ?? e).slice(0, 700) }); console.log("LOST", name, e.message ?? e); try { picture(`lost-${steps.length}`); } catch { /* no picture either */ } } }


sh("setprop log.tag.nexora DEBUG"); adb("install", "-r", APK); await start(); await see(".ia-two");
const code = await page("return document.querySelector('script[src*=bridge]').src.replace('bridge.js', '')"), eng = await page(`return (await (await fetch("${code}worker.mjs")).text()).match(/engine\\/[0-9a-f]{12}\\//)[0]`); console.log(code, eng);
const probe = (name, make) => page(`const out = []; let w; try { ${make} } catch (e) { return "threw " + e.message; } w.onmessage = (e) => out.push("message " + JSON.stringify(e.data).slice(0, 160)); w.onerror = (e) => out.push("error " + (e.message || "no words")); w.onmessageerror = () => out.push("messageerror"); await new Promise((ok) => setTimeout(ok, 7000)); w.terminate(); return out.slice(0, 5).join(" | ") || "nothing"`).then((r) => console.log(`${name}: ${r}`), (e) => console.log(`${name}: LOST ${e.message}`));
async function all(when) {
  console.log("====", when, await page("return navigator.onLine"));
  console.log("page fetch:", await page(`const t = performance.now(); const r = await fetch("${code}worker.mjs"); const s = (await r.text()).length; return r.status + " " + s + " " + Math.round(performance.now() - t) + " ms " + r.headers.get("content-type")`).catch((e) => e.message));
  await probe("blob classic, says hi", `w = new Worker(URL.createObjectURL(new Blob(["postMessage('hi')"], { type: "text/javascript" })));`);
  await probe("blob classic, fetches contents.json", `w = new Worker(URL.createObjectURL(new Blob(["fetch('${code}contents.json').then((r) => r.text().then((t) => postMessage([r.status, t.length])), (e) => postMessage('no: ' + e.message))"], { type: "text/javascript" })));`);
  await probe("blob classic, fetches the wasm", `w = new Worker(URL.createObjectURL(new Blob(["const t = Date.now(); fetch('" + location.origin + "/wonba/${eng}pyodide.asm.wasm').then((r) => r.arrayBuffer().then((b) => postMessage([r.status, b.byteLength, Date.now() - t, r.headers.get('content-type')])), (e) => postMessage('no: ' + e.message))"], { type: "text/javascript" })));`);
  await probe("blob module, imports pyodide.mjs", `w = new Worker(URL.createObjectURL(new Blob(["import { loadPyodide } from '" + location.origin + "/wonba/${eng}pyodide.mjs'; postMessage(typeof loadPyodide)"], { type: "text/javascript" })), { type: "module" });`);
  await probe("classic worker from a file", `w = new Worker("${code}bridge.js");`);
  await probe("module worker from a file", `w = new Worker("${code}worker.mjs", { type: "module" });`);
  await probe("module worker from a file, told to start", `w = new Worker("${code}worker.mjs", { type: "module" }); w.postMessage({ kind: "start", practice: true, fresh: false, relay: "" });`);
  await probe("blob module that imports the worker, told to start", `w = new Worker(URL.createObjectURL(new Blob(["import '${code}worker.mjs';"], { type: "text/javascript" })), { type: "module" }); w.postMessage({ kind: "start", practice: true, fresh: false, relay: "" });`);
}
await all("online"); sh("cmd connectivity airplane-mode enable"); await sleep(2500); await all("offline"); console.log(said.slice(-30).join("\n")); process.exit(0);
