/* WONBA builder: a description becomes project files (from the WONBA server's model), shown as a live preview,
   downloadable as a ZIP, and publishable to the user's own GitHub with a public link. The GitHub key stays in this
   browser (localStorage) and goes only to api.github.com. */
(() => {
  const API = (window.WONBA_API || "").replace(/\/+$/, "");
  const GH = (window.WONBA_GITHUB_API || "https://api.github.com").replace(/\/+$/, "");
  const $ = (s) => document.querySelector(s);
  const ls = { get: (k) => { try { return localStorage.getItem(k) || ""; } catch { return ""; } },
               set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } } };
  let project = null;   // { name, files: [{ path, content }] }
  try { project = JSON.parse(ls.get("wonba.build") || "null"); } catch { project = null; }

  const SYSTEM = [
    "You are WONBA's website builder. Build a complete, working, good-looking static website (HTML, CSS, JavaScript only).",
    "Rules: index.html is the entry page; put styles in style.css and scripts in script.js; no build tools, no frameworks",
    "that need installing, no external images (use CSS, emoji or inline SVG). Arabic content is right-to-left (dir=rtl).",
    "Reply ONLY with the files, each exactly in this form and nothing else:",
    "=== FILE: path/name.ext ===", "...the full file content...", "=== END ===",
    "Start with one line: NAME: a short project name in English (letters, digits, dashes).",
    "When asked to change an existing project, reply with every file that changed, complete.",
  ].join("\n");

  function parse(text) {
    const name = (/^\s*NAME:\s*([\w-]{2,60})/m.exec(text) || [])[1] || "wonba-site";
    const files = [];
    const rx = /===\s*FILE:\s*([^\n=]+?)\s*===\s*\n([\s\S]*?)\n?===\s*END\s*===/g;
    let m;
    while ((m = rx.exec(text))) {
      const path = m[1].trim().replace(/^\/+/, "");
      if (/^[\w./-]{1,120}$/.test(path) && !path.includes("..")) files.push({ path, content: m[2] });
    }
    return { name: name.toLowerCase(), files };
  }

  async function ask(prompt) {
    if (!API) throw new Error("خادم WONBA لم يُشغَّل بعد؛ البناء يعمل بعد تفعيله.");
    const messages = [{ role: "system", content: SYSTEM }];
    if (project && project.files.length) {
      messages.push({ role: "user", content: "The current project:\n" + project.files.map((f) => `=== FILE: ${f.path} ===\n${f.content}\n=== END ===`).join("\n") });
    }
    messages.push({ role: "user", content: prompt });
    const headers = { "Content-Type": "application/json" };
    const s = ls.get("wonba.session"); if (s) headers.Authorization = "Bearer " + s;
    const r = await fetch(API + "/api/chat", { method: "POST", headers, body: JSON.stringify({ model: "wonba-medium", messages, max_tokens: 24000 }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((j.error && j.error.message) || "خطأ " + r.status);
    return String(j.choices?.[0]?.message?.content || "");
  }

  // the preview: index.html with its own style.css / script.js put inside, so it runs in a sandboxed frame
  function previewHtml(files) {
    const get = (p) => files.find((f) => f.path === p)?.content;
    let html = get("index.html") || "<p>لا يوجد index.html</p>";
    html = html.replace(/<link[^>]+href=["']([^"']+\.css)["'][^>]*>/gi, (all, p) => get(p) != null ? `<style>${get(p)}</style>` : all);
    html = html.replace(/<script([^>]*)src=["']([^"']+\.js)["']([^>]*)><\/script>/gi, (all, a, p, b) => get(p) != null ? `<script${a}${b}>${get(p).replace(/<\/script/gi, "<\\/script")}</script>` : all);
    return html;
  }

  function render() {
    $("#out").classList.toggle("hidden", !project);
    if (!project) return;
    $("#pname").textContent = project.name;
    $("#ghrepo").value = $("#ghrepo").value || project.name;
    $("#preview").srcdoc = previewHtml(project.files);
    const ul = $("#flist"); ul.replaceChildren();
    project.files.forEach((f, i) => {
      const li = document.createElement("li"); li.textContent = f.path;
      li.onclick = () => { ul.querySelectorAll("li").forEach((x) => x.classList.remove("sel")); li.classList.add("sel"); $("#fview").textContent = f.content; };
      ul.append(li); if (i === 0) li.click();
    });
  }

  $("#go").onclick = async () => {
    const prompt = $("#prompt").value.trim(); if (!prompt) return;
    $("#go").disabled = true; $("#status").textContent = "… يبني (قد يأخذ دقيقة)";
    try {
      const out = parse(await ask(prompt));
      if (!out.files.length) throw new Error("ما وصلتني ملفات من النموذج، جرّب مرة ثانية بوصف أوضح.");
      if (project) {               // a change: replace the files that came back, keep the rest
        const map = new Map(project.files.map((f) => [f.path, f]));
        out.files.forEach((f) => map.set(f.path, f));
        project = { name: project.name, files: [...map.values()] };
      } else project = out;
      ls.set("wonba.build", JSON.stringify(project));
      $("#status").textContent = `✓ ${out.files.length} ملف. تقدر تطلب تعديلات بنفس الخانة.`;
      $("#prompt").value = ""; render();
    } catch (e) { $("#status").textContent = "✗ " + e.message; }
    $("#go").disabled = false;
  };
  $("#newp").onclick = () => { project = null; ls.set("wonba.build", "null"); $("#ghout").textContent = ""; $("#status").textContent = ""; render(); };

  /* ---------------- ZIP (stored, no compression: every browser opens it) ---------------- */
  const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
  const crc32 = (b) => { let c = 0xffffffff; for (const x of b) c = CRC[(c ^ x) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  function zip(files) {
    const enc = new TextEncoder(), parts = [], central = []; let offset = 0;
    for (const f of files) {
      const name = enc.encode(f.path), data = enc.encode(f.content), crc = crc32(data);
      const h = new DataView(new ArrayBuffer(30));
      [[0, 0x04034b50, 4], [4, 20, 2], [6, 0x0800, 2], [8, 0, 2], [14, crc, 4], [18, data.length, 4], [22, data.length, 4], [26, name.length, 2]]
        .forEach(([o, v, n]) => n === 4 ? h.setUint32(o, v, true) : h.setUint16(o, v, true));
      parts.push(h.buffer, name, data);
      const c = new DataView(new ArrayBuffer(46));
      [[0, 0x02014b50, 4], [4, 20, 2], [6, 20, 2], [8, 0x0800, 2], [16, crc, 4], [20, data.length, 4], [24, data.length, 4], [28, name.length, 2], [42, offset, 4]]
        .forEach(([o, v, n]) => n === 4 ? c.setUint32(o, v, true) : c.setUint16(o, v, true));
      central.push(c.buffer, name);
      offset += 30 + name.length + data.length;
    }
    const size = central.reduce((s, x) => s + x.byteLength, 0), end = new DataView(new ArrayBuffer(22));
    [[0, 0x06054b50, 4], [8, files.length, 2], [10, files.length, 2], [12, size, 4], [16, offset, 4]]
      .forEach(([o, v, n]) => n === 4 ? end.setUint32(o, v, true) : end.setUint16(o, v, true));
    return new Blob([...parts, ...central, end.buffer], { type: "application/zip" });
  }
  $("#zip").onclick = () => {
    const a = document.createElement("a"); a.href = URL.createObjectURL(zip(project.files)); a.download = project.name + ".zip"; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  };

  /* ---------------- GitHub: the user's own repository and a public GitHub Pages link ---------------- */
  $("#ghtoken").value = ls.get("wonba.ghtoken");
  $("#gh").onclick = () => $("#ghbox").classList.toggle("hidden");
  const b64 = (s) => { const b = new TextEncoder().encode(s); let x = ""; for (let i = 0; i < b.length; i += 0x8000) x += String.fromCharCode(...b.subarray(i, i + 0x8000)); return btoa(x); };
  async function gh(token, method, path, body) {
    const r = await fetch(GH + path, { method, headers: { Authorization: "Bearer " + token, Accept: "application/vnd.github+json", ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
    const j = await r.json().catch(() => ({}));
    return { status: r.status, ok: r.ok, j };
  }
  $("#ghgo").onclick = async () => {
    const token = $("#ghtoken").value.trim(), repo = ($("#ghrepo").value.trim() || project.name).replace(/[^\w.-]+/g, "-");
    const say = (t) => { $("#ghout").textContent = t; };
    if (!token) return say("الصق مفتاح GitHub أولاً.");
    ls.set("wonba.ghtoken", token); $("#ghgo").disabled = true;
    try {
      const me = await gh(token, "GET", "/user");
      if (!me.ok) throw new Error("مفتاح GitHub مرفوض (" + me.status + ").");
      const owner = me.j.login;
      say("… إنشاء المستودع");
      const cr = await gh(token, "POST", "/user/repos", { name: repo, description: "Built with WONBA", auto_init: true });
      if (!cr.ok && cr.status !== 422) throw new Error("تعذّر إنشاء المستودع (" + cr.status + ").");
      for (const [i, f] of project.files.entries()) {
        say(`… رفع ${f.path} (${i + 1}/${project.files.length})`);
        const path = f.path.split("/").map(encodeURIComponent).join("/");
        const old = await gh(token, "GET", `/repos/${owner}/${repo}/contents/${path}`);
        const put = await gh(token, "PUT", `/repos/${owner}/${repo}/contents/${path}`, { message: "WONBA: " + f.path, content: b64(f.content), ...(old.ok && old.j.sha ? { sha: old.j.sha } : {}) });
        if (!put.ok) throw new Error(`تعذّر رفع ${f.path} (${put.status}).`);
      }
      say("… تفعيل الرابط");
      const pg = await gh(token, "POST", `/repos/${owner}/${repo}/pages`, { source: { branch: "main", path: "/" } });
      if (!pg.ok && pg.status !== 409) throw new Error("انرفعت الملفات، لكن تعذّر تفعيل الرابط (" + pg.status + ").");
      const url = `https://${owner}.github.io/${repo}/`, code = `https://github.com/${owner}/${repo}`;
      $("#ghout").innerHTML = "";
      $("#ghout").append("✓ تم النشر. الرابط يشتغل خلال دقيقة تقريباً: ", Object.assign(document.createElement("a"), { href: url, textContent: url, target: "_blank" }),
        " — الكود: ", Object.assign(document.createElement("a"), { href: code, textContent: code, target: "_blank" }));
    } catch (e) { say("✗ " + e.message); }
    $("#ghgo").disabled = false;
  };

  render();
})();
