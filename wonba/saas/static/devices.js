{
const $ = s => document.querySelector(s);
const el = (t, txt, cls) => { const e = document.createElement(t); if (txt != null) e.textContent = txt; if (cls) e.className = cls; return e; };
const csrf = () => decodeURIComponent((document.cookie.match(/(?:^|; )wonba_csrf=([^;]+)/) || [])[1] || "");
async function api(path, body) {
  const r = await fetch(path, { method: body ? "POST" : "GET", credentials: "same-origin",
    headers: body ? { "Content-Type": "application/json", "X-CSRF": csrf() } : {}, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({ ok: false, error: "HTTP " + r.status }));
  if (r.status === 401) { location.href = "/login?next=" + encodeURIComponent(location.pathname); throw new Error(j.error || "login"); }
  if (!r.ok || j.ok === false) throw new Error(j.error || "HTTP " + r.status);
  return j;
}
const ago = ts => { if (!ts) return "—"; const s = Math.max(0, Date.now() / 1000 - ts); return s < 60 ? "الآن" : s < 3600 ? `قبل ${Math.round(s / 60)} د` : s < 86400 ? `قبل ${Math.round(s / 3600)} س` : new Date(ts * 1000).toLocaleDateString("ar"); };
let timer = 0;

$("#newCode").onclick = async () => {
  $("#codeMsg").textContent = "…";
  try {
    const r = await api("/api/devices/pair-code", {});
    $("#code").textContent = r.code; $("#codeBox").hidden = false;
    $("#cmdPair").textContent = `wonba device pair --server ${location.origin} --code ${r.code} --name "${navigator.platform || "my-pc"}"`;
    let left = r.expires_in; clearInterval(timer);
    timer = setInterval(() => { left--; $("#codeMsg").textContent = left > 0 ? `صالح لمدة ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}` : "انتهت صلاحية الرمز؛ أنشئ رمزاً جديداً"; if (left <= 0) clearInterval(timer); }, 1000);
  } catch (e) { $("#codeMsg").textContent = "✗ " + e.message; }
};
$("#copyPair").onclick = () => navigator.clipboard.writeText($("#cmdPair").textContent).then(() => { $("#copyPair").textContent = "✓ نُسخ"; }, () => {});

async function load() {
  try {
    const { devices } = await api("/api/devices"); const tb = $("#list"); tb.replaceChildren();
    $("#listMsg").textContent = devices.length ? "" : "لا توجد أجهزة مرتبطة بعد.";
    for (const d of devices) {
      const tr = el("tr"), name = el("td"), st = el("td"), act = el("td");
      name.append(el("strong", d.name));
      const dot = el("span", null, "dot" + (d.online ? " on" : ""));
      st.append(dot, document.createTextNode(d.revoked ? "أُلغي ربطه" : d.online ? (d.active_task ? "متصل · ينفّذ مهمة" : "متصل") : "غير متصل"));
      const row = el("div", null, "row");
      if (!d.revoked) {
        const open = el("a", "فتح مساحة العمل"); open.href = "/workspace?device=" + encodeURIComponent(d.id);
        const ren = el("button", "إعادة تسمية"), rev = el("button", "إلغاء الربط", "bad");
        ren.onclick = () => { const inp = el("input"); inp.value = d.name; const ok = el("button", "حفظ", "pri");
          ok.onclick = async () => { try { await api(`/api/devices/${encodeURIComponent(d.id)}/rename`, { name: inp.value }); load(); } catch (e) { $("#listMsg").textContent = "✗ " + e.message; } };
          name.replaceChildren(inp, ok); };
        rev.onclick = () => { if (rev.dataset.sure) return api(`/api/devices/${encodeURIComponent(d.id)}/revoke`, {}).then(load, e => { $("#listMsg").textContent = "✗ " + e.message; });
          rev.dataset.sure = 1; rev.textContent = "اضغط مرة ثانية للتأكيد"; };
        row.append(open, ren, rev);
      }
      act.append(row);
      tr.append(name, el("td", d.os || "—"), st, el("td", ago(d.last_seen)), act); tb.append(tr);
    }
  } catch (e) { $("#listMsg").textContent = "✗ " + e.message; }
}
$("#refresh").onclick = load;
load(); setInterval(load, 10000);
}
