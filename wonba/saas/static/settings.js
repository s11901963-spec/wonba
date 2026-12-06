/* Settings page: profile, language, theme, password, sessions and account deletion, via the existing account routes. */
(() => {
  "use strict";
  const $ = s => document.querySelector(s);
  const { el, t } = WBI;
  const themeLabel = () => { const dark = document.documentElement.dataset.theme !== "light"; $("#theme").textContent = t(dark ? "st_dark" : "st_light"); };

  async function sessions() {
    const tb = $("#sess"); tb.replaceChildren(); let data;
    try { data = await WONBA.api("/api/account/sessions"); } catch (e) { tb.append(el("tr", "", e.message)); return; }
    for (const s of data.sessions) {
      const tr = el("tr");
      const c1 = el("td", "", (s.ua || "—").replace(/\s+/g, " ").slice(0, 80)); c1.dataset.l = t("st_ua");
      const c2 = el("td", "mono", s.ip || "—"); c2.dataset.l = t("st_ip");
      const c3 = el("td", "", WBI.fmtTime(s.last_seen)); c3.dataset.l = t("st_last");
      const c4 = el("td");
      if (s.current) c4.append(el("span", "badge info", t("st_current")));
      else { const b = el("button", "btn danger sm", t("st_revoke")); b.type = "button";
        b.onclick = async () => { try { await WONBA.api("/api/account/sessions/revoke", { method: "POST", body: { id: s.id } }); WONBA.toast(t("st_revoked")); sessions(); } catch (e) { WONBA.toast(e.message, "err"); } };
        c4.append(b); }
      tr.append(c1, c2, c3, c4); tb.append(tr);
    }
  }

  WONBA.onReady(async () => {
    const user = await WONBA.requireLogin(), pf = $("#pf");
    pf.name.value = user.name || ""; pf.locale.value = user.locale || WBI.lang(); $("#email").textContent = user.email;
    themeLabel();
    $("#theme").onclick = () => { const next = document.documentElement.dataset.theme === "light" ? "dark" : "light"; document.documentElement.dataset.theme = next; try { localStorage.setItem("wonba-theme", next); } catch {} themeLabel(); };
    document.addEventListener("wonba:lang", () => { themeLabel(); sessions(); });
    WONBA.bindForm(pf, async d => { const r = await WONBA.api("/api/account/profile", { method: "POST", body: { name: d.name, locale: d.locale } }); if (r.user.locale !== WBI.lang()) WBI.setLang(r.user.locale); return t("st_saved"); });
    WONBA.bindForm($("#pw"), async d => {
      if (d.new !== d.new2) throw new Error(t("st_mismatch"));
      await WONBA.api("/api/account/password", { method: "POST", body: { old: d.old, new: d.new } }); $("#pw").reset(); sessions(); return t("st_pw_ok");
    });
    WONBA.bindForm($("#del"), async d => {
      if ((d.confirm || "").trim().toLowerCase() !== String(user.email).toLowerCase()) throw new Error(t("st_confirm_bad"));
      await WONBA.api("/api/account/delete", { method: "POST", body: { password: d.password } });
      WONBA.toast(t("st_deleted")); setTimeout(() => (location.href = "/"), 800); return t("st_deleted");
    });
    sessions();
  });
})();
