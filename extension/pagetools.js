// Functions that run INSIDE the page (each is self-contained: it is serialized and injected).
const WONBA_PAGE = {
  collect() {
    const vis = (e) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 2 && r.height > 2 && s.visibility !== "hidden" && s.display !== "none"; };
    document.querySelectorAll("[data-wonba-ref]").forEach((e) => e.removeAttribute("data-wonba-ref"));
    const out = []; let n = 0;
    for (const e of document.querySelectorAll("a[href],button,input,textarea,select,[role=button],[onclick]")) {
      if (!vis(e) || out.length >= 80) continue;
      const tag = e.tagName.toLowerCase(), type = (e.getAttribute("type") || "").toLowerCase();
      if (type === "hidden") continue;
      n += 1; e.setAttribute("data-wonba-ref", String(n));
      const text = (e.innerText || e.value || e.getAttribute("aria-label") || e.getAttribute("placeholder") || e.getAttribute("title") || e.getAttribute("name") || "").trim().replace(/\s+/g, " ").slice(0, 80);
      out.push({ ref: n, tag, type, text, href: tag === "a" ? (e.href || "").slice(0, 120) : undefined });
    }
    return { url: location.href, title: document.title, text: (document.body ? document.body.innerText : "").replace(/\n{3,}/g, "\n\n").slice(0, 4000), elements: out };
  },
  click(ref) {
    const e = document.querySelector(`[data-wonba-ref="${Number(ref)}"]`);
    if (!e) return { ok: false, error: "العنصر لم يعد في الصفحة: اقرأ الصفحة من جديد" };
    e.scrollIntoView({ block: "center" }); e.click(); return { ok: true };
  },
  type(ref, text, submit) {
    const e = document.querySelector(`[data-wonba-ref="${Number(ref)}"]`);
    if (!e) return { ok: false, error: "العنصر لم يعد في الصفحة: اقرأ الصفحة من جديد" };
    if ((e.getAttribute("type") || "").toLowerCase() === "password") return { ok: false, error: "ممنوع الكتابة في حقول كلمات السر" };
    e.scrollIntoView({ block: "center" }); e.focus();
    const proto = e.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const set = Object.getOwnPropertyDescriptor(proto, "value");
    if (set && set.set) set.set.call(e, text); else e.value = text;
    e.dispatchEvent(new Event("input", { bubbles: true })); e.dispatchEvent(new Event("change", { bubbles: true }));
    if (submit) { if (e.form && e.form.requestSubmit) e.form.requestSubmit(); else e.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); }
    return { ok: true };
  },
  scroll(dir) { window.scrollBy(0, (dir === "up" ? -1 : 1) * Math.round(innerHeight * 0.8)); return { ok: true }; },
  info(ref) {
    const e = document.querySelector(`[data-wonba-ref="${Number(ref)}"]`);
    if (!e) return {};
    return { tag: e.tagName.toLowerCase(), type: (e.getAttribute("type") || "").toLowerCase(), text: (e.innerText || e.value || e.getAttribute("aria-label") || "").trim().slice(0, 80), inForm: !!e.closest("form") };
  },
};
if (typeof module !== "undefined") module.exports = WONBA_PAGE;
