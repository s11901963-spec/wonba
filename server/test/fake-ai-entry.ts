// Local test only (not deployed): the real server with a stand-in for Workers AI, to exercise the last-resort path.
import worker, { Store } from "../src/index";

const calls: string[] = [];
const fakeAI = {
  async run(model: string, input: Record<string, unknown>): Promise<unknown> {
    calls.push(model);
    const msgs = input["messages"] as Array<{ role: string; content: string }>;
    if (model.includes("gemma")) throw new Error("simulated: model temporarily unavailable");
    // a search question marked SEARCHTEST: first ask for a search with broken arguments and a page that is not an
    // address (neither needs the network), then answer once the results came back
    const seen = JSON.stringify(msgs);
    if (JSON.stringify(input["tools"] ?? []).includes("web_search") && seen.includes("SEARCHTEST")) {
      if (!seen.includes("bad arguments")) {
        return { response: "", tool_calls: [{ name: "web_search", arguments: "{broken" }, { name: "read_page", arguments: { url: "not-a-web-address" } }] };
      }
      return { response: "searched: " + (seen.includes("invalid address") ? "the page was not an address" : "?"), usage: { prompt_tokens: 10, completion_tokens: 5 } };
    }
    return { response: `backup(${model}) got ${msgs.length} messages; max_tokens=${String(input["max_tokens"])}`,
      usage: { prompt_tokens: 1500, completion_tokens: 400 } };
  },
};

export { Store };
export default {
  async fetch(req: Request, env: Record<string, unknown>, ctx: ExecutionContext): Promise<Response> {
    if (new URL(req.url).pathname === "/__fake_ai_calls") return new Response(JSON.stringify(calls));
    return (worker as { fetch: (r: Request, e: unknown, c: ExecutionContext) => Promise<Response> }).fetch(req, { ...env, AI: fakeAI }, ctx);
  },
};
