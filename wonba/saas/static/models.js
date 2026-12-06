/* Models page: platform tiers (from /api/ai/v1/models; tier names only) + the device's own providers (inventory). */
(() => {
  "use strict";
  const $ = s => document.querySelector(s);
  const { el, t } = WBI;
  const TIERS = ["strong", "medium", "light"];
  let did = "", inv = null, updated = null, platform = null, platformErr = "";

  function render() {
    const tiers = $("#tiers"); tiers.replaceChildren();
    if (platform) for (const k of TIERS) {
      const c = el("div", "card stack mini"); c.append(el("h3", "", t("tier_" + k)));
      c.append(el("span", "badge " + (platform.has(k) ? "ok" : ""), platform.has(k) ? t("md_available") : "—")); tiers.append(c);
    } else tiers.append(el("p", "mute", platformErr || t("md_none_platform")));
    const sync = $("#sync"); sync.textContent = updated ? t("pg_synced") + ": " + WBI.ago(updated) : t("pg_never"); sync.className = "badge " + (updated ? "info" : "");
    $("#empty").textContent = !did ? t("pg_no_device") : (!inv ? t("pg_no_snapshot") : "");
    const rows = $("#rows"); rows.replaceChildren();
    const list = (inv && inv.models) || [];
    if (inv && !list.length) { const tr = el("tr"); tr.append(el("td", "mute", t("md_none_device"))); rows.append(tr); }
    for (const m of list) {
      const tr = el("tr"), cell = (label, ...kids) => { const td = el("td"); td.dataset.l = label; td.append(...kids); return td; };
      tr.append(cell(t("md_provider"), el("strong", "", m.id), ...(m.default ? [el("span", "badge info", t("md_default"))] : [])),
        cell(t("md_kind"), el("span", "mono", m.kind || "—")),
        cell(t("md_where"), el("span", "badge " + (m.local ? "ok" : "info"), t(m.local ? "md_local" : "md_cloud"))),
        cell(t("md_tier"), el("span", "", m.tier ? t("tier_" + m.tier) : "—")),
        cell(t("md_key"), el("span", "badge " + (m.key_set ? "ok" : ""), t(m.key_set ? "md_key_set" : "md_key_unset"))),
        cell("", ...(m.enabled === false ? [el("span", "badge err", t("sk_disabled"))] : [])));
      rows.append(tr);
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
    try { const r = await WONBA.api("/api/ai/v1/models"); platform = new Set((r.data || []).map(x => String(x.id).replace("wonba-", ""))); }
    catch (e) { platform = null; platformErr = e.message; }
    const d = await WBI.devices($("#dev"), id => { did = id; load(); }); did = d ? d.id : "";
    $("#refresh").onclick = load; document.addEventListener("wonba:lang", render);
    await load();
  });
})();
