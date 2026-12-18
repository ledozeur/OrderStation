import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { useAuth } from "../auth";
import type { Customer } from "../types";

const EMPTY = { name: "", contact_person: "", phone: "", email: "", notes: "" };

export function CustomersPage() {
  const { user } = useAuth();
  const manager = user?.role === "manager";
  const [rows, setRows] = useState<Customer[]>([]);
  const [query, setQuery] = useState("");
  const [form, setForm] = useState(EMPTY);
  const [editing, setEditing] = useState<string | null>(null);
  const [error, setError] = useState("");

  async function load(q = query) {
    const params = new URLSearchParams({ limit: "100", sort: "name" });
    if (q.trim()) params.set("q", q.trim());
    setRows(await api<Customer[]>(`/customers?${params}`));
  }

  useEffect(() => {
    void load("").catch((reason: unknown) => setError(reason instanceof ApiError ? reason.message : "Не загрузилось"));
  }, []);

  async function run(action: () => Promise<void>) {
    setError("");
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Не получилось");
    }
  }

  function edit(customer: Customer) {
    setEditing(customer.id);
    setForm({
      name: customer.name,
      contact_person: customer.contact_person || "",
      phone: customer.phone || "",
      email: customer.email || "",
      notes: customer.notes || "",
    });
  }

  const body = {
    name: form.name,
    contact_person: form.contact_person || null,
    phone: form.phone || null,
    email: form.email || null,
    notes: form.notes || null,
  };

  return (
    <div>
      <header className="page-head"><h1>Заказчики</h1></header>
      <div className="toolbar">
        <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Поиск по названию" />
        <button className="secondary" onClick={() => void run(() => load())}>Найти</button>
      </div>
      {error ? <p className="error">{error}</p> : null}
      <div className="split">
        <table>
          <tbody>
            {rows.map((customer) => (
              <tr key={customer.id}>
                <td>
                  <b>{customer.name}</b>
                  <div className="muted">{customer.contact_person} {customer.email}</div>
                </td>
                <td>
                  <button className="secondary" onClick={() => void run(async () => edit(await api<Customer>(`/customers/${customer.id}`)))}>Открыть</button>
                  {manager ? <button className="danger" onClick={() => void run(async () => { await api(`/customers/${customer.id}`, { method: "DELETE" }); if (editing === customer.id) { setEditing(null); setForm(EMPTY); } await load(); })}>Удалить</button> : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {manager ? (
          <form className="card" onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              if (editing) await api(`/customers/${editing}`, { method: "PATCH", body: JSON.stringify(body) });
              else await api("/customers", { method: "POST", body: JSON.stringify(body) });
              setEditing(null);
              setForm(EMPTY);
              await load();
            });
          }}>
            <h2>{editing ? "Правка" : "Новый заказчик"}</h2>
            <input required value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} placeholder="Название" />
            <input value={form.contact_person} onChange={(event) => setForm({ ...form, contact_person: event.target.value })} placeholder="Контакт" />
            <input value={form.phone} onChange={(event) => setForm({ ...form, phone: event.target.value })} placeholder="Телефон" />
            <input value={form.email} onChange={(event) => setForm({ ...form, email: event.target.value })} placeholder="Email" />
            <textarea value={form.notes} onChange={(event) => setForm({ ...form, notes: event.target.value })} placeholder="Заметки" />
            <button type="submit">Сохранить</button>
          </form>
        ) : <p className="muted">Создаёт и правит менеджер.</p>}
      </div>
    </div>
  );
}
