{
const $ = s => document.querySelector(s);
const el = (t, txt, cls) => { const e = document.createElement(t); if (txt != null) e.textContent = txt; if (cls) e.className = cls; return e; };
const csrf = () => decodeURIComponent((document.cookie.match(/(?:^|; )wonba_csrf=([^;]+)/) || [])[1] || "");
async function api(path, body) {
  const r = await fetch(path, { method: body ? "POST" : "GET", credentials: "same-origin",
    headers: body ? { "Content-Type": "application/json", "X-CSRF": csrf() } : {}, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({ ok: false, error: "HTTP " + r.status }));
  if (r.status === 401) { location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search); throw new Error(j.error || "login"); }
  if (!r.ok || j.ok === false) throw new Error(j.error || "HTTP " + r.status);
  return j;
}
const strip = s => String(s || "").replace(/\x1b\[[0-9;?]*[A-Za-z]/g, "").replace(/\x1b\][^\x07]*\x07/g, "").replace(/\r(?!\n)/g, "");
const STATE_AR = { QUEUED: "في الانتظار", RUNNING: "قيد التنفيذ", AWAITING_APPROVAL: "بانتظار موافقتك", PAUSED: "متوقفة مؤقتاً",
  COMPLETED: "اكتملت", FAILED: "فشلت", CANCELLED: "أُلغيت" };
const FINAL = new Set(["COMPLETED", "FAILED", "CANCELLED"]);
const S = { devices: [], dev: "", task: null, after: 0, loop: 0, cards: new Map(), toolEls: new Map() };

const say = (t, cls = "") => { const m = el("div", t, "m " + cls); m.dir = "auto"; $("#msgs").append(m); $("#msgs").scrollTop = 1e9; return m; };
function term(text, cls) { const span = el("span", text, cls || ""); $("#term").append(span); $("#term").scrollTop = 1e9; }

function setState(st) {
  $("#state").textContent = st ? STATE_AR[st] || st : "لا توجد مهمة";
  $("#state").className = "chip" + (st === "RUNNING" ? " on" : st === "AWAITING_APPROVAL" || st === "PAUSED" ? " warn" : "");
  const active = st && !FINAL.has(st);
  $("#pause").disabled = !(st === "RUNNING" || st === "AWAITING_APPROVAL");
  $("#resume").disabled = st !== "PAUSED";
  $("#stop").disabled = !active;
}

async function loadDevices() {
  try {
    const { devices } = await api("/api/devices");
    S.devices = devices.filter(d => !d.revoked);
    const sel = $("#dev"), want = S.dev || new URLSearchParams(location.search).get("device") || "";
    sel.replaceChildren(...S.devices.map(d => { const o = el("option", d.name + (d.online ? "" : " (غير متصل)")); o.value = d.id; return o; }));
    if (!S.devices.length) { const o = el("option", "لا توجد أجهزة — اربط جهازاً من صفحة الأجهزة"); o.value = ""; sel.append(o); $("#send").disabled = true; }
    else { sel.value = S.devices.some(d => d.id === want) ? want : S.devices[0].id; $("#send").disabled = false; }
    if (sel.value !== S.dev) { S.dev = sel.value; if (S.dev) loadHistory(); }
    const d = S.devices.find(x => x.id === S.dev);
    $("#conn").textContent = d ? (d.online ? "● الجهاز متصل" : "○ الجهاز غير متصل — شغّل wonba device run") : "—";
    $("#conn").className = "chip" + (d && d.online ? " on" : "");
  } catch (e) { $("#conn").textContent = "✗ " + e.message; }
}
$("#dev").onchange = () => { S.dev = $("#dev").value; loadHistory(); loadDevices(); };

async function loadHistory() {
  const ul = $("#hist"); ul.replaceChildren();
  if (!S.dev) return;
  try {
    const { tasks } = await api(`/api/devices/${encodeURIComponent(S.dev)}/tasks?limit=30`);
    if (!tasks.length) ul.append(el("li", "لا توجد مهام بعد."));
    for (const t of tasks) { const li = el("li", `${STATE_AR[t.status] || t.status} — ${t.text.slice(0, 90)}`, "hist"); li.dir = "auto";
      li.onclick = () => openTask(t.id, t.text); ul.append(li); }
  } catch (e) { ul.append(el("li", "✗ " + e.message)); }
}

function render(ev) {
  const d = ev.data || {};
  switch (ev.type) {
    case "task_status": setState(d.status); break;
    case "term_start": term(`\n▶ ${d.shell || ""} · ${d.backend || ""} · pid ${d.pid ?? "-"} · ${d.cwd || ""}\n$ ${d.command || "(طرفية)"}\n`, "h"); break;
    case "term_output": term(strip(d.data)); break;
    case "term_exit": term(`■ انتهى · كود الخروج ${d.exit_code} · ${d.status || ""}\n`, d.exit_code === 0 ? "x0" : "x1"); break;
    case "tool_start": { const li = el("li", `🔧 ${d.tool} — ${d.summary || ""}`); S.toolEls.set(d.call_id, li); $("#tools").append(li); break; }
    case "tool_end": { const li = S.toolEls.get(d.call_id) || $("#tools").appendChild(el("li"));
      li.textContent = `${d.ok ? "✓" : "✗"} ${d.tool} (${d.status}${d.duration != null ? ", " + d.duration + "s" : ""})${d.error ? " — " + d.error : ""}`; break; }
    case "assistant_message": if (d.text) say(d.text); break;
    case "approval_request": approvalCard(d.approval_id, d.request || {}); break;
    case "approval_resolved": { const c = S.cards.get(d.approval_id); if (c) c.querySelector(".row")?.replaceWith(el("div", d.status === "approved" ? "✓ تمت الموافقة" : "✗ رُفض (" + d.status + ")")); break; }
    case "control_requested": say("طلبت: " + ({ stop: "إيقاف", cancel: "إلغاء", pause: "إيقاف مؤقت", resume: "استئناف" }[d.action] || d.action), "t"); break;
  }
}

function approvalCard(id, req) {
  if (S.cards.has(id)) return;
  const c = el("div", null, "m ap");
  c.append(el("strong", "⚠ موافقة مطلوبة على جهازك: " + (req.tool || "")), el("pre", req.summary || JSON.stringify(req.details || {})),
    el("div", (req.reasons || []).join("، ") + (req.categories ? " [" + req.categories.join(", ") + "]" : "")));
  const row = el("div", null, "row"), y = el("button", "موافقة", "ok"), n = el("button", "رفض", "bad");
  const decide = ok => api(`/api/devices/approvals/${encodeURIComponent(id)}`, { approve: ok }).catch(e => say("✗ " + e.message, "t"));
  y.onclick = () => decide(true); n.onclick = () => decide(false); row.append(y, n); c.append(row);
  S.cards.set(id, c); $("#msgs").append(c); $("#msgs").scrollTop = 1e9;
}

async function follow(taskId, loopId) {
  while (S.loop === loopId) {
    try {
      const r = await api(`/api/devices/tasks/${encodeURIComponent(taskId)}/events?after=${S.after}&wait=${S.sawFinal ? 0 : 20}`);
      if (S.loop !== loopId) return;
      for (const ev of r.events) { S.after = ev.id; render(ev); }
      setState(r.status); S.sawFinal = FINAL.has(r.status);
      if (FINAL.has(r.status) && !r.events.length) { finish(r); return; }
    } catch (e) { say("✗ " + e.message, "t"); await new Promise(z => setTimeout(z, 3000)); }
  }
}
function finish(r) {
  const res = r.result || {};
  if (res.error) say("✗ " + res.error, "t");
  else if (r.status === "COMPLETED" && res.engine_status === "unverified") say("انتهت المهمة لكن لم يتم التحقق من النتيجة.", "t");
  S.loop++; loadHistory();
}

function openTask(id, text) {
  S.loop++; S.task = id; S.after = 0; S.sawFinal = false; S.cards.clear(); S.toolEls.clear();
  $("#msgs").replaceChildren(); $("#term").replaceChildren(); $("#tools").replaceChildren();
  if (text) say(text, "u");
  follow(id, S.loop);
}

$("#form").onsubmit = async e => {
  e.preventDefault(); const text = $("#inp").value.trim(); if (!text || !S.dev) return;
  $("#send").disabled = true;
  try { const { task } = await api(`/api/devices/${encodeURIComponent(S.dev)}/tasks`, { text, tier: ($("#tier") || {}).value || "strong", depth: ($("#depth") || {}).value || "careful" }); $("#inp").value = ""; openTask(task.id, text); loadHistory(); }
  catch (err) { say("✗ " + err.message, "t"); }
  finally { $("#send").disabled = false; }
};
$("#inp").onkeydown = e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#form").requestSubmit(); } };
const control = action => S.task && api(`/api/devices/tasks/${encodeURIComponent(S.task)}/control`, { action }).catch(e => say("✗ " + e.message, "t"));
$("#pause").onclick = () => control("pause"); $("#resume").onclick = () => control("resume"); $("#stop").onclick = () => control("stop");

setState(null); loadDevices(); setInterval(loadDevices, 10000);
}
