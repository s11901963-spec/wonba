// Counts who is on the site now, for the owner's numbers: one random id per browser (no name, no IP kept),
// sent once a minute while a page is open and visible.
(function () {
  const api = (window.WONBA_API || "").replace(/\/+$/, "");
  if (!api) return;
  let v = "";
  try {
    v = localStorage.getItem("wonba.v") || "";
    if (!/^[A-Za-z0-9_-]{8,40}$/.test(v)) {
      v = Array.from(crypto.getRandomValues(new Uint8Array(14)), (b) => (b % 36).toString(36)).join("");
      localStorage.setItem("wonba.v", v);
    }
  } catch { v = "s" + Math.random().toString(36).slice(2, 14).padEnd(10, "0"); }
  const page = ((location.pathname.split("/").pop() || "index").replace(/\.html$/, "") || "index").slice(0, 40);
  const ping = () => {
    if (document.visibilityState !== "visible") return;
    fetch(api + "/api/ping", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ v, page }), keepalive: true }).catch(() => {});
  };
  ping();
  setInterval(ping, 60000);
  document.addEventListener("visibilitychange", ping);
})();
