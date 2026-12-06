/* Owner/admin: change the platform's look by asking. Draft from the platform model -> live preview -> approve -> versioned. */
(() => {
  const $ = s => document.querySelector(s);
  const csrf = () => decodeURIComponent((document.cookie.match(/(?:^|; )wonba_csrf=([^;]+)/) || [])[1] || "");
  const toast = (m, err) => { const t = $("#toast"); if (!t) return; t.textContent = m; t.className = "show" + (err ? " err" : ""); setTimeout(() => { t.className = ""; }, 3500); };
  async function call(path, body) {
    const r = await fetch(path, { method: body ? "POST" : "GET", credentials: "same-origin",
      headers: body ? { "Content-Type": "application/json", "X-CSRF": csrf() } : {}, body: body ? JSON.stringify(body) : undefined });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.message || (j.error && (j.error.message || j.error)) || ("HTTP " + r.status));
    return j;
  }
  let draft = null;
  const decl = o => Object.entries(o || {}).map(([k, v]) => `${k}:${v}`).join(";");
  function preview(d) {
    let st = $("#lookPreviewCss"); if (!st) { st = document.createElement("style"); st.id = "lookPreviewCss"; document.head.append(st); }
    st.textContent = d ? `:root{${decl(d.vars)}}:root[data-theme=light]{${decl(d.light_vars)}}\n${d.css || ""}` : "";
  }
  async function history() {
    const tb = $("#lookHist"); if (!tb) return;
    try {
      const { versions } = await call("/api/admin/theme/history");
      tb.replaceChildren(...versions.map((v, i) => {
        const tr = document.createElement("tr");
        for (const x of [v.version, new Date(v.created_at * 1000).toLocaleString(), v.note || "—"]) { const td = document.createElement("td"); td.textContent = x; tr.append(td); }
        const td = document.createElement("td");
        if (i > 0) { const b = document.createElement("button"); b.type = "button"; b.className = "btn sm"; b.textContent = "استرجاع";
          b.onclick = async () => { if (!confirm(`استرجاع النسخة ${v.version}؟ ستُنشأ نسخة جديدة مطابقة لها.`)) return;
            try { await call("/api/admin/theme/rollback", { version: v.version }); toast("✓ تم الاسترجاع"); location.reload(); } catch (e) { toast("✗ " + e.message, true); } };
          td.append(b); } else td.textContent = "الحالية";
        tr.append(td); return tr; }));
    } catch (e) { toast("✗ " + e.message, true); }
  }
  document.addEventListener("click", async e => {
    const id = e.target && e.target.id;
    if (id === "lookTab") history();
    if (id === "lookSuggest") {
      const req = $("#lookReq").value.trim(); if (!req) return toast("اكتب ما تريد تغييره", true);
      e.target.disabled = true; e.target.textContent = "… يصمّم";
      try {
        const r = await call("/api/admin/theme/suggest", { request: req }); draft = r;
        preview(r.data); $("#lookPrev").hidden = false; $("#lookNote").textContent = r.note || "";
        $("#lookBrand").textContent = r.data.brand || "WONBA";
        $("#lookLogo").src = r.data.logo_svg ? "data:image/svg+xml;charset=utf-8," + encodeURIComponent(r.data.logo_svg) : "/api/logo.svg";
      } catch (err) { toast("✗ " + err.message, true); }
      finally { e.target.disabled = false; e.target.textContent = "اقترح تصميماً"; }
    }
    if (id === "lookCancel") { draft = null; preview(null); $("#lookPrev").hidden = true; }
    if (id === "lookApply" && draft) {
      try { const r = await call("/api/admin/theme", { data: draft.data, note: draft.note }); toast(`✓ نُشر المظهر (نسخة ${r.version})`); location.reload(); }
      catch (err) { toast("✗ " + err.message, true); }
    }
    if (id === "lookReset") {
      if (!confirm("الرجوع للتصميم الأصلي لكل الزوار؟ (تُحفظ كنسخة جديدة ويمكن التراجع)")) return;
      try { await call("/api/admin/theme", { data: {}, note: "reset to default" }); toast("✓"); location.reload(); } catch (err) { toast("✗ " + err.message, true); }
    }
  });
})();
