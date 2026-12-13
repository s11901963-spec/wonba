api({
  "GET /api/products": async ({ db, query }) => {
    const q = `%${(query.q || "").trim()}%`;
    if (query.category) return db.all("SELECT * FROM products WHERE category = ? AND name LIKE ? ORDER BY id", [query.category, q]);
    return db.all("SELECT * FROM products WHERE name LIKE ? ORDER BY id", [q]);
  },
  "GET /api/products/:id": async ({ db, params, error }) => {
    const p = await db.get("SELECT * FROM products WHERE id = ?", [Number(params.id)]);
    if (!p) throw error(404, "Product not found");
    return p;
  },
  "POST /api/admin/products": { role: "admin", handler: async ({ db, body, validate, reply }) => {
    const v = validate(body, { name: "string|required|max:120", category: "string|max:60|default:عام", price: "number|required|min:0", stock: "int|min:0|default:0" });
    const r = await db.run("INSERT INTO products (name, category, price, stock) VALUES (?, ?, ?, ?)", [v.name, v.category, v.price, v.stock]);
    return reply(201, await db.get("SELECT * FROM products WHERE id = ?", [r.lastId]));
  } },
  "PATCH /api/admin/products/:id": { role: "admin", handler: async ({ db, params, body, validate, error }) => {
    const v = validate(body, { price: "number|min:0", stock: "int|min:0" });
    const p = await db.get("SELECT * FROM products WHERE id = ?", [Number(params.id)]);
    if (!p) throw error(404, "Product not found");
    await db.run("UPDATE products SET price = ?, stock = ? WHERE id = ?", [v.price ?? p.price, v.stock ?? p.stock, p.id]);
    return db.get("SELECT * FROM products WHERE id = ?", [p.id]);
  } },
  "POST /api/orders": { auth: true, handler: async ({ db, user, body, validate, error, reply }) => {
    const v = validate(body, { items: "array|required|max:50" });
    if (!v.items.length) throw error(400, "The cart is empty");
    return db.tx(async () => {
      let total = 0;
      const lines = [];
      for (const it of v.items) {
        const qty = Number(it.qty);
        if (!Number.isInteger(qty) || qty < 1) throw error(400, "Each item needs a whole quantity of at least 1");
        const p = await db.get("SELECT * FROM products WHERE id = ?", [Number(it.product_id)]);
        if (!p) throw error(404, `Product ${it.product_id} not found`);
        if (p.stock < qty) throw error(409, `Only ${p.stock} left of ${p.name}`);
        await db.run("UPDATE products SET stock = stock - ? WHERE id = ?", [qty, p.id]);
        total += p.price * qty;
        lines.push([p.id, qty, p.price]);
      }
      const o = await db.run("INSERT INTO orders (user_id, total) VALUES (?, ?)", [user.id, total]);
      for (const [pid, qty, price] of lines) await db.run("INSERT INTO order_items (order_id, product_id, qty, price) VALUES (?, ?, ?, ?)", [o.lastId, pid, qty, price]);
      return reply(201, await db.get("SELECT * FROM orders WHERE id = ?", [o.lastId]));
    });
  } },
  "GET /api/orders": { auth: true, handler: async ({ db, user }) => db.all("SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC", [user.id]) },
  "GET /api/admin/orders": { role: "admin", handler: async ({ db }) =>
    db.all("SELECT o.*, u.email FROM orders o JOIN users u ON u.id = o.user_id ORDER BY o.id DESC") },
  "GET /api/boom": async () => { throw new Error("a bug on purpose"); },
});
