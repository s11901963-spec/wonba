const $ = (s) => document.querySelector(s);
const say = (t) => { $("#msg").textContent = t; };
async function load() {
  try {
    const items = await api.get("/api/products");
    $("#list").innerHTML = items.length ? items.map((p) => `<li data-id="${p.id}">${p.name} · ${p.price} ر.س · متوفر ${p.stock}</li>`).join("") : "<li>لا توجد منتجات</li>";
  } catch (e) { $("#list").innerHTML = `<li>تعذّر التحميل: ${e.message}</li>`; }
  const u = await auth.me();
  $("#who").textContent = u ? u.email + (u.role === "admin" ? " (مدير)" : "") : "زائر";
  if (u) { const os = await api.get("/api/orders"); $("#orders").innerHTML = os.map((o) => `<li>طلب ${o.id}: ${o.total} ر.س (${o.status})</li>`).join(""); }
}
$("#reg").onclick = async () => { try { await auth.register({ email: $("#email").value, password: $("#pass").value }); say("تم إنشاء الحساب"); load(); } catch (e) { say(e.message); } };
$("#login").onclick = async () => { try { await auth.login({ email: $("#email").value, password: $("#pass").value }); say("تم الدخول"); load(); } catch (e) { say(e.message); } };
$("#buy").onclick = async () => {
  const first = document.querySelector("#list li[data-id]");
  if (!first) return say("لا توجد منتجات");
  try { const o = await api.post("/api/orders", { items: [{ product_id: Number(first.dataset.id), qty: 1 }] }); say("تم الطلب رقم " + o.id); load(); }
  catch (e) { say(e.status === 401 ? "سجّل الدخول أولاً" : e.message); }
};
load();
