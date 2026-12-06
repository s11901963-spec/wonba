/* Projects page: code projects and PM projects/tasks from the device inventory snapshot; "send task" uses the
   existing device task queue (POST /api/devices/<id>/tasks), exactly like the workspace. */
(() => {
  "use strict";
  const $ = s => document.querySelector(s);
  const { el, t } = WBI;
  let did = "", inv = null, updated = null, lastTask = "";

  const setTarget = value => { const s = $("#target"); if (s) { s.value = value; $("#task").focus(); } };
  async function queue(text) {
    const r = await WONBA.api(`/api/devices/${encodeURIComponent(did)}/tasks`, { method: "POST", body: { text } });
    lastTask = r.task && r.task.id; WONBA.toast(t("pr_sent")); const f = $("#follow"); f.hidden = false; f.href = "/workspace?device=" + encodeURIComponent(did);
    return r.task;
  }
  const quick = (label, text) => { const b = el("button", "btn sm", label); b.type = "button"; b.onclick = async () => { b.disabled = true; try { await queue(text); } catch (e) { WONBA.toast(e.message, "err"); } finally { b.disabled = false; } }; return b; };

  function render() {
    const sync = $("#sync"); sync.textContent = updated ? t("pg_synced") + ": " + WBI.ago(updated) : t("pg_never"); sync.className = "badge " + (updated ? "info" : "");
    $("#empty").textContent = !did ? t("pg_no_device") : (!inv ? t("pg_no_snapshot") : "");
    $("#send-card").hidden = !did;
    const target = $("#target"), prev = target.value;
    target.replaceChildren(Object.assign(el("option", "", t("pr_target_none")), { value: "" }));
    const code = (inv && inv.projects) || [], pm = (inv && inv.pm) || null;
    code.forEach(p => target.append(Object.assign(el("option", "", p.name), { value: "code:" + p.name })));
    ((pm && pm.projects) || []).forEach(p => target.append(Object.assign(el("option", "", "PM · " + p.name), { value: "pm:" + (p.name || p.id) })));
    if ([...target.options].some(o => o.value === prev)) target.value = prev;

    const box = $("#code"); box.replaceChildren();
    if (!code.length) box.append(el("p", "mute", inv ? t("pr_no_code") : ""));
    for (const p of code) {
      const c = el("div", "card stack mini");
      c.append(el("h3", "", p.name));
      const meta = el("div", "row"); if (p.kind) meta.append(el("span", "badge info", p.kind)); if (p.status) meta.append(el("span", "badge", p.status)); c.append(meta);
      if (p.description) c.append(el("p", "mute", p.description));
      if (p.path) { c.append(el("div", "mute small", t("pr_path"))); c.append(el("div", "mono small", p.path)); }
      const acts = el("div", "row");
      if (p.path) acts.append(quick(t("pr_analyze"), "/analyze " + p.path));
      acts.append(quick(t("pr_test"), "/test " + p.name));
      const s = el("button", "btn sm primary", t("pr_send")); s.type = "button"; s.onclick = () => setTarget("code:" + p.name); acts.append(s);
      c.append(acts); box.append(c);
    }

    const pb = $("#pm"); pb.replaceChildren();
    if (!pm) { pb.append(el("p", "mute", inv ? t("pr_no_pm") : "")); return; }
    if ((pm.projects || []).length) {
      const g = el("div", "grid");
      for (const p of pm.projects) {
        const c = el("div", "card stack mini"); c.append(el("h3", "", p.name || p.id));
        const meta = el("div", "row"); if (p.status) meta.append(el("span", "badge info", p.status));
        if (p.progress != null) meta.append(el("span", "badge", p.progress + (typeof p.progress === "number" && p.progress <= 1 ? "" : "%")));
        if (p.open_tasks != null) meta.append(el("span", "badge", t("pr_open") + ": " + p.open_tasks));
        if (p.done_tasks != null) meta.append(el("span", "badge ok", t("pr_done") + ": " + p.done_tasks));
        c.append(meta);
        const s = el("button", "btn sm primary", t("pr_send")); s.type = "button"; s.onclick = () => setTarget("pm:" + (p.name || p.id)); c.append(s);
        g.append(c);
      }
      pb.append(g);
    }
    if ((pm.tasks || []).length) {
      const tb = el("tbody");
      for (const k of pm.tasks) {
        const tr = el("tr"); [k.title, k.project, k.status, k.priority, k.due].forEach((v, i) => { const td = el("td", i === 0 ? "" : "mute", v == null ? "—" : String(v)); td.dataset.l = [t("pr_title_col"), t("pr_project"), t("pr_status"), t("pr_priority"), t("pr_due")][i]; tr.append(td); });
        tb.append(tr);
      }
      const head = el("tr"); [t("pr_title_col"), t("pr_project"), t("pr_status"), t("pr_priority"), t("pr_due")].forEach(h => head.append(el("th", "", h)));
      const table = el("table", "tbl"); table.append(el("thead", "", ""), tb); table.firstChild.append(head);
      const w = el("div", "tblwrap"); w.append(table); pb.append(el("h3", "", t("pr_tasks")), w);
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
    const d = await WBI.devices($("#dev"), id => { did = id; load(); });
    did = d ? d.id : "";
    $("#refresh").onclick = load;
    WONBA.bindForm($("#sendf"), async data => {
      let text = (data.task || "").trim(); if (!text) return "";
      const tg = data.target || "";
      if (tg && !text.startsWith("/")) {
        const name = tg.slice(tg.indexOf(":") + 1), p = ((inv && inv.projects) || []).find(x => x.name === name);
        text = `${t("pr_ctx")} «${name}»${p && p.path ? " (" + p.path + ")" : ""}: ${text}`;
      }
      await queue(text); $("#task").value = ""; return t("pr_sent");
    });
    document.addEventListener("wonba:lang", render);
    await load();
  });
})();
