// A second address for the WONBA server (on pages.dev), for networks that cannot reach workers.dev:
// every request is passed on unchanged to the server and its answer comes back unchanged.
// Cloudflare shows the server one shared address for everything that comes through here, so the visitor's own
// address goes along in x-wonba-client-ip with the key both sides share (PROXY_KEY); the server believes it only
// with that key, and a visitor cannot set either header (they are replaced here).
const SERVER = "https://wonba-api.s11901963.workers.dev";
export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const target = SERVER + url.pathname + url.search;
    const headers = new Headers(req.headers); headers.set("x-wonba-front", url.origin);   // so page links use this address
    headers.delete("x-wonba-proxy"); headers.delete("x-wonba-client-ip");
    const key = (env && env.PROXY_KEY) || "";
    const ip = req.headers.get("cf-connecting-ip") || "";
    if (key && ip) { headers.set("x-wonba-proxy", key); headers.set("x-wonba-client-ip", ip); }
    const init = { method: req.method, headers, redirect: "manual" };
    if (req.method !== "GET" && req.method !== "HEAD") init.body = await req.arrayBuffer();
    return fetch(target, init);
  },
};
