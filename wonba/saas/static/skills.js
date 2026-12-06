/* Skills page: read-only list of the device's skills (the orchestrator has no direct command to toggle skills). */
(() => {
  "use strict";
  const $ = s => document.querySelector(s);
  const { el, t } = WBI;
  let did = "", inv = null, updated = null;

  function render() {
    const sync = $("#sync"); sync.textContent = updated ? t("pg_synced") + ": " + WBI.ago(updated) : t("pg_never"); sync.className = "badge " + (updated ? "info" : "");
    $("#empty").textContent = !did ? t("pg_no_device") : (!inv ? t("pg_no_snapshot") : "");
    const q = $("#q").value.trim().toLowerCase(), rows = $("#rows"); rows.replaceChildren();
    const list = ((inv && inv.skills) || []).filter(s => !q || (s.name + " " + (s.title || "") + " " + (s.description || "")).toLowerCase().includes(q));
    if (inv && !list.length) { const tr = el("tr"); tr.append(el("td", "mute", t("sk_none"))); rows.append(tr); }
    for (const s of list) {
      const tr = el("tr");
      const n = el("td"); n.append(el("strong", "", s.title || s.name)); if (s.title && s.title !== s.name) n.append(el("div", "mono small mute", s.name));
      n.dataset.l = t("sk_name");
      const d = el("td", "mute", s.description || "—"); d.dataset.l = t("sk_desc");
      const src = el("td", "", s.source === "builtin" ? t("sk_builtin") : s.source ? t("sk_user") : "—"); src.dataset.l = t("sk_source");
      const st = el("td"); st.append(el("span", "badge " + (s.enabled ? "ok" : ""), t(s.enabled ? "sk_enabled" : "sk_disabled")));
      tr.append(n, d, src, st); rows.append(tr);
    }
  }
  async function load() {
    if (!did) { inv = updated = null; return render(); }
    try { const r = await WONBA.api("/api/inventory?device=" + encodeURIComponent(did)); inv = r.inventory; updated = r.updated; }
    catch (e) { inv = updated = null; WONBA.toast(e.message, "err"); }
    render();
  }
  WONBA.onReady(async () => {
    await WONBA.requireLogin();
    const d = await WBI.devices($("#dev"), id => { did = id; load(); }); did = d ? d.id : "";
    $("#refresh").onclick = load; $("#q").oninput = render; document.addEventListener("wonba:lang", render);
    await load();
  });
})();
