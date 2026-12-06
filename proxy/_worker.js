// A second address for the WONBA server (on pages.dev), for networks that cannot reach workers.dev:
// every request is passed on unchanged to the server and its answer comes back unchanged.
const SERVER = "https://wonba-api.s11901963.workers.dev";
export default {
  async fetch(req) {
    const url = new URL(req.url);
    const target = SERVER + url.pathname + url.search;
    const init = { method: req.method, headers: req.headers, redirect: "manual" };
    if (req.method !== "GET" && req.method !== "HEAD") init.body = await req.arrayBuffer();
    return fetch(target, init);
  },
};
