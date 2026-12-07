/* WONBA visual answers: the chat's renderer (shared by the website and the desktop app; keep both copies identical).
 * - Markdown, safely: everything is escaped first; only https links and images.
 * - Visual blocks the model writes when they help: ```mermaid (diagrams), ```chart (charts from real data),
 *   ```compare, ```steps, ```timeline, ```cards, ```tree, ```math, :::details, image galleries, tables with CSV.
 * - A planner that reads the user's request and tells the model which visual (if any) fits.
 * Heavy parts (diagrams, math) load only when an answer has them; a bad block shows its source, never breaks the chat. */
(function () {
  "use strict";
  const VERSION = "1.0.0";
  const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  const safeUrl = (u) => /^https:\/\/[^\s"'<>]+$/i.test(String(u || "")) ? String(u) : "";
  const AR = /[؀-ۿ]/;
  const ar = (t) => AR.test(String(t || ""));
  const T = (a, e) => (document.documentElement.lang === "en" ? e : a);
  const VENDOR = (window.WV_VENDOR || (document.currentScript && document.currentScript.src.replace(/[^/]*$/, "vendor/")) || "vendor/");

  /* ------------------------------------------------------------ code highlighting (small, dependency free) */
  const KW = new Set(("abstract and as assert async await break case catch class const continue def default del delete do elif else " +
    "enum except export extends false final finally for from func function global go if import in instanceof interface is lambda let " +
    "match new nil none not null of or package pass private protected public raise return self static struct super switch this throw " +
    "true try type typeof var void while with yield select insert update delete from where join group order by limit create table " +
    "drop alter into values set primary key foreign references begin end fn mut impl use pub mod trait loop").split(" "));
  function highlight(code, lang) {
    lang = String(lang || "").toLowerCase();
    if (/^(text|txt|plain|csv|)$/.test(lang)) return esc(code);
    const hashComment = /^(py|python|sh|bash|shell|ruby|rb|yaml|yml|r|perl|powershell|ps1|toml|dockerfile|make)$/.test(lang);
    const re = new RegExp([
      "(\\/\\*[\\s\\S]*?\\*\\/|<!--[\\s\\S]*?-->" + (hashComment ? "|#[^\\n]*" : "|\\/\\/[^\\n]*") + (/^sql$/.test(lang) ? "|--[^\\n]*" : "") + ")",
      "(\"(?:\\\\.|[^\"\\\\\\n])*\"|'(?:\\\\.|[^'\\\\\\n])*'|`(?:\\\\.|[^`\\\\])*`)",
      "(\\b\\d+(?:\\.\\d+)?\\b)",
      "([A-Za-z_][\\w$]*)",
    ].join("|"), "g");
    let out = "", last = 0, m;
    while ((m = re.exec(code))) {
      out += esc(code.slice(last, m.index));
      if (m[1]) out += `<span class="wv-c">${esc(m[1])}</span>`;
      else if (m[2]) out += `<span class="wv-s">${esc(m[2])}</span>`;
      else if (m[3]) out += `<span class="wv-n">${esc(m[3])}</span>`;
      else if (m[4]) out += KW.has(m[4].toLowerCase()) && (m[4] === m[4].toLowerCase() || /^(SELECT|FROM|WHERE|INSERT|UPDATE|DELETE|JOIN|GROUP|ORDER|BY|LIMIT|CREATE|TABLE|INTO|VALUES|SET)$/.test(m[4]))
        ? `<span class="wv-k">${esc(m[4])}</span>` : esc(m[4]);
      last = re.lastIndex;
    }
    return out + esc(code.slice(last));
  }

  /* ------------------------------------------------------------ inline markdown */
  function inline(s) {
    const codes = [];
    s = String(s).replace(/`([^`\n]+)`/g, (_, c) => { codes.push(c); return `\u0001${codes.length - 1}\u0001`; });
    const maths = [];
    s = s.replace(/\$\$([^\n]+?)\$\$|\\\(([^\n]+?)\\\)|(^|[^\\$\w])\$(?![\s$])((?:\\\$|[^$\n])*?[^\s\\$])\$(?![\w$])/g, (m, dd, par, lead, one) => {
      maths.push({ src: dd ?? par ?? one, display: dd != null }); return (one != null ? lead : "") + `\u0002${maths.length - 1}\u0002`;
    });
    s = esc(s)
      .replace(/!\[([^\]\n]*)\]\((https:\/\/[^\s)]+)\)/g, (_, alt, u) => imgTag(u, alt))
      .replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, t, u) => `<a href="${u}" target="_blank" rel="noopener noreferrer">${t}</a>`)
      .replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener noreferrer">$2</a>')
      .replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>")
      .replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, "$1<i>$2</i>")
      .replace(/~~([^~\n]+)~~/g, "<s>$1</s>");
    return s.replace(/\u0001(\d+)\u0001/g, (_, i) => `<code>${esc(codes[+i])}</code>`)
      .replace(/\u0002(\d+)\u0002/g, (_, i) => `<span class="wv-imath wv-lazy" data-kind="imath" data-display="${maths[+i].display ? 1 : 0}" data-src="${esc(maths[+i].src)}" dir="ltr"><code>${esc(maths[+i].src)}</code></span>`);
  }
  function imgTag(u, alt) {
    const url = safeUrl(u.replace(/&amp;/g, "&"));
    if (!url) return esc(alt);
    return `<figure class="wv-img"><img src="${esc(url)}" alt="${alt}" loading="lazy" referrerpolicy="no-referrer"><figcaption dir="auto">${alt}</figcaption></figure>`;
  }

  /* ------------------------------------------------------------ block markdown */
  function blocks(text, codeActions) {
    const fences = [];
    // complete fences first; an unclosed fence (still streaming) becomes a plain code block
    text = String(text || "").replace(/```([\w+#.-]*)[ \t]*\n?([\s\S]*?)```/g, (_, lang, code) => { fences.push({ lang, code: code.replace(/\n$/, "") }); return `\n\u0000${fences.length - 1}\u0000\n`; });
    text = text.replace(/```([\w+#.-]*)[ \t]*\n?([\s\S]*)$/, (_, lang, code) => { fences.push({ lang, code, open: true }); return `\n\u0000${fences.length - 1}\u0000\n`; });
    const lines = text.split("\n");
    const out = [];
    let i = 0;
    const para = [];
    const flush = () => { if (para.length) { out.push(`<p dir="auto">${para.map(inline).join("<br>")}</p>`); para.length = 0; } };
    while (i < lines.length) {
      const line = lines[i];
      const fence = /^\u0000(\d+)\u0000$/.exec(line.trim());
      if (fence) { flush(); out.push(renderFence(fences[+fence[1]], codeActions)); i++; continue; }
      if (!line.trim()) { flush(); i++; continue; }
      let m;
      if ((m = /^(#{1,6})[ \t]+(.+?)[ \t#]*$/.exec(line))) { flush(); const lv = Math.min(4, Math.max(2, m[1].length + 1)); out.push(`<h${lv} class="wv-h" dir="auto">${inline(m[2])}</h${lv}>`); i++; continue; }
      let mm;
      if ((mm = /^[ \t]*(?:\$\$|\\\[)(.+?)(?:\$\$|\\\])[ \t]*$/.exec(line))) { flush(); out.push(mathBlock(mm[1])); i++; continue; }
      if (/^[ \t]*(\$\$|\\\[)[ \t]*$/.test(line)) {
        flush(); const close = line.trim() === "$$" ? /^[ \t]*\$\$[ \t]*$/ : /^[ \t]*\\\][ \t]*$/, body = []; i++;
        while (i < lines.length && !close.test(lines[i])) { body.push(lines[i]); i++; }
        i++; out.push(mathBlock(body.join("\n"))); continue;
      }
      if (/^[ \t]*(---+|\*\*\*+|___+)[ \t]*$/.test(line)) { flush(); out.push("<hr>"); i++; continue; }
      if ((m = /^:::[ \t]*details[ \t]*(.*)$/.exec(line.trim()))) {             // :::details Title ... :::
        flush(); const body = []; i++;
        while (i < lines.length && lines[i].trim() !== ":::") { body.push(lines[i]); i++; }
        i++;
        out.push(`<details class="wv-details"><summary dir="auto">${inline(m[1] || T("تفاصيل", "Details"))}</summary>${blocks(body.join("\n"), codeActions)}</details>`);
        continue;
      }
      if (/^[ \t]*>/.test(line)) {
        flush(); const q = [];
        while (i < lines.length && /^[ \t]*>/.test(lines[i])) { q.push(lines[i].replace(/^[ \t]*>[ \t]?/, "")); i++; }
        out.push(`<blockquote dir="auto">${blocks(q.join("\n"), codeActions)}</blockquote>`); continue;
      }
      if (/^[ \t]*\|.*\|[ \t]*$/.test(line) && i + 1 < lines.length && /^[ \t]*\|?[ \t]*:?-{2,}:?[ \t]*(\|[ \t]*:?-{2,}:?[ \t]*)*\|?[ \t]*$/.test(lines[i + 1])) {
        flush(); const rows = [];
        while (i < lines.length && /^[ \t]*\|.*\|[ \t]*$/.test(lines[i])) { rows.push(lines[i]); i++; }
        out.push(table(rows)); continue;
      }
      if (/^[ \t]*!\[[^\]]*\]\(https:\/\/[^\s)]+\)[ \t]*$/.test(line)) {        // one or more image lines = a gallery
        flush(); const imgs = [];
        while (i < lines.length && /^[ \t]*!\[[^\]]*\]\(https:\/\/[^\s)]+\)[ \t]*$/.test(lines[i])) { imgs.push(lines[i].trim()); i++; }
        out.push(`<div class="wv-gallery${imgs.length > 1 ? " many" : ""}">${imgs.map(inline).join("")}</div>`); continue;
      }
      if (/^[ \t]*([-*+]|\d+[.)])[ \t]+/.test(line)) { flush(); const r = list(lines, i); out.push(r.html); i = r.next; continue; }
      para.push(line.trim()); i++;
    }
    flush();
    return out.join("");
  }
  function mathBlock(src) { return `<div class="wv-math wv-lazy" data-kind="math" data-src="${esc(src.trim())}" dir="ltr"><code>${esc(src.trim())}</code></div>`; }
  function list(lines, i) {
    const base = /^([ \t]*)/.exec(lines[i])[1].length;
    const ordered = /^[ \t]*\d+[.)]/.test(lines[i]);
    const items = [];
    while (i < lines.length) {
      const l = lines[i];
      if (!l.trim()) { if (i + 1 < lines.length && /^[ \t]*([-*+]|\d+[.)])[ \t]+/.test(lines[i + 1])) { i++; continue; } break; }
      const ind = /^([ \t]*)/.exec(l)[1].length;
      const m = /^[ \t]*([-*+]|\d+[.)])[ \t]+(.*)$/.exec(l);
      if (m && ind <= base) { items.push({ text: m[2], sub: [] }); i++; continue; }
      if (ind > base && items.length) { items[items.length - 1].sub.push(l.slice(Math.min(ind, base + 2))); i++; continue; }
      break;
    }
    const li = items.map((it) => {
      const task = /^\[( |x|X)\][ \t]+(.*)$/.exec(it.text);
      const head = task ? `<label class="wv-task"><input type="checkbox" ${task[1] !== " " ? "checked" : ""}> <span>${inline(task[2])}</span></label>` : inline(it.text);
      return `<li dir="auto">${head}${it.sub.length ? blocks(it.sub.join("\n")) : ""}</li>`;
    }).join("");
    return { html: ordered ? `<ol>${li}</ol>` : `<ul>${li}</ul>`, next: i };
  }
  function cells(row) { return row.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim()); }
  function table(rows) {
    const head = cells(rows[0]), aligns = cells(rows[1]).map((c) => /^:-+:$/.test(c) ? "center" : /-:$/.test(c) ? "left" : "");
    const body = rows.slice(2).map(cells);
    const numeric = head.map((_, c) => body.length > 0 && body.every((r) => /^[-+]?[\d٠-٩,.]+%?$/.test((r[c] || "").replace(/\s/g, ""))));
    const td = (c, k, tag) => `<${tag}${aligns[k] ? ` style="text-align:${aligns[k]}"` : ""}${numeric[k] ? ' class="num"' : ""}>${inline(c ?? "")}</${tag}>`;
    return `<div class="wv-table"><div class="wv-tools"><button type="button" class="wv-btn" data-act="csv">CSV</button><button type="button" class="wv-btn" data-act="copy-table">${T("نسخ", "Copy")}</button></div>` +
      `<div class="wv-scroll"><table dir="auto"><thead><tr>${head.map((c, k) => td(c, k, "th")).join("")}</tr></thead><tbody>${body.map((r) => `<tr>${head.map((_, k) => td(r[k], k, "td")).join("")}</tr>`).join("")}</tbody></table></div></div>`;
  }

  /* ------------------------------------------------------------ fenced blocks */
  function json(code) {
    const parse = (t) => { try { return { ok: true, v: JSON.parse(t) }; } catch (e) { return { ok: false, err: e.message }; } };
    const first = parse(code);
    if (first.ok) return first;
    // models sometimes write "with JSON {" after the fence name or leave a trailing comma: take the object itself
    const a = code.search(/[\[{]/), b = Math.max(code.lastIndexOf("}"), code.lastIndexOf("]"));
    if (a >= 0 && b > a) { const again = parse(code.slice(a, b + 1).replace(/,\s*([}\]])/g, "$1")); if (again.ok) return again; }
    return first;
  }
  // when the data is not valid JSON, still show what the block said as a plain list instead of hiding it
  function salvage(code) {
    const items = []; const re = /"(title|name|text|date|summary)"\s*:\s*"((?:[^"\\\n]|\\.)*)"/g; let m;
    while ((m = re.exec(code))) {
      if ((m[1] === "title" || m[1] === "name") || !items.length) items.push({ title: "", text: "", date: "" });
      const it = items[items.length - 1], v = m[2].replace(/\\"/g, '"');
      if (m[1] === "title" || m[1] === "name") it.title = v; else if (m[1] === "date") it.date = v; else it.text = it.text ? it.text + " — " + v : v;
    }
    return items.length ? `<ul class="wv-salvage">${items.map((it) => `<li dir="auto">${it.date ? `<b>${esc(it.date)}</b> ` : ""}${it.title ? `<b>${esc(it.title)}</b>` : ""}${it.text ? (it.title ? " — " : "") + esc(it.text) : ""}</li>`).join("")}</ul>` : "";
  }
  function failed(kind, why, code) {
    return `<div class="wv-fail"><b>${esc(T("تعذّر عرض", "Could not show") + " " + kind)}</b>: ${esc(why)}<details><summary>${T("المصدر", "Source")}</summary><pre dir="ltr">${esc(code)}</pre></details></div>`;
  }
  function renderFence(f, codeActions) {
    const lang = String(f.lang || "").toLowerCase();
    const VIS = ["mermaid", "math", "latex", "tex", "tree", "chart", "compare", "steps", "timeline", "cards"];
    if (f.open && VIS.includes(lang)) {
      return STREAMING ? `<div class="wv-diagram"><div class="wv-loading">${T("… يكتب", "… writing")}</div></div>`
        : failed(lang, T("انقطع الرد قبل اكتمال الرسم", "the reply was cut off before the visual was complete"), f.code);
    }
    if (!f.open) {
      try {
        if ((lang === "mermaid" || lang === "math") && STREAMING) return `<div class="wv-diagram"><div class="wv-loading">${T("… يكتب", "… writing")}</div></div>`;
        if (lang === "mermaid") return `<div class="wv-diagram wv-lazy" data-kind="mermaid" data-src="${esc(f.code)}"><div class="wv-loading">${T("… يرسم المخطط", "… drawing the diagram")}</div></div>`;
        if (lang === "math" || lang === "latex" || lang === "tex") return `<div class="wv-math wv-lazy" data-kind="math" data-src="${esc(f.code)}" dir="ltr"><code>${esc(f.code)}</code></div>`;
        if (lang === "tree") return tree(f.code);
        if (["chart", "compare", "steps", "timeline", "cards"].includes(lang)) {
          const j = json(f.code);
          if (!j.ok) { const sv = lang === "chart" ? "" : salvage(f.code); return sv ? `<div class="wv-fail">${esc(T("بيانات الرسم غير صالحة، فعُرضت كقائمة", "The visual's data was invalid, shown as a list"))}${sv}<details><summary>${T("المصدر", "Source")}</summary><pre dir="ltr">${esc(f.code)}</pre></details></div>` : failed(lang, T("صيغة البيانات غير صحيحة", "invalid data") + ` (${j.err})`, f.code); }
          return ({ chart, compare, steps, timeline, cards })[lang](j.v, f.code);
        }
      } catch (e) { return failed(lang, e.message, f.code); }
    }
    const acts = codeActions ? codeActions(f.lang, f.code) : "";
    return `<div class="md-code wv-code" data-lang="${esc(f.lang || "")}"><div class="md-bar"><span>${esc(f.lang || "code")}${f.open ? " …" : ""}</span><span class="md-acts">${acts}</span></div><pre dir="ltr"><code>${highlight(f.code, f.lang)}</code></pre></div>`;
  }

  /* charts: drawn here from the rows the answer carries; nothing is drawn from numbers that are not there */
  let CTX = "";                                  // what the user and the tools actually gave in this conversation (numbers are checked against it)
  const note = (t, reset) => { CTX = ((reset ? "" : CTX + "\n") + String(t || "")).slice(-60000); };
  const numbersIn = (t) => {
    const set = new Set();
    const norm = String(t).replace(/[٠-٩]/g, (d) => "٠١٢٣٤٥٦٧٨٩".indexOf(d)).replace(/[۰-۹]/g, (d) => "۰۱۲۳۴۵۶۷۸۹".indexOf(d)).replace(/٫/g, ".").replace(/٬/g, ",")
      .replace(/(\d),(?=\d{3}(?!\d))/g, "$1");
    for (const m of norm.matchAll(/\d+(?:\.\d+)?/g)) set.add(String(parseFloat(m[0])));
    return set;
  };
  function provenance(values) {
    if (!CTX.trim() || !values.length) return "";
    const have = numbersIn(CTX), hit = values.filter((v) => have.has(String(Math.abs(v)))).length;
    if (hit === values.length) return `<div class="wv-src ok" dir="auto">${T("✓ كل الأرقام موجودة في رسالتك أو نتائج الأدوات", "✓ every number is in your message or a tool result")}</div>`;
    if (hit > 0) return `<div class="wv-src warn" dir="auto">${T("بعض الأرقام لم ترد في رسالتك (قد تكون محسوبة منها): راجعها", "Some numbers are not in your message (they may be computed from it): check them")}</div>`;
    return `<div class="wv-src warn" dir="auto">${T("لم أجد هذه الأرقام في رسالتك ولا في نتائج الأدوات: هي من معرفة النموذج وقد تكون تقريبية. راجع مصدرها قبل الاعتماد عليها", "These numbers are not in your message or any tool result: they come from the model's own knowledge and may be approximate. Check their source before relying on them")}</div>`;
  }
  const PALETTE = ["var(--wv-c1)", "var(--wv-c2)", "var(--wv-c3)", "var(--wv-c4)", "var(--wv-c5)", "var(--wv-c6)"];
  const fmt = (v) => Math.abs(v) >= 1e6 ? (v / 1e6).toFixed(1).replace(/\.0$/, "") + "M" : Math.abs(v) >= 1e4 ? (v / 1e3).toFixed(1).replace(/\.0$/, "") + "K" : String(Math.round(v * 100) / 100);
  function validChart(c) {
    const type = String(c.type || "bar").toLowerCase();
    if (!["bar", "line", "area", "pie", "scatter"].includes(type)) throw new Error(T("نوع غير معروف: ", "unknown type: ") + type);
    const series = Array.isArray(c.series) ? c.series : Array.isArray(c.data) ? [{ name: c.name || "", data: c.data }] : null;
    if (!series || !series.length) throw new Error(T("لا توجد بيانات", "no data"));
    if (type === "scatter") {
      for (const s of series) if (!Array.isArray(s.data) || !s.data.length || !s.data.every((p) => Array.isArray(p) && p.length === 2 && p.every(Number.isFinite))) throw new Error(T("نقاط غير صالحة", "invalid points"));
      return { type, series, labels: [] };
    }
    const labels = Array.isArray(c.labels) ? c.labels.map(String) : null;
    if (!labels || !labels.length) throw new Error(T("لا توجد عناوين للقيم", "no labels"));
    for (const s of series) {
      if (!Array.isArray(s.data) || s.data.length !== labels.length) throw new Error(T("عدد القيم لا يساوي عدد العناوين", "values and labels differ in count"));
      if (!s.data.every(Number.isFinite)) throw new Error(T("قيمة ليست رقماً", "a value is not a number"));
    }
    if (type === "pie" && (series.length !== 1 || series[0].data.some((v) => v < 0))) throw new Error(T("الدائري يحتاج سلسلة واحدة موجبة", "a pie needs one positive series"));
    return { type, series, labels };
  }
  function chart(c, code) {
    let v; try { v = validChart(c); } catch (e) { return failed(T("المخطط", "chart"), e.message, code); }
    const W = 600, H = 300, L = 52, R = 16, TOP = 16, B = 46;
    const title = c.title ? `<div class="wv-ctitle" dir="auto">${esc(c.title)}</div>` : "";
    const unit = c.unit ? `<span class="wv-unit" dir="auto">${esc(c.unit)}</span>` : "";
    const legend = v.series.length > 1 || v.type === "pie" ? `<div class="wv-legend">${(v.type === "pie" ? v.labels : v.series.map((s) => s.name || "")).map((n, k) => `<span><i style="background:${PALETTE[k % 6]}"></i>${esc(n)}</span>`).join("")}</div>` : "";
    const values = v.type === "scatter" ? v.series.flatMap((s) => s.data.flat()) : v.series.flatMap((s) => s.data);
    const src = (c.source ? `<div class="wv-src" dir="auto">${T("المصدر: ", "Source: ")}${inline(String(c.source))}</div>` : `<div class="wv-src warn" dir="auto">${T("المصدر غير مذكور: تحقّق من الأرقام قبل الاعتماد عليها", "No source given: check the numbers before relying on them")}</div>`) + provenance(values);
    let svg = "";
    const tip = (txt) => `<title>${esc(txt)}</title>`;
    if (v.type === "pie") {
      const d = v.series[0].data, tot = d.reduce((a, b) => a + b, 0) || 1, cx = W / 2, cy = H / 2, r = 120;
      let a0 = -Math.PI / 2;
      svg = d.map((val, k) => {
        const a1 = a0 + (val / tot) * Math.PI * 2, large = a1 - a0 > Math.PI ? 1 : 0;
        const p = (a) => `${(cx + r * Math.cos(a)).toFixed(1)} ${(cy + r * Math.sin(a)).toFixed(1)}`;
        const mid = (a0 + a1) / 2, lx = cx + (r + 18) * Math.cos(mid), ly = cy + (r + 18) * Math.sin(mid);
        const path = d.length === 1 ? `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${PALETTE[k % 6]}" data-tip="${esc(v.labels[k] + ": " + fmt(val))}">${tip(v.labels[k] + ": " + val)}</circle>`
          : `<path d="M${cx} ${cy}L${p(a0)}A${r} ${r} 0 ${large} 1 ${p(a1)}Z" fill="${PALETTE[k % 6]}" stroke="var(--wv-bg)" stroke-width="2" data-tip="${esc(`${v.labels[k]}: ${fmt(val)} (${Math.round(val / tot * 100)}%)`)}">${tip(`${v.labels[k]}: ${val}`)}</path>`;
        const lab = val / tot > 0.04 ? `<text x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" text-anchor="middle" class="wv-tick">${Math.round(val / tot * 100)}%</text>` : "";
        a0 = a1; return path + lab;
      }).join("");
    } else {
      let xs = null, ymin, ymax, xmin, xmax;
      if (v.type === "scatter") {
        const pts = v.series.flatMap((s) => s.data);
        xmin = Math.min(...pts.map((p) => p[0])); xmax = Math.max(...pts.map((p) => p[0]));
        ymin = Math.min(0, ...pts.map((p) => p[1])); ymax = Math.max(...pts.map((p) => p[1]));
      } else {
        const all = v.series.flatMap((s) => s.data);
        ymin = Math.min(0, ...all); ymax = Math.max(0, ...all);
      }
      if (ymax === ymin) ymax = ymin + 1;
      const step = (() => { const raw = (ymax - ymin) / 5, p = Math.pow(10, Math.floor(Math.log10(raw))); return [1, 2, 2.5, 5, 10].map((m) => m * p).find((s) => s >= raw); })();
      ymin = Math.floor(ymin / step) * step; ymax = Math.ceil(ymax / step) * step;
      const Y = (val) => TOP + (H - TOP - B) * (1 - (val - ymin) / (ymax - ymin));
      const PW = W - L - R;
      let grid = "";
      for (let t = ymin; t <= ymax + 1e-9; t += step) grid += `<line x1="${L}" x2="${W - R}" y1="${Y(t).toFixed(1)}" y2="${Y(t).toFixed(1)}" class="wv-grid"/><text x="${L - 6}" y="${(Y(t) + 4).toFixed(1)}" text-anchor="end" class="wv-tick">${fmt(t)}</text>`;
      if (v.type === "scatter") {
        if (xmax === xmin) xmax = xmin + 1;
        const X = (x) => L + PW * (x - xmin) / (xmax - xmin);
        xs = [0, 0.25, 0.5, 0.75, 1].map((f) => `<text x="${X(xmin + f * (xmax - xmin)).toFixed(1)}" y="${H - B + 18}" text-anchor="middle" class="wv-tick">${fmt(xmin + f * (xmax - xmin))}</text>`).join("");
        svg = grid + xs + v.series.map((s, k) => s.data.map((p) => `<circle cx="${X(p[0]).toFixed(1)}" cy="${Y(p[1]).toFixed(1)}" r="5" fill="${PALETTE[k % 6]}" fill-opacity=".8" data-tip="${esc(`${s.name ? s.name + ": " : ""}(${p[0]}, ${p[1]})`)}">${tip(`(${p[0]}, ${p[1]})`)}</circle>`).join("")).join("");
        if (c.xLabel || c.yLabel) svg += `<text x="${L + PW / 2}" y="${H - 6}" text-anchor="middle" class="wv-axis">${esc(c.xLabel || "")}</text><text x="12" y="${TOP + 4}" class="wv-axis">${esc(c.yLabel || "")}</text>`;
      } else {
        const n = v.labels.length, band = PW / n;
        const cxOf = (k) => L + band * (k + 0.5);
        const every = Math.ceil(n / 12);
        const xl = v.labels.map((lab, k) => k % every ? "" : `<text x="${cxOf(k).toFixed(1)}" y="${H - B + 18}" text-anchor="middle" class="wv-tick">${esc(lab.length > 14 ? lab.slice(0, 13) + "…" : lab)}</text>`).join("");
        let marks = "";
        if (v.type === "bar") {
          const g = v.series.length, bw = Math.min(46, band * 0.8 / g);
          v.series.forEach((s, j) => s.data.forEach((val, k) => {
            const x = cxOf(k) - (g * bw) / 2 + j * bw, y0 = Y(Math.max(0, val)), y1 = Y(Math.min(0, val));
            marks += `<rect x="${x.toFixed(1)}" y="${y0.toFixed(1)}" width="${(bw - 2).toFixed(1)}" height="${Math.max(1, y1 - y0).toFixed(1)}" rx="3" fill="${PALETTE[j % 6]}" data-tip="${esc(`${v.labels[k]}${s.name ? " · " + s.name : ""}: ${fmt(val)}${c.unit ? " " + c.unit : ""}`)}">${tip(`${v.labels[k]}: ${val}`)}</rect>`;
            if (g === 1 && n <= 12) marks += `<text x="${(x + bw / 2 - 1).toFixed(1)}" y="${(y0 - 5).toFixed(1)}" text-anchor="middle" class="wv-val">${fmt(val)}</text>`;
          }));
        } else {
          v.series.forEach((s, j) => {
            const pts = s.data.map((val, k) => `${cxOf(k).toFixed(1)},${Y(val).toFixed(1)}`);
            if (v.type === "area") marks += `<path d="M${cxOf(0).toFixed(1)},${Y(Math.max(ymin, 0)).toFixed(1)}L${pts.join("L")}L${cxOf(n - 1).toFixed(1)},${Y(Math.max(ymin, 0)).toFixed(1)}Z" fill="${PALETTE[j % 6]}" fill-opacity=".18"/>`;
            marks += `<polyline points="${pts.join(" ")}" fill="none" stroke="${PALETTE[j % 6]}" stroke-width="2.5" stroke-linejoin="round"/>`;
            marks += s.data.map((val, k) => `<circle cx="${cxOf(k).toFixed(1)}" cy="${Y(val).toFixed(1)}" r="4" fill="${PALETTE[j % 6]}" data-tip="${esc(`${v.labels[k]}${s.name ? " · " + s.name : ""}: ${fmt(val)}${c.unit ? " " + c.unit : ""}`)}">${tip(`${v.labels[k]}: ${val}`)}</circle>`).join("");
          });
        }
        svg = grid + xl + `<line x1="${L}" x2="${W - R}" y1="${Y(Math.max(ymin, 0)).toFixed(1)}" y2="${Y(Math.max(ymin, 0)).toFixed(1)}" class="wv-axisline"/>` + marks;
      }
    }
    const data = esc(JSON.stringify({ type: v.type, labels: v.labels, series: v.series.map((s) => ({ name: s.name || "", data: s.data })) }));
    return `<div class="wv-chart" data-chart="${data}">${title}<div class="wv-tools">${unit}<button type="button" class="wv-btn" data-act="chart-csv">CSV</button><button type="button" class="wv-btn" data-act="chart-svg">SVG</button></div>` +
      `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(c.title || "chart")}" class="wv-svg" direction="ltr">${svg}</svg>${legend}${src}<div class="wv-tip" hidden></div></div>`;
  }
  const list_ = (a) => (Array.isArray(a) ? a : []).filter((x) => x != null && String(x).trim());
  function compare(c, code) {
    const opts = list_(c.options).filter((o) => o && o.name);
    if (opts.length < 2 && !(c.table && Array.isArray(c.table.rows))) return failed(T("المقارنة", "comparison"), T("تحتاج خيارين على الأقل", "needs at least two options"), code);
    const cardsHtml = opts.map((o, k) => `<div class="wv-opt" style="--wv-accent:${PALETTE[k % 6]}"><div class="wv-opt-h" dir="auto">${esc(o.icon || "")} ${esc(o.name)}</div>${o.summary ? `<p dir="auto">${inline(o.summary)}</p>` : ""}` +
      (list_(o.pros).length ? `<ul class="wv-pros">${list_(o.pros).map((p) => `<li dir="auto">${inline(p)}</li>`).join("")}</ul>` : "") +
      (list_(o.cons).length ? `<ul class="wv-cons">${list_(o.cons).map((p) => `<li dir="auto">${inline(p)}</li>`).join("")}</ul>` : "") + "</div>").join("");
    let tbl = "";
    if (c.table && Array.isArray(c.table.columns) && Array.isArray(c.table.rows)) {
      const rows = ["| " + c.table.columns.map((x) => String(x).replace(/\|/g, "/")).join(" | ") + " |", "|" + c.table.columns.map(() => "---").join("|") + "|",
        ...c.table.rows.map((r) => "| " + (Array.isArray(r) ? r : []).map((x) => String(x ?? "").replace(/\|/g, "/")).join(" | ") + " |")];
      tbl = table(rows);
    }
    return `<div class="wv-compare" dir="auto">${c.title ? `<div class="wv-ctitle" dir="auto">${esc(c.title)}</div>` : ""}${opts.length ? `<div class="wv-opts">${cardsHtml}</div>` : ""}${tbl}${c.verdict ? `<div class="wv-verdict" dir="auto">${inline(c.verdict)}</div>` : ""}</div>`;
  }
  function steps(c, code) {
    const st = list_(c.steps).filter((s) => s && (s.title || s.text));
    if (!st.length) return failed(T("الخطوات", "steps"), T("لا توجد خطوات", "no steps"), code);
    return `<div class="wv-steps" dir="auto">${c.title ? `<div class="wv-ctitle" dir="auto">${esc(c.title)}</div>` : ""}<ol>${st.map((s, k) => `<li><span class="wv-num">${k + 1}</span><div><b dir="auto">${inline(s.title || "")}</b>${s.text ? `<p dir="auto">${inline(s.text)}</p>` : ""}</div></li>`).join("")}</ol></div>`;
  }
  function timeline(c, code) {
    const it = list_(c.items || c.events).filter((s) => s && (s.title || s.text));
    if (!it.length) return failed(T("الخط الزمني", "timeline"), T("لا توجد أحداث", "no events"), code);
    return `<div class="wv-timeline" dir="auto">${c.title ? `<div class="wv-ctitle" dir="auto">${esc(c.title)}</div>` : ""}${it.map((s) => `<div class="wv-ev"><div class="wv-date" dir="auto">${esc(s.date || "")}</div><div class="wv-dot"></div><div><b dir="auto">${inline(s.title || "")}</b>${s.text ? `<p dir="auto">${inline(s.text)}</p>` : ""}</div></div>`).join("")}</div>`;
  }
  function cards(c, code) {
    const it = list_(c.items || c.cards).filter((s) => s && (s.title || s.text));
    if (!it.length) return failed(T("البطاقات", "cards"), T("لا توجد عناصر", "no items"), code);
    return `<div class="wv-cards" dir="auto">${c.title ? `<div class="wv-ctitle" dir="auto">${esc(c.title)}</div>` : ""}<div class="wv-grid">${it.map((s, k) => `<div class="wv-card" style="--wv-accent:${PALETTE[k % 6]}">${s.icon ? `<div class="wv-icon">${esc(String(s.icon).slice(0, 4))}</div>` : ""}<b dir="auto">${inline(s.title || "")}</b>${s.text ? `<p dir="auto">${inline(s.text)}</p>` : ""}</div>`).join("")}</div></div>`;
  }
  function tree(code) {
    const rows = code.split("\n").filter((l) => l.trim()).map((l) => {
      const name = l.replace(/^[\s│├└─|`+\\-]*/, "").trim(), depth = Math.round((l.length - l.replace(/^[\s│├└─|`+\\-]*/, "").length) / 2);
      const dir = /\/$/.test(name) || !/\.[A-Za-z0-9]+(\s|$)/.test(name.split(/\s+#|\s+—|\s+-\s/)[0]);
      const [file, ...note] = name.split(/\s+(?:#|—|--)\s*/);
      return `<div class="wv-row" style="padding-inline-start:${Math.min(depth, 12) * 14}px"><span>${dir ? "📁" : "📄"}</span> <code>${esc(file)}</code>${note.length ? ` <span class="wv-note" dir="auto">${esc(note.join(" "))}</span>` : ""}</div>`;
    }).join("");
    return `<div class="wv-tree" dir="ltr"><div class="wv-tools"><button type="button" class="wv-btn" data-act="copy-tree">${T("نسخ", "Copy")}</button></div>${rows}<pre hidden>${esc(code)}</pre></div>`;
  }

  /* ------------------------------------------------------------ the planner: which visual (if any) fits a request */
  const RULES = [
    { kind: "compare", re: /قارن|مقارنة|الفرق بين|أفضل من|ايش الفرق|وش الفرق|مقابل|\bvs\.?\b|versus|compare|difference between|pros and cons|مزايا وعيوب|إيجابيات|سلبيات/i },
    { kind: "steps", re: /كيف (أ|ا)?(سوي|عمل|ثبت|ركب|ابدأ|أبدأ)|خطوات|طريقة|شرح لي كيف|how to|step by step|steps to|guide me|install/i },
    { kind: "mermaid", re: /كيف (يعمل|يشتغل|تعمل|تشتغل)|آلية|دورة|مراحل|معمارية|بنية النظام|هيكل|مخطط|تدفق|flow|architecture|how (does|do) .* work|process|pipeline|lifecycle|diagram|workflow|decision tree|شجرة قرار/i },
    { kind: "timeline", re: /تاريخ|تسلسل زمني|متى|مراحل تطور|عبر السنين|history|timeline|chronolog|evolution of/i },
    { kind: "chart", re: /رسم بياني|مخطط بياني|إحصائ|نسبة|نسب|أرقام|بيانات|حلل|تحليل|اتجاه|نمو|مبيعات|chart|graph|plot|statistic|trend|analy[sz]e|data|growth|sales|percent/i },
    { kind: "math", re: /معادلة|اشتق|تكامل|احسب|برهن|صيغة رياضية|equation|derivative|integral|formula|prove|solve for/i },
    { kind: "tree", re: /هيكل (الملفات|المشروع)|تطبيق|مشروع برمجي|ابني|بناء (تطبيق|موقع|نظام)|file structure|project structure|build an? (app|application|system|website)/i },
    { kind: "cards", re: /مميزات|فوائد|أهم النقاط|نصائح|ميزات|features|benefits|tips|key points|advantages/i },
  ];
  function plan(text, ctx) {
    const t = String(text || "");
    ctx = ctx || {};
    const words = t.trim().split(/\s+/).length;
    if (words <= 3 && !ctx.file && /^(هلا|مرحبا|السلام|hi|hello|hey|شكرا|thanks|تمام|ok)/i.test(t.trim())) return { kinds: [], hint: "" };
    const kinds = RULES.filter((r) => r.re.test(t)).map((r) => r.kind);
    if (ctx.file && /xlsx|xls|csv|جدول|excel|إكسل|اكسل/i.test(ctx.file + " " + t)) { if (!kinds.includes("chart")) kinds.unshift("chart"); }
    if ((t.match(/[\p{L}]+[\s:：=-]*\d[\d.,٠-٩]*/gu) || []).length >= 3 && !kinds.includes("chart")) kinds.push("chart");
    const uniq = [...new Set(kinds)].slice(0, 3);
    if (!uniq.length) return { kinds: [], hint: "" };
    const why = { compare: "a ```compare block (and a short recommendation fitted to what the user said they need)", steps: "a ```steps block with numbered stages", mermaid: "a ```mermaid diagram of the process or architecture you explain", timeline: "a ```timeline block of the dated events", chart: "a ```chart block ONLY with numbers that are in the user's message, an attached file or a tool result (state the source); with no real numbers use text or a table", math: "a ```math block for the formulas", tree: "a ```tree block of the project's files, plus ```mermaid for its architecture", cards: "a ```cards block of the key points" };
    return { kinds: uniq, hint: "VISUAL PLAN for this request (use only what genuinely helps; plain text is fine when it does not): " + uniq.map((k) => why[k]).join("; ") + "." };
  }
  const F = "```";
  const ex = (name, body) => `${F}${name}\n${body}\n${F}`;
  const GUIDE = [
    "VISUAL ANSWERS: the chat draws the fenced blocks below. Use one only when it really helps the reader see or understand; most answers stay plain text, and greetings, short facts and opinions never get a visual.",
    "Write the fence name alone on the opening line and valid, compact JSON (a few short items, no comments, no trailing commas) from the next line on. Examples:",
    ex("mermaid", 'flowchart LR\n  A["User"] --> B["Server"] --> C{"OK?"}\n  C -->|yes| D["Done"]'),
    "(mermaid: processes, flows, architectures, sequences, decision trees; quote every label that has spaces or Arabic)",
    ex("chart", '{"type":"bar","title":"Monthly sales","labels":["Jan","Feb"],"series":[{"name":"2026","data":[120,150]}],"unit":"thousand SAR","source":"the numbers you sent"}'),
    "(chart types: bar, line, area, pie, scatter. ONLY numbers the user gave, a file holds or a tool returned; never invent, estimate or round numbers to make a chart; with no real numbers use text or a table)",
    ex("compare", '{"title":"A vs B","options":[{"name":"A","summary":"…","pros":["…"],"cons":["…"]},{"name":"B","summary":"…","pros":["…"],"cons":["…"]}],"table":{"columns":["Criterion","A","B"],"rows":[["…","…","…"]]},"verdict":"…"}'),
    ex("steps", '{"title":"…","steps":[{"title":"…","text":"…"}]}'),
    ex("timeline", '{"items":[{"date":"1969","title":"…","text":"…"}]}'),
    ex("cards", '{"items":[{"icon":"⚡","title":"…","text":"…"}]}'),
    "Also: a tree block for a project's file structure (indented names, a trailing / for folders, \"# note\" after a name); formulas in LaTeX as $x^2$ inline or $$…$$ on their own lines; Markdown tables for small exact comparisons; ![caption](https://…) only for real image addresses you were given, never made-up links; :::details Title … ::: (on their own lines) for long technical detail a reader may skip.",
    "Never put a label, number or specification in a visual that is not true. Keep the text around a visual short: what it shows and what to take from it.",
  ].join("\n");
  const GUIDE_SHORT = `In your final reply the chat can draw fenced blocks: ${F}mermaid (process/architecture diagrams), ${F}chart (JSON {"type","labels","series":[{"name","data"}],"unit","source"}: only real numbers from the user, a file or a tool), ${F}compare, ${F}steps, ${F}timeline, ${F}cards (JSON), ${F}tree (file structure), LaTeX as $x$ or $$x$$. Put the fence name alone on its line and the JSON on the next lines. Use one only when it helps, never with invented data.`;

  /* ------------------------------------------------------------ after insertion: diagrams, math, tooltips, buttons */
  const loaded = {};
  function load(src) {
    if (!loaded[src]) loaded[src] = new Promise((ok, no) => { const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = () => no(new Error("could not load " + src)); document.head.append(s); });
    return loaded[src];
  }
  function loadCss(href) { if (document.querySelector(`link[href="${href}"]`)) return; const l = document.createElement("link"); l.rel = "stylesheet"; l.href = href; document.head.append(l); }
  const dark = () => { const m = /(\d+)\D+(\d+)\D+(\d+)/.exec(getComputedStyle(document.body).backgroundColor || ""); return m ? (+m[1] * 299 + +m[2] * 587 + +m[3] * 114) / 1000 < 128 : true; };
  let mmCount = 0;
  async function hydrate(root) {
    root = root || document;
    for (const el of root.querySelectorAll(".wv-lazy:not([data-done])")) {
      el.dataset.done = "1";
      const src = el.getAttribute("data-src") || "";
      if (el.dataset.kind === "mermaid") {
        try {
          await load(VENDOR + "mermaid.min.js");
          const dk = dark(), cs = getComputedStyle(el), acc = (cs.getPropertyValue("--wv-acc") || "#8b5cf6").trim();
          window.mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: "base", fontFamily: getComputedStyle(document.body).fontFamily, flowchart: { htmlLabels: false, curve: "basis" },
            themeVariables: dk ? { darkMode: true, background: "transparent", primaryColor: "#2a2350", primaryTextColor: "#ecebf7", primaryBorderColor: acc, lineColor: "#a3a6c4", secondaryColor: "#1d3b33", tertiaryColor: "#1c1f38", edgeLabelBackground: "#1c1f38", noteBkgColor: "#2a2350", noteTextColor: "#ecebf7", actorBkg: "#2a2350", actorTextColor: "#ecebf7", signalColor: "#a3a6c4", signalTextColor: "#ecebf7" }
              : { background: "transparent", primaryColor: "#efeafe", primaryTextColor: "#18162b", primaryBorderColor: acc, lineColor: "#5f5b78", secondaryColor: "#e7f7ef", tertiaryColor: "#f6f4fc", edgeLabelBackground: "#ffffff" } });
          const { svg } = await window.mermaid.render("wvm" + Date.now() + (mmCount++), src);
          el.innerHTML = `<div class="wv-tools"><button type="button" class="wv-btn" data-act="zoom">${T("تكبير", "Zoom")}</button><button type="button" class="wv-btn" data-act="diagram-svg">SVG</button></div>${svg}`;
        } catch (e) {
          el.innerHTML = failed(T("المخطط", "diagram"), String(e && e.message || e).split("\n")[0].slice(0, 160), src);
        }
      } else if (el.dataset.kind === "imath") {
        try {
          loadCss(VENDOR + "katex/katex.min.css");
          await load(VENDOR + "katex/katex.min.js");
          el.innerHTML = window.katex.renderToString(src, { displayMode: el.dataset.display === "1", throwOnError: false, trust: false });
        } catch (e) { /* the formula stays as text */ }
      } else if (el.dataset.kind === "math") {
        try {
          loadCss(VENDOR + "katex/katex.min.css");
          await load(VENDOR + "katex/katex.min.js");
          const whole = /\\begin\{|\\\\/.test(src), parts = whole ? [src] : src.split(/\n+/).filter((l) => l.trim());
          el.innerHTML = parts.map((l) => window.katex.renderToString(l, { displayMode: true, throwOnError: false, trust: false })).join("");
        } catch (e) { /* the formula stays as text */ }
      }
    }
  }
  document.addEventListener("click", (e) => {
    const b = e.target.closest && e.target.closest(".wv-btn");
    const img = e.target.closest && e.target.closest(".wv-img img, .wv-diagram svg");
    if (img && !b) { lightbox(img); return; }
    if (!b) return;
    const act = b.dataset.act;
    const done = (txt) => { const o = b.textContent; b.textContent = txt; setTimeout(() => { b.textContent = o; }, 1400); };
    const save = (name, text, type) => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([text], { type })); a.download = name; document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000); };
    const csvOf = (rows) => "﻿" + rows.map((r) => r.map((c) => /[",\n]/.test(String(c)) ? `"${String(c).replace(/"/g, '""')}"` : String(c)).join(",")).join("\n");
    if (act === "csv" || act === "copy-table") {
      const t = b.closest(".wv-table").querySelector("table");
      const rows = [...t.rows].map((r) => [...r.cells].map((c) => c.textContent.trim()));
      if (act === "csv") save("wonba-table.csv", csvOf(rows), "text/csv;charset=utf-8");
      else navigator.clipboard && navigator.clipboard.writeText(rows.map((r) => r.join("\t")).join("\n")).then(() => done("✓"));
    } else if (act === "chart-csv") {
      const d = JSON.parse(b.closest(".wv-chart").dataset.chart);
      const rows = d.type === "scatter" ? [["series", "x", "y"], ...d.series.flatMap((s) => s.data.map((p) => [s.name, p[0], p[1]]))]
        : [["", ...d.series.map((s) => s.name || "value")], ...d.labels.map((l, k) => [l, ...d.series.map((s) => s.data[k])])];
      save("wonba-chart.csv", csvOf(rows), "text/csv;charset=utf-8");
    } else if (act === "chart-svg" || act === "diagram-svg") {
      const svg = b.closest(".wv-chart, .wv-diagram").querySelector("svg");
      save("wonba-visual.svg", new XMLSerializer().serializeToString(svg), "image/svg+xml");
    } else if (act === "copy-tree") {
      navigator.clipboard && navigator.clipboard.writeText(b.closest(".wv-tree").querySelector("pre").textContent).then(() => done("✓"));
    } else if (act === "zoom") {
      lightbox(b.closest(".wv-diagram").querySelector("svg"));
    }
  });
  function lightbox(node) {
    const box = document.createElement("div"); box.className = "wv-lightbox"; box.tabIndex = -1;
    const inner = node.tagName === "IMG" ? `<img src="${esc(node.src)}" alt="${esc(node.alt)}">` : new XMLSerializer().serializeToString(node);
    box.innerHTML = `<button type="button" class="wv-close" aria-label="close">✕</button><div class="wv-stage">${inner}</div>`;
    let z = 1;
    const stage = box.querySelector(".wv-stage");
    const close = () => { box.remove(); document.removeEventListener("keydown", key); };
    const key = (ev) => { if (ev.key === "Escape") close(); };
    box.addEventListener("click", (ev) => { if (ev.target === box || ev.target.classList.contains("wv-close")) close(); else { z = z > 1 ? 1 : 2; stage.style.transform = `scale(${z})`; } });
    box.addEventListener("wheel", (ev) => { ev.preventDefault(); z = Math.min(5, Math.max(0.5, z * (ev.deltaY < 0 ? 1.15 : 0.87))); stage.style.transform = `scale(${z})`; }, { passive: false });
    document.addEventListener("keydown", key);
    document.body.append(box); box.focus();
  }
  document.addEventListener("mousemove", (e) => {
    const t = e.target.closest && e.target.closest("[data-tip]");
    const host = e.target.closest && e.target.closest(".wv-chart");
    document.querySelectorAll(".wv-tip:not([hidden])").forEach((x) => { if (!host || x.parentElement !== host) x.hidden = true; });
    if (!t || !host) return;
    const tip = host.querySelector(".wv-tip"), r = host.getBoundingClientRect();
    tip.textContent = t.getAttribute("data-tip"); tip.hidden = false;
    tip.style.left = Math.min(r.width - 10, Math.max(10, e.clientX - r.left + 12)) + "px"; tip.style.top = (e.clientY - r.top - 34) + "px";
  });
  // every answer inserted anywhere gets its diagrams and formulas drawn, without touching each insertion point
  const mo = new MutationObserver((list) => { for (const m of list) for (const n of m.addedNodes) if (n.nodeType === 1 && (n.matches(".wv-lazy") || n.querySelector(".wv-lazy"))) { hydrate(n.parentElement || n); return; } });
  const start = () => { mo.observe(document.body, { childList: true, subtree: true }); hydrate(document); };
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);

  let STREAMING = false;
  function render(md, opts) {
    STREAMING = !!(opts && opts.streaming);
    try { return `<div class="wv">${blocks(md, opts && opts.codeActions)}</div>`; } finally { STREAMING = false; }
  }
  window.WV = { VERSION, render, hydrate, plan, note, GUIDE, GUIDE_SHORT, highlight, validChart };
})();
