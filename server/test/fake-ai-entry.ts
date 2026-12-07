// Local test only (not deployed): the real server with a stand-in for Workers AI, to exercise the last-resort path.
import worker, { Store } from "../src/index";

const calls: string[] = [];
const fakeAI = {
  async run(model: string, input: Record<string, unknown>): Promise<unknown> {
    calls.push(model);
    const msgs = input["messages"] as Array<{ role: string; content: string }>;
    if (model.includes("gemma")) throw new Error("simulated: model temporarily unavailable");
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
