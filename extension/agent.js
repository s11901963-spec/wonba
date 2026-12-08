// The assistant loop of the side panel: model -> tool calls on the open page -> model ... (no keys here: the WONBA server answers).
const WONBA_TOOLS = [
  ["page_read", "Read the open page again: its text and numbered elements (links, buttons, fields).", {}],
  ["page_click", "Click a numbered element. Anything that sends, pays, deletes or confirms asks the user first.", { ref: { type: "integer" } }, ["ref"]],
  ["page_type", "Type into a numbered field (never a password). submit=true presses Enter (asks the user first).", { ref: { type: "integer" }, text: { type: "string" }, submit: { type: "boolean" } }, ["ref", "text"]],
  ["page_scroll", "Scroll the page down or up.", { dir: { type: "string", enum: ["down", "up"] } }],
  ["page_open", "Open an address (http/https) in the current tab and read it.", { url: { type: "string" } }, ["url"]],
].map(([name, description, properties, required]) => ({ type: "function", function: { name, description, parameters: { type: "object", properties, required: required || [] } } }));

const WONBA_SYSTEM = "You are WONBA in the browser's side panel, working like a person at the user's keyboard. The user gives you a goal in plain words (for example: go to a site, find something, fill a form). " +
  "You see the page only through page_read (its text and numbered elements) and act with page_click, page_type, page_scroll and page_open (a new address in the same tab). " +
  "Work on your own until the goal is done: if the address is unknown, open a search page and look; after every click or open, read the result and decide the next step; if something fails, try another way before giving up. " +
  "Say one short line of your plan first, then act. Never invent what is on the page. Never type passwords, card numbers or codes. Send, pay, delete and confirm steps ask the user first, and you wait for the answer. " +
  "Finish with a short report in the user's language (Arabic by default): what you did and what you found.";

const RISKY = /(send|submit|pay|buy|purchase|order|delete|remove|confirm|checkout|transfer|sign\s?out|log\s?out|post|publish|إرسال|ارسال|أرسل|ارسل|دفع|ادفع|شراء|اشتر|حذف|احذف|إزالة|تأكيد|أكد|تحويل|حوّل|اطلب|طلب|نشر|انشر|خروج)/i;

function wonbaRisk(name, args, info) {
  if (name === "page_type" && args.submit) return "كتابة ثم إرسال (Enter)";
  if (name === "page_click" && info && (RISKY.test(info.text || "") || (info.type === "submit"))) return `ضغط على «${info.text || info.type}»`;
  if (name === "page_open" && !/^https?:\/\//i.test(args.url || "")) return "";
  return "";
}

// deps: { callModel(messages, tools) -> assistant message, run(name, args) -> result, ask(text) -> Promise<bool>, say(kind, text), stopped() -> bool }
async function wonbaAgent(history, deps, maxSteps = 30) {
  const messages = [{ role: "system", content: WONBA_SYSTEM }, ...history];
  for (let step = 0; step < maxSteps; step++) {
    if (deps.stopped()) return "أوقفتَ المهمة.";
    const msg = await deps.callModel(messages, WONBA_TOOLS);
    messages.push(msg);
    const calls = msg.tool_calls || [];
    if (!calls.length) { history.push({ role: "assistant", content: msg.content || "" }); return msg.content || ""; }
    for (const c of calls) {
      let args = {}; try { args = JSON.parse(c.function.arguments || "{}"); } catch { /* the model sent broken JSON */ }
      const name = c.function.name; let result;
      try {
        const why = await deps.risk(name, args);
        if (why && !(await deps.ask(why))) result = { ok: false, error: "المستخدم رفض هذه الخطوة" };
        else { deps.say("tool", `${name} ${JSON.stringify(args)}`); result = await deps.run(name, args); }
      } catch (e) { result = { ok: false, error: String(e && e.message || e) }; }
      messages.push({ role: "tool", tool_call_id: c.id, content: JSON.stringify(result).slice(0, 12000) });
    }
  }
  return "وصلت للحد الأقصى من الخطوات؛ اطلب مني أكمل.";
}
if (typeof module !== "undefined") module.exports = { wonbaAgent, wonbaRisk, WONBA_TOOLS };
