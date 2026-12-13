# Full-stack app

Build a real app with pages, its own API, accounts and a SQLite database. Use it when the request needs sign-in or
accounts, data kept on a server and shared between users or seen by the owner (orders, bookings, posts, stock), an admin
dashboard or roles. For a site without any of these, use the website builder instead.

## Steps
1. tool_check node. The app needs Node.js 22.5 or newer (node:sqlite). If it is missing or older, tool_install node (approval).
2. project_create with template `wonba-fullstack`: it writes a working starter (accounts + notes) and the WONBA runtime
   (server.js, server/wonba-runtime.js, wonba-api.js). Keep those three runtime files as they are.
3. Replace the starter with the app that was asked for, with fs_write/fs_edit: the pages (index.html, more pages,
   style.css, app.js), server/schema.sql, server/seed.sql (optional sample rows, clearly samples) and server/api.js.
4. project_start, then project_test: pages over HTTP, a real browser, and the API end to end (health, a new account,
   signing in, every GET route) on a copy of the data. Fix every problem it reports and test again.
5. Finish only after a passing project_test: give the address, what works, and what needs a key (payments, email).

## server/api.js
- One call: `api({ "GET /api/products": async ({ db, query }) => ..., "POST /api/orders": { auth: true, handler }, "DELETE /api/admin/products/:id": { role: "admin", handler } })`.
- A handler gets `{ db, user, body, query, params, validate, error, reply, log }` and returns any JSON value; `reply(201, value)` for another status; `throw error(404, "Not found")` for an error the user should see.
- Database: `await db.all(sql, [values])` rows, `db.get(sql, [values])` one row or null, `db.run(sql, [values])` gives `{ changes, lastId }`, `db.tx(async (db) => ...)` for writes that belong together. Always `?` placeholders.
- `validate(body, { name: "string|required|max:80", price: "number|required|min:0", qty: "int|min:1", email: "email|required", items: "array|max:50", status: "string|in:pending,paid,shipped" })` returns clean values or answers 400 by itself.
- No require, no import, no npm packages: the runtime gives everything, the same in the studio and on Node.

## Accounts (built in)
- Never create a users table, sessions or password code. `users(id, email, name, role, created_at)` exists; reference `users(id)`.
- `POST /api/auth/register {email, password (8+), name}`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`.
- The first account is the admin; later ones are customers. Passwords are PBKDF2 hashes; sessions are bearer tokens.

## Pages
- `<script src="/wonba-api.js"></script>` before the page's own script; call only `api.get/post/put/patch/del("/api/...")` and `auth.register/login/logout/me()`; show the error message a failed call throws.
- Everything works end to end through the API and the database; nothing is faked in the page. Totals and prices are computed on the server.
- Payments: never fake a successful payment. Without a provider and its key, orders are saved as "pending payment" and the page says so.
- A later change to an existing table: server/migrations/NNN_name.sql with ALTER TABLE.

## Running it elsewhere
`node server.js` (PORT, HOST, WONBA_DATA); the data is in data/app.db. README.md in the project says the same.
