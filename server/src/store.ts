// The server's database: SQLite inside one Durable Object. It needs only the "Workers Scripts" permission
// (no separate D1 database), and the same SQL as before runs on it. Db/Stmt mirror the small part of D1's
// API the server uses (prepare/bind/first/all/run, batch); the migration files are applied in order once.
import { DurableObject } from "cloudflare:workers";
import m1 from "../migrations/0001_init.sql";
import m2 from "../migrations/0002_levels.sql";
import m3 from "../migrations/0003_google_backups.sql";
import m4 from "../migrations/0004_free_flash_backup.sql";
import m5 from "../migrations/0005_flash_lite_free.sql";
import m6 from "../migrations/0006_pages.sql";
import m7 from "../migrations/0007_presence.sql";
import m8 from "../migrations/0008_ai_usage.sql";
import m9 from "../migrations/0009_model_health.sql";
import m10 from "../migrations/0010_openrouter_free.sql";
import m11 from "../migrations/0011_openrouter_fast_free.sql";
import m12 from "../migrations/0012_openrouter_kimi.sql";
import m13 from "../migrations/0013_backup_providers.sql";
import m14 from "../migrations/0014_more_providers.sql";
import m15 from "../migrations/0015_groq_models.sql";
import m16 from "../migrations/0016_groq_real_models.sql";
import m17 from "../migrations/0017_nvidia_real_models.sql";
import m18 from "../migrations/0018_nvidia_priority.sql";
import m19 from "../migrations/0019_max_speed_first.sql";
import m20 from "../migrations/0020_page_files.sql";
import m21 from "../migrations/0021_guard.sql";
import mConversations from "../migrations/0022_conversations.sql";
import mCustomAgents from "../migrations/0023_custom_agents.sql";
import mAgentRuns from "../migrations/0024_agent_runs.sql";
import mNotifications from "../migrations/0025_notifications.sql";

export type Param = string | number | null;
type Mode = "first" | "all" | "run";
interface Item { readonly text: string; readonly params: ReadonlyArray<Param> }

const MIGRATIONS: ReadonlyArray<readonly [string, string]> = [
  ["0001_init", m1], ["0002_levels", m2], ["0003_google_backups", m3], ["0004_free_flash_backup", m4], ["0005_flash_lite_free", m5], ["0006_pages", m6], ["0007_presence", m7], ["0008_ai_usage", m8], ["0009_model_health", m9], ["0010_openrouter_free", m10], ["0011_openrouter_fast_free", m11], ["0012_openrouter_kimi", m12], ["0013_backup_providers", m13], ["0014_more_providers", m14],  ["0015_groq_models", m15],  ["0016_groq_real_models", m16],  ["0017_nvidia_real_models", m17],  ["0018_nvidia_priority", m18],  ["0019_max_speed_first", m19],  ["0020_page_files", m20],  ["0021_guard", m21],
  ["0022_conversations", mConversations],
  ["0023_custom_agents", mCustomAgents],
  ["0024_agent_runs", mAgentRuns],
  ["0025_notifications", mNotifications],
];

export function statements(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.replace(/--.*$/u, ""))
    .join("\n")
    .split(/;\s*(?:\n|$)/u)
    .map((s) => s.trim())
    .filter((s) => s.length > 0);
}

export class Store extends DurableObject<Record<string, never>> {
  constructor(ctx: DurableObjectState, env: Record<string, never>) {
    super(ctx, env);
    void ctx.blockConcurrencyWhile(async () => {
      this.migrate();
    });
  }

  private migrate(): void {
    const sql = this.ctx.storage.sql;
    sql.exec("CREATE TABLE IF NOT EXISTS app_migrations (name TEXT PRIMARY KEY)");
    const done = new Set(sql.exec<{ name: string }>("SELECT name FROM app_migrations").toArray().map((r) => r.name));
    for (const [name, text] of MIGRATIONS) {
      if (done.has(name)) continue;
      this.ctx.storage.transactionSync(() => {
        for (const stmt of statements(text)) sql.exec(stmt);
        sql.exec("INSERT INTO app_migrations (name) VALUES (?)", name);
      });
    }
  }

  query(text: string, params: ReadonlyArray<Param>, mode: Mode): unknown {
    const rows = this.ctx.storage.sql.exec(text, ...params).toArray();
    if (mode === "run") return null;
    return mode === "first" ? (rows[0] ?? null) : rows;
  }

  batch(items: ReadonlyArray<Item>): void {
    this.ctx.storage.transactionSync(() => {
      for (const i of items) this.ctx.storage.sql.exec(i.text, ...i.params).toArray();
    });
  }
}

export class Db {
  constructor(private readonly ns: DurableObjectNamespace<Store>) {}
  private stub(): DurableObjectStub<Store> {
    return this.ns.get(this.ns.idFromName("wonba"));
  }
  prepare(text: string): Stmt {
    return new Stmt(this, text, []);
  }
  async batch(stmts: ReadonlyArray<Stmt>): Promise<void> {
    await this.stub().batch(stmts.map((s) => ({ text: s.text, params: s.params })));
  }
  async call(text: string, params: ReadonlyArray<Param>, mode: Mode): Promise<unknown> {
    return this.stub().query(text, params, mode);
  }
}

export class Stmt {
  constructor(private readonly db: Db, readonly text: string, readonly params: ReadonlyArray<Param>) {}
  bind(...params: Param[]): Stmt {
    return new Stmt(this.db, this.text, params);
  }
  async first<T>(): Promise<T | null> {
    return (await this.db.call(this.text, this.params, "first")) as T | null;
  }
  async all<T>(): Promise<{ results: T[] }> {
    return { results: (await this.db.call(this.text, this.params, "all")) as T[] };
  }
  async run(): Promise<void> {
    await this.db.call(this.text, this.params, "run");
  }
}
