/* WONBA Studio probe: runs first inside every preview of a site being built (and inside the daily self-test).
   It keeps the page working in a sandboxed frame (storage and cookies in memory), sends a full-stack app's requests
   to /api/... to its own server in the studio, reports real errors, lets the user pick an element, follows links
   between the project's own pages, and in test mode presses the buttons to find errors that only show on a click.
   Settings come from window.__WONBA_CFG. */
(function () {
  "use strict";
  var cfg = window.__WONBA_CFG || {};
  var post = function (m) { m.__wonba = 1; try { parent.postMessage(m, "*"); } catch (e) { /* no parent */ } };
  var current = "";
  var seen = {};
  var count = 0;
  function report(msg, where) {
    msg = String(msg == null ? "" : msg).slice(0, 300);
    if (!msg || /__wonba|ResizeObserver loop/.test(msg)) return;
    var key = where + "|" + msg;
    if (seen[key] || count > 40) return;
    seen[key] = 1; count++;
    post({ t: "err", msg: msg, where: where, on: current });
  }

  /* storage: a sandboxed frame may not use the real one; an in-memory one keeps the page running, and it moves with the
     frame from page to page (window.name stays with the frame), so a cart filled on one page is there on the next */
  var NAME = "__wonba_store__:", kept = null;
  try { if (String(window.name).indexOf(NAME) === 0) kept = JSON.parse(String(window.name).slice(NAME.length)); } catch (e) { kept = null; }
  kept = kept && typeof kept === "object" ? kept : {};
  var stores = {};
  var keep = function () { try { window.name = NAME + JSON.stringify(stores); } catch (e) { /* too big or blocked */ } };
  function memory(init, name) {
    var data = {};
    Object.keys(init || {}).forEach(function (k) { data[k] = String(init[k]); });
    stores[name] = data;
    var sync = function () { stores[name] = data; keep(); if (cfg.sync && !cfg.test && name === "local") post({ t: "ls", name: name, data: data }); };
    return {
      getItem: function (k) { k = String(k); return Object.prototype.hasOwnProperty.call(data, k) ? data[k] : null; },
      setItem: function (k, v) { data[String(k)] = String(v); sync(); },
      removeItem: function (k) { delete data[String(k)]; sync(); },
      clear: function () { data = {}; sync(); },
      key: function (i) { return Object.keys(data)[i] || null; },
      get length() { return Object.keys(data).length; },
    };
  }
  try { void window.localStorage.length; } catch (e) {
    try {
      Object.defineProperty(window, "localStorage", { value: memory(kept.local || cfg.ls, "local"), configurable: true });
      Object.defineProperty(window, "sessionStorage", { value: memory(kept.session || {}, "session"), configurable: true });
      keep();
    } catch (e2) { /* left as it is */ }
  }
  try { void document.cookie; } catch (e) {
    var jar = {};
    try {
      Object.defineProperty(document, "cookie", { configurable: true,
        get: function () { return Object.keys(jar).map(function (k) { return k + "=" + jar[k]; }).join("; "); },
        set: function (v) { var p = String(v).split(";")[0], i = p.indexOf("="); if (i > 0) jar[p.slice(0, i).trim()] = p.slice(i + 1); } });
    } catch (e2) { /* left as it is */ }
  }

  /* the project's own data files (data.json, notes.txt) fetched by the page come from the project */
  var assets = cfg.assets || {};
  var assetOf = function (u) {
    if (!Object.keys(assets).length) return null;
    var s = String(u == null ? "" : u), p;
    if (/^[a-z][a-z0-9+.-]*:/i.test(s)) { try { var x = new URL(s); if (x.host !== "app.local") return null; p = x.pathname; } catch (e) { return null; } } else p = s;
    p = String(p).split(/[?#]/)[0];
    p = p.replace(/^(\.\.?\/)+/, "").replace(/^\/+/, "");
    if (!Object.prototype.hasOwnProperty.call(assets, p)) return null;
    var type = /\.json$/i.test(p) ? "application/json" : /\.svg$/i.test(p) ? "image/svg+xml" : /\.csv$/i.test(p) ? "text/csv" : "text/plain";
    return new Response(assets[p], { status: 200, headers: { "content-type": type + "; charset=utf-8" } });
  };
  if (!cfg.server && Object.keys(assets).length) {
    var plainFetch = window.fetch;
    window.fetch = function (input) { var a = assetOf(typeof Request !== "undefined" && input instanceof Request ? input.url : input); return a ? Promise.resolve(a) : plainFetch.apply(this, arguments); };
  }
  /* a full-stack app: its requests to /api/... go to its own server, which runs inside the studio */
  if (cfg.server) {
    var calls = {}, callSeq = 0, realFetch = window.fetch;
    var base = (function () { try { return new URL(document.baseURI); } catch (e) { return null; } })();
    var apiPath = function (u) {
      u = String(u == null ? "" : u).trim();
      var path;
      if (/^[a-z][a-z0-9+.-]*:/i.test(u) || /^\/\//.test(u)) {
        try { var x = new URL(u, base || undefined); if (x.host !== "app.local" && (!base || x.host !== base.host)) return null; path = x.pathname + x.search; } catch (e) { return null; }
      } else path = "/" + u.replace(/^null(?=\/)/, "").replace(/^(\.\.?\/)+/, "").replace(/^\/+/, "");
      return /^\/api(\/|\?|$)/.test(path) ? path : null;
    };
    var headersOf = function (h) {
      var o = {};
      if (!h) return o;
      if (Array.isArray(h)) h.forEach(function (p) { o[String(p[0]).toLowerCase()] = String(p[1]); });
      else if (typeof h.forEach === "function") h.forEach(function (v, k) { o[String(k).toLowerCase()] = String(v); });
      else Object.keys(h).forEach(function (k) { o[k.toLowerCase()] = String(h[k]); });
      return o;
    };
    var bodyOf = function (b, headers) {
      if (b == null) return Promise.resolve("");
      if (typeof b === "string") return Promise.resolve(b);
      if (typeof URLSearchParams !== "undefined" && b instanceof URLSearchParams) { if (!headers["content-type"]) headers["content-type"] = "application/x-www-form-urlencoded"; return Promise.resolve(b.toString()); }
      if (typeof FormData !== "undefined" && b instanceof FormData) { var o = {}; b.forEach(function (v, k) { if (typeof v === "string") o[k] = v; }); headers["content-type"] = "application/json"; return Promise.resolve(JSON.stringify(o)); }
      if (typeof Blob !== "undefined" && b instanceof Blob) return b.text();
      if (b instanceof ArrayBuffer || ArrayBuffer.isView(b)) return Promise.resolve(new TextDecoder().decode(b));
      return Promise.resolve(String(b));
    };
    window.fetch = function (input, init) {
      var isReq = typeof Request !== "undefined" && input instanceof Request;
      var asset = assetOf(isReq ? input.url : input);
      if (asset) return Promise.resolve(asset);
      var path = apiPath(isReq ? input.url : input);
      if (!path) return realFetch.apply(this, arguments);
      init = init || {};
      var method = String(init.method || (isReq ? input.method : "GET")).toUpperCase();
      var headers = headersOf(init.headers || (isReq ? input.headers : null));
      var bodyP = init.body !== undefined ? bodyOf(init.body, headers) : isReq && method !== "GET" && method !== "HEAD" ? input.clone().text() : Promise.resolve("");
      return bodyP.then(function (body) {
        return new Promise(function (resolve) {
          var id = ++callSeq;
          calls[id] = resolve;
          setTimeout(function () { if (calls[id]) { delete calls[id]; resolve({ status: 504, headers: { "content-type": "application/json" }, body: "{\"error\":\"The app's server did not answer\"}" }); } }, 30000);
          post({ t: "api", id: id, on: current, req: { method: method, url: path, headers: headers, body: body } });
        });
      }).then(function (r) {
        return new Response(r.status === 204 || r.status === 304 ? null : r.body, { status: r.status, headers: r.headers });
      });
    };
    window.addEventListener("message", function (e) {
      if (e.source !== parent) return;
      var m = e.data || {};
      if (m.__wonba !== 1 || m.t !== "api-res") return;
      var done = calls[m.id];
      if (done) { delete calls[m.id]; done(m.res); }
    });
  }

  /* errors */
  window.addEventListener("error", function (e) {
    var t = e.target;
    if (t && t !== window && t.tagName) {
      var u = t.src || t.href || "";
      if (u) report("تعذّر تحميل: " + u, "resource");
      return;
    }
    report((e.message || "خطأ") + (e.lineno ? " (سطر " + e.lineno + ")" : ""), "script");
  }, true);
  window.addEventListener("unhandledrejection", function (e) {
    var r = e.reason;
    report("Promise: " + (r && r.message ? r.message : String(r)), "promise");
  });
  var ce = console.error;
  console.error = function () {
    var a = [].slice.call(arguments).map(function (x) { return x && x.message ? x.message : typeof x === "object" ? (function () { try { return JSON.stringify(x); } catch (e) { return String(x); } })() : String(x); });
    report(a.join(" "), "console");
    return ce.apply(console, arguments);
  };

  /* moving between the project's own pages: a link, or a move by the page's script (location.href = "login.html",
     location.replace("/cart.html?id=3")), shows that page of the project in the studio, with its query string. In the
     self-test the page stays where it is. An address that starts with "/" is the app's root. */
  var local = function (h) { return h && !/^(https?:|mailto:|tel:|sms:|javascript:|data:|blob:|#|\/\/)/i.test(h); };
  var siteDir = (function () { try { return new URL(".", document.baseURI).pathname; } catch (e) { return "/"; } })();
  function pageOf(url) {                       // an address of this app, as the project's page and query (or null)
    var u;
    try { u = new URL(url, document.baseURI); } catch (e) { return null; }
    var p;
    if (u.host === "app.local") p = u.pathname.replace(/^\/+/, "");
    else if (u.protocol !== location.protocol && !/^about:/.test(location.href)) return null;
    else {
      var here = (function () { try { return new URL(document.baseURI); } catch (e) { return null; } })();
      if (!here || u.host !== here.host) return null;
      p = u.pathname.indexOf(siteDir) === 0 ? u.pathname.slice(siteDir.length) : u.pathname.replace(/^\/+/, "");
    }
    if (/^api(\/|$)/.test(p)) return null;
    return { page: p || "index.html", search: u.search };
  }
  function go(to) { if (!cfg.test) post({ t: "nav", href: to.page + to.search }); }
  document.addEventListener("click", function (e) {
    if (picking) return;
    var a = e.target && e.target.closest ? e.target.closest("a[href]") : null;
    if (!a) return;
    var h = a.getAttribute("href");
    if (/^#/.test(h || "")) return;
    var to = local(h) || /^https?:\/\/app\.local\//i.test(h) ? pageOf(h) : null;
    if (to) { e.preventDefault(); go(to); }
    else if (cfg.test) e.preventDefault();
  }, true);
  if (window.navigation && typeof navigation.addEventListener === "function") {
    navigation.addEventListener("navigate", function (e) {
      if (!e.cancelable || e.hashChange || e.downloadRequest) return;
      var to = pageOf(e.destination.url);
      if (!to && !cfg.test) return;
      e.preventDefault();                       // the frame never leaves the studio for another address
      if (to) setTimeout(function () { go(to); }, 0);
    });
  }
  /* a move made by the page's script: a page of the project opens in the studio; another site opens as usual
     (in the self-test the page stays where it is) */
  function moveTo(v) {
    var to = pageOf(String(v));
    if (to) go(to);
    else if (!cfg.test) location.href = v;
  }
  /* a form sent with GET to one of the project's pages (a search box with action="results.html") */
  window.addEventListener("submit", function (e) {
    var f = e.target;
    if (e.defaultPrevented || !f || (f.method || "get").toLowerCase() !== "get") return;
    var to = pageOf(f.getAttribute("action") || (cfg.page || "index.html"));
    if (!to) return;
    e.preventDefault();
    var q = new URLSearchParams(new FormData(f)).toString();
    go({ page: to.page, search: q ? "?" + q : "" });
  });
  /* the page's own address as the app would have it on a real server (scripts read it through __wonbaLoc) */
  var VORIGIN = "https://app.local";
  window.__wonbaLoc = {
    get href() { return VORIGIN + "/" + (cfg.page || "index.html") + (cfg.query || "") + location.hash; },
    get origin() { return VORIGIN; }, get protocol() { return "https:"; }, get host() { return "app.local"; }, get hostname() { return "app.local"; },
    get port() { return ""; }, get pathname() { return "/" + (cfg.page || "index.html"); }, get hash() { return location.hash; },
    get search() { return cfg.query || ""; },
    set search(v) { go({ page: cfg.page || "index.html", search: v ? (String(v).charAt(0) === "?" ? String(v) : "?" + v) : "" }); },
    set href(v) { moveTo(v); },
    assign: function (v) { moveTo(v); }, replace: function (v) { moveTo(v); },
    reload: function () { if (!cfg.test) location.reload(); },     // in the self-test the page stays as it is
    toString: function () { return this.href; },
  };

  if (cfg.test) {
    window.alert = function () {};
    window.confirm = function () { return true; };
    window.prompt = function () { return ""; };
    window.open = function () { return null; };
    window.print = function () {};
    document.addEventListener("submit", function (e) { e.preventDefault(); }, true);
  }

  /* what the page looks like once it has loaded */
  function label(el) {
    var t = (el.innerText || el.value || el.getAttribute("aria-label") || el.title || el.id || el.className || el.tagName || "").toString();
    return t.replace(/\s+/g, " ").trim().slice(0, 40);
  }
  function selector(el) {
    if (!el || el.nodeType !== 1) return "";
    if (el.id) return "#" + (window.CSS && CSS.escape ? CSS.escape(el.id) : el.id);
    var parts = [];
    for (var e = el; e && e.nodeType === 1 && e !== document.documentElement && parts.length < 5; e = e.parentElement) {
      if (e.id) { parts.unshift("#" + (window.CSS && CSS.escape ? CSS.escape(e.id) : e.id)); break; }
      var s = e.tagName.toLowerCase();
      var cls = [].slice.call(e.classList || []).filter(function (c) { return c.indexOf("__wonba") !== 0; }).slice(0, 2);
      if (cls.length) s += "." + cls.map(function (c) { return window.CSS && CSS.escape ? CSS.escape(c) : c; }).join(".");
      var p = e.parentElement;
      if (p) {
        var same = [].filter.call(p.children, function (x) { return x.tagName === e.tagName; });
        if (same.length > 1) s += ":nth-of-type(" + (same.indexOf(e) + 1) + ")";
      }
      parts.unshift(s);
      if (e === document.body) break;
    }
    return parts.join(" > ");
  }
  function wide() {
    var out = [], w = document.documentElement.clientWidth;
    var all = document.body ? document.body.getElementsByTagName("*") : [];
    for (var i = 0; i < all.length && out.length < 4; i++) {
      var r = all[i].getBoundingClientRect();
      if (r.width > 0 && (r.right > w + 4 || r.left < -4) && getComputedStyle(all[i]).position !== "fixed") {
        var parentWide = out.some(function (o) { return o.el.contains(all[i]); });
        if (!parentWide) out.push({ el: all[i], sel: selector(all[i]), w: Math.round(r.width) });
      }
    }
    return out.map(function (o) { return o.sel + " (" + o.w + "px)"; });
  }
  function visible(el) {
    var r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden";
  }
  /* a form is sent the way a visitor would send it: its empty fields get plausible values first, so the page's own
     submit handler runs (sign-in, a new item, an order) and its errors show up */
  function today(days) { var d = new Date(Date.now() + (days || 0) * 864e5); return d.toISOString().slice(0, 10); }
  function fillForm(f) {
    [].forEach.call(f.elements || [], function (el) {
      try {
        if (el.disabled || el.readOnly || !visible(el)) return;
        var t = String(el.type || "").toLowerCase(), v = null;
        if (el.tagName === "SELECT") {
          if (el.value) return;
          var o = [].filter.call(el.options, function (x) { return x.value && !x.disabled; })[0];
          if (o) { el.value = o.value; v = o.value; }
        } else if (t === "checkbox") { if (el.required && !el.checked) { el.checked = true; v = true; } }
        else if (t === "radio") { if (el.required && !f.querySelector('input[type=radio][name="' + el.name + '"]:checked')) { el.checked = true; v = true; } }
        else if (/^(submit|button|reset|hidden|file|image|range|color)$/.test(t) || el.value) return;
        else if (t === "email") v = "check@example.com";
        else if (t === "password") v = "Check-pass-123";
        else if (t === "number") {               // 1, or the nearest value the field allows
          var lo = el.min !== "" ? +el.min : NaN, hi = el.max !== "" ? +el.max : NaN, n1 = isNaN(lo) ? 1 : Math.max(lo, 1);
          v = String(!isNaN(hi) && n1 > hi ? (isNaN(lo) ? hi : Math.max(lo, hi)) : n1);
        }
        else if (t === "tel") v = "0500000000";
        else if (t === "url") v = "https://example.com";
        else if (t === "date") v = el.min || today(1);
        else if (t === "time") v = el.min || "10:00";
        else if (t === "datetime-local") v = (el.min || today(1) + "T10:00").slice(0, 16);
        else if (t === "month") v = today(0).slice(0, 7);
        else v = el.minLength > 6 ? "تجربة من فحص الاستوديو" : "تجربة";
        if (v !== null && el.tagName !== "SELECT" && t !== "checkbox" && t !== "radio") el.value = v;
        if (v !== null) { el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true })); }
      } catch (e) { /* a field the page guards */ }
    });
  }
  function pressButtons(done) {
    var list = [].slice.call(document.querySelectorAll("button, [role=button], input[type=button], input[type=submit], [onclick]"))
      .filter(visible).slice(0, 14), i = 0, n = 0;
    (function next() {
      if (i >= list.length) { current = ""; done(n); return; }
      var b = list[i++];
      current = label(b);
      try {
        var f = b.form, t = String(b.getAttribute("type") || (b.tagName === "BUTTON" ? "submit" : "")).toLowerCase();
        if (f && t === "submit") fillForm(f);
        b.click(); n++;
      } catch (e) { report(e.message, "click"); }
      setTimeout(next, 120);
    })();
  }
  function ready(clicked) {
    var d = document.documentElement, b = document.body;
    post({ t: "ready", sw: d.scrollWidth, iw: d.clientWidth || window.innerWidth, wide: d.scrollWidth > (d.clientWidth || window.innerWidth) + 4 ? wide() : [],
      text: b ? (b.innerText || "").trim().length : 0, media: document.querySelectorAll("canvas,svg,img,video,iframe").length,
      title: document.title, nodes: document.getElementsByTagName("*").length, clicked: clicked || 0 });
  }
  window.addEventListener("load", function () {
    setTimeout(function () {
      if (cfg.test && cfg.clicks) pressButtons(function (n) { setTimeout(function () { ready(n); }, 400); });
      else ready(0);
    }, cfg.wait || 700);
  });

  /* choosing an element: the user points at a part of the page and asks for a change to it */
  var picking = false, box = null, over = null;
  function frame() {
    if (box) return box;
    box = document.createElement("div");
    box.className = "__wonba_pick";
    box.style.cssText = "position:fixed;pointer-events:none;z-index:2147483647;border:2px solid #e2a856;background:rgba(226,168,86,.14);border-radius:4px;transition:all .06s;display:none";
    document.documentElement.appendChild(box);
    return box;
  }
  function move(e) {
    if (!picking) return;
    var el = e.target;
    if (!el || el === box) return;
    over = el;
    var r = el.getBoundingClientRect(), f = frame();
    f.style.display = "block";
    f.style.left = r.left + "px"; f.style.top = r.top + "px"; f.style.width = r.width + "px"; f.style.height = r.height + "px";
  }
  function pick(e) {
    if (!picking) return;
    e.preventDefault(); e.stopPropagation();
    var el = over || e.target;
    var html = (el.outerHTML || "").replace(/\s+/g, " ").slice(0, 1200);
    post({ t: "picked", sel: selector(el), tag: el.tagName ? el.tagName.toLowerCase() : "", text: label(el), html: html });
    setPicking(false);
  }
  function setPicking(on) {
    picking = !!on;
    document.documentElement.style.cursor = on ? "crosshair" : "";
    if (!on && box) box.style.display = "none";
  }
  document.addEventListener("mousemove", move, true);
  document.addEventListener("click", pick, true);
  window.addEventListener("message", function (e) {
    var m = e.data || {};
    if (m.__wonba !== 1) return;
    if (m.t === "pick") setPicking(m.on);
  });
  window.addEventListener("keydown", function (e) { if (picking && e.key === "Escape") { setPicking(false); post({ t: "picked", cancel: true }); } }, true);
})();
