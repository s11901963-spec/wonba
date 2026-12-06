// A second address for the WONBA server (on pages.dev), for networks that cannot reach workers.dev:
// every request is passed on unchanged to the server and its answer comes back unchanged.
const SERVER = "https://wonba-api.s11901963.workers.dev";
export default {
  async fetch(req) {
    const url = new URL(req.url);
    const target = SERVER + url.pathname + url.search;
    const headers = new Headers(req.headers); headers.set("x-wonba-front", url.origin);   // so page links use this address
    const init = { method: req.method, headers, redirect: "manual" };
    if (req.method !== "GET" && req.method !== "HEAD") init.body = await req.arrayBuffer();
    return fetch(target, init);
  },
};
