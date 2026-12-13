/* WONBA app client: the frontend of a full-stack app talks to its own server through these helpers.
     const products = await api.get("/api/products");
     await api.post("/api/orders", { items });
     await auth.register({ email, password, name }); await auth.login({ email, password }); await auth.me(); auth.logout();
   A failed request throws an Error with .status and the server's message, so pages can show it. */
(function () {
  "use strict";
  var KEY = "wonba_token";
  function token() { try { return localStorage.getItem(KEY) || ""; } catch (e) { return ""; } }
  function setToken(t) { try { if (t) localStorage.setItem(KEY, t); else localStorage.removeItem(KEY); } catch (e) { /* storage off */ } }
  function call(method, path, body) {
    var headers = { "Accept": "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    var t = token();
    if (t) headers["Authorization"] = "Bearer " + t;
    return fetch(path, { method: method, headers: headers, body: body === undefined ? undefined : JSON.stringify(body) }).then(function (r) {
      return r.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
        if (!r.ok) {
          if (r.status === 401) setToken("");
          var err = new Error((data && data.error) || ("Request failed (" + r.status + ")"));
          err.status = r.status; err.details = data && data.details;
          throw err;
        }
        return data;
      });
    });
  }
  var user = null;
  window.api = {
    get: function (p) { return call("GET", p); },
    post: function (p, b) { return call("POST", p, b === undefined ? {} : b); },
    put: function (p, b) { return call("PUT", p, b === undefined ? {} : b); },
    patch: function (p, b) { return call("PATCH", p, b === undefined ? {} : b); },
    del: function (p) { return call("DELETE", p); },
    token: token,
  };
  window.auth = {
    register: function (d) { return call("POST", "/api/auth/register", d).then(function (r) { setToken(r.token); user = r.user; return r.user; }); },
    login: function (d) { return call("POST", "/api/auth/login", d).then(function (r) { setToken(r.token); user = r.user; return r.user; }); },
    logout: function () { var p = token() ? call("POST", "/api/auth/logout", {}).catch(function () {}) : Promise.resolve(); setToken(""); user = null; return p; },
    me: function () {
      if (!token()) return Promise.resolve(null);
      return call("GET", "/api/auth/me").then(function (r) { user = r.user; return r.user; }, function () { user = null; return null; });
    },
    get user() { return user; },
    signedIn: function () { return !!token(); },
  };
})();
