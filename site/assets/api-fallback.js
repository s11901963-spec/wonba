// Some networks cannot reach the server's workers.dev address. Every call to it that fails to connect is sent
// again to its second address on pages.dev (which passes it on to the same server), and this browser then uses
// the second address directly.
(function () {
  const main = (window.WONBA_API || "").replace(/\/+$/, ""), backup = "https://wonba-ai.pages.dev";
  if (!main || !/workers\.dev$/.test(main)) return;
  const KEY = "wonba.apiBackup", real = window.fetch.bind(window);
  let useBackup = false; try { useBackup = localStorage.getItem(KEY) === "1"; } catch { /* storage off */ }
  const swap = (input) => typeof input === "string" ? input.replace(main, backup) : new Request(input.url.replace(main, backup), input);
  window.fetch = async function (input, init) {
    const url = typeof input === "string" ? input : (input && input.url) || "";
    if (!url.startsWith(main)) return real(input, init);
    if (useBackup) return real(swap(input), init);
    try { return await real(input, init); }
    catch (e) {
      if (e && e.name === "AbortError") throw e;
      const r = await real(swap(input), init);
      useBackup = true; try { localStorage.setItem(KEY, "1"); } catch { /* storage off */ }
      return r;
    }
  };
})();
