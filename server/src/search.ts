// Web search for the WONBA server without a paid key: the model calls web_search / read_page, the Worker fetches
// DuckDuckGo's HTML results (Wikipedia when that is unavailable) and the pages themselves, and the answer cites them.
const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36";

export interface Hit { readonly title: string; readonly url: string; readonly snippet: string }

export const SEARCH_TOOLS = [
  { type: "function", function: { name: "web_search", description: "Search the web. Returns up to 8 results: title, url, snippet. Use short, specific queries; search again with other words if needed.",
    parameters: { type: "object", properties: { query: { type: "string" } }, required: ["query"] } } },
  { type: "function", function: { name: "read_page", description: "Read the text of a web page (the first part) to find exact facts such as contact details.",
    parameters: { type: "object", properties: { url: { type: "string" } }, required: ["url"] } } },
];

export const SEARCH_SYSTEM = [
  "You can search the web with web_search and read pages with read_page. For anything current or specific (companies,",
  "investment funds and their public contact details, prices, news, laws), search, open the most relevant pages, and",
  "answer only from what you found. Keep searching with other words until you find it or are sure it is not public.",
  "Never invent a phone number, e-mail or fact: if it is not on a page you read, say so. Give only public business",
  "contact details, not private people's personal data. Answer in the user's language and list the page links you used.",
  "When the user asks for a link, give the exact working address in full (https://...), the official one first, taken",
  "from a search result or a page you read; never build or guess an address you did not see.",
].join(" ");

function clean(s: string): string {
  return s.replace(/<[^>]+>/gu, " ").replace(/&amp;/gu, "&").replace(/&quot;/gu, '"').replace(/&#x27;|&#39;/gu, "'")
    .replace(/&lt;/gu, "<").replace(/&gt;/gu, ">").replace(/&nbsp;/gu, " ").replace(/\s+/gu, " ").trim();
}

async function get(url: string, ms = 8_000): Promise<Response> {     // a slow engine or page is skipped, not waited for
  return fetch(url, { headers: { "User-Agent": UA, "Accept-Language": "ar,en;q=0.8" }, signal: AbortSignal.timeout(ms), redirect: "follow" });
}

// Bing links its results through its own redirect (bing.com/ck/a?...&u=a1<base64 of the address>): the real address,
// so a page can be read and the person sees where it really goes.
export function bingTarget(href: string): string {
  const url = href.replace(/&amp;/gu, "&");
  const u = /^https:\/\/www\.bing\.com\/ck\/a\?.*?[?&]u=a1([A-Za-z0-9_-]+)/u.exec(url)?.[1];
  if (u === undefined) return url;
  try {
    const b = u.replace(/-/gu, "+").replace(/_/gu, "/");
    const real = atob(b + "=".repeat((4 - (b.length % 4)) % 4));
    return /^https?:\/\/\S+$/u.test(real) ? real : url;
  } catch {
    return url;
  }
}

function ddgHits(html: string, rx: RegExp): Hit[] {
  const hits: Hit[] = [];
  for (const m of html.matchAll(rx)) {
    let url = m[1] ?? "";
    const uddg = /[?&]uddg=([^&]+)/u.exec(url);
    if (uddg?.[1] !== undefined) url = decodeURIComponent(uddg[1]);
    if (url.startsWith("//")) url = "https:" + url;
    if (!/^https?:\/\//u.test(url) || url.includes("duckduckgo.com/y.js")) continue;
    hits.push({ title: clean(m[2] ?? "").slice(0, 160), url, snippet: clean(m[3] ?? "").slice(0, 300) });
    if (hits.length >= 8) break;
  }
  return hits;
}

// DuckDuckGo first (when it answers it answers within 2 s; when it limits this server it hangs, so it gets 5 s), then
// Bing, then DuckDuckGo's lite page, then Wikipedia. Measured live: with 8-12 s for each, one search took 16 s.
export async function webSearch(query: string): Promise<{ engine: string; results: Hit[] }> {
  const q = query.slice(0, 200);
  try {
    const html = await (await get(`https://html.duckduckgo.com/html/?q=${encodeURIComponent(q)}`, 5_000)).text();
    const hits = ddgHits(html, /<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>([\s\S]*?)<\/a>[\s\S]*?(?:class="result__snippet"[^>]*>([\s\S]*?)<\/a>)?/gu);
    if (hits.length > 0) return { engine: "duckduckgo", results: hits };
  } catch {
    // next engine
  }
  try {
    const html = await (await get(`https://www.bing.com/search?q=${encodeURIComponent(q)}&setlang=ar&count=10`)).text();
    const hits: Hit[] = [];
    for (const block of html.split('<li class="b_algo"').slice(1)) {
      const a = /<h2[^>]*>\s*<a[^>]+href="(https?:\/\/[^"]+)"[^>]*>([\s\S]*?)<\/a>/u.exec(block);
      if (a === null) continue;
      const sn = /<p[^>]*>([\s\S]*?)<\/p>/u.exec(block);
      hits.push({ title: clean(a[2] ?? "").slice(0, 160), url: bingTarget(a[1] ?? ""), snippet: clean(sn?.[1] ?? "").slice(0, 300) });
      if (hits.length >= 8) break;
    }
    if (hits.length > 0) return { engine: "bing", results: hits };
  } catch {
    // next engine
  }
  try {
    const html = await (await get(`https://lite.duckduckgo.com/lite/?q=${encodeURIComponent(q)}`, 5_000)).text();
    const hits = ddgHits(html, /<a[^>]+href="([^"]+)"[^>]*class=['"]result-link['"][^>]*>([\s\S]*?)<\/a>[\s\S]*?class=['"]result-snippet['"][^>]*>([\s\S]*?)<\/td>/gu);
    if (hits.length > 0) return { engine: "duckduckgo-lite", results: hits };
  } catch {
    // fall through to Wikipedia
  }
  const out: Hit[] = [];
  for (const lang of ["ar", "en"]) {
    try {
      const r = await get(`https://${lang}.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=4&srsearch=${encodeURIComponent(q)}`, 5_000);
      const j: unknown = await r.json();
      const list = (j as { query?: { search?: Array<{ title: string; snippet: string }> } }).query?.search ?? [];
      for (const s of list) out.push({ title: s.title, url: `https://${lang}.wikipedia.org/wiki/${encodeURIComponent(s.title.replace(/ /gu, "_"))}`, snippet: clean(s.snippet) });
    } catch {
      // nothing from this one
    }
  }
  return { engine: "wikipedia", results: out };
}

export async function readPage(url: string): Promise<string> {
  if (!/^https?:\/\/[^\s/]+\.[^\s/]+/u.test(url)) return "invalid address";
  try {
    const r = await get(url, 9_000);
    const type = r.headers.get("content-type") ?? "";
    if (!type.includes("html") && !type.includes("text")) return `not a text page (${type})`;
    const html = (await r.text()).slice(0, 600_000);
    const text = clean(html.replace(/<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>|<noscript[\s\S]*?<\/noscript>/giu, " "));
    return text.slice(0, 7000) || "(empty page)";
  } catch (e) {
    return `could not read the page: ${e instanceof Error ? e.message : "error"}`;
  }
}
