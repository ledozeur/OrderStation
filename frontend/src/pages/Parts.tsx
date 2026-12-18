import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { useAuth } from "../auth";
import type { Part, PartImportResult } from "../types";

const EMPTY = { sku: "", name: "", unit: "шт", category: "" };

export function PartsPage() {
  const { user } = useAuth();
  const manager = user?.role === "manager";
  const [rows, setRows] = useState<Part[]>([]);
  const [query, setQuery] = useState("");
  const [inactive, setInactive] = useState(false);
  const [form, setForm] = useState(EMPTY);
  const [editing, setEditing] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function load(q = query, withInactive = inactive) {
    const params = new URLSearchParams({ limit: "200" });
    if (q.trim()) params.set("q", q.trim());
    if (withInactive) params.set("include_inactive", "true");
    setRows(await api<Part[]>(`/parts?${params}`));
  }

  useEffect(() => {
    void load("", false).catch((reason: unknown) => setError(reason instanceof ApiError ? reason.message : "Не загрузилось"));
  }, []);

  async function run(action: () => Promise<void>) {
    setError("");
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Не получилось");
    }
  }

  return (
    <div>
      <header className="page-head"><h1>Запчасти</h1></header>
      <div className="toolbar">
        <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Артикул или название" />
        <label className="chk"><input type="checkbox" checked={inactive} onChange={(event) => setInactive(event.target.checked)} /> Архив</label>
        <button className="secondary" onClick={() => void run(() => load())}>Найти</button>
      </div>
      {error ? <p className="error">{error}</p> : null}
      {notice ? <p className="notice">{notice}</p> : null}
      <div className="split">
        <table>
          <tbody>
            {rows.map((part) => (
              <tr key={part.id}>
                <td>
                  <b>{part.sku}</b>
                  <div className="muted">{part.name} · {part.unit}{part.is_active ? "" : " · архив"}</div>
                </td>
                <td>
                  <button className="secondary" onClick={() => void run(async () => {
                    const full = await api<Part>(`/parts/${part.id}`);
                    setEditing(full.id);
                    setForm({ sku: full.sku, name: full.name, unit: full.unit, category: full.category || "" });
                  })}>Открыть</button>
                  {manager && part.is_active ? <button className="danger" onClick={() => void run(async () => { await api(`/parts/${part.id}`, { method: "DELETE" }); await load(); })}>В архив</button> : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {manager ? (
          <form className="card" onSubmit={(event) => {
            event.preventDefault();
            void run(async () => {
              const body = { sku: form.sku, name: form.name, unit: form.unit || "шт", category: form.category || null };
              if (editing) await api(`/parts/${editing}`, { method: "PATCH", body: JSON.stringify(body) });
              else await api("/parts", { method: "POST", body: JSON.stringify(body) });
              setEditing(null);
              setForm(EMPTY);
              await load();
            });
          }}>
            <h2>{editing ? "Правка" : "Новая запчасть"}</h2>
            <input required value={form.sku} onChange={(event) => setForm({ ...form, sku: event.target.value })} placeholder="Артикул" />
            <input required value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} placeholder="Название" />
            <input value={form.unit} onChange={(event) => setForm({ ...form, unit: event.target.value })} placeholder="Единица" />
            <input value={form.category} onChange={(event) => setForm({ ...form, category: event.target.value })} placeholder="Категория" />
            <button type="submit">Сохранить</button>
            <label className="file">
              CSV: sku,name,unit,category
              <input type="file" accept=".csv,text/csv" onChange={(event) => setFile(event.target.files?.[0] || null)} />
            </label>
            <button type="button" className="secondary" onClick={() => void run(async () => {
              if (!file) throw new ApiError("Выберите CSV");
              const body = new FormData();
              body.append("file", file);
              const result = await api<PartImportResult>("/parts/import", { method: "POST", body });
              setNotice(`Создано ${result.created}, пропущено ${result.skipped}${result.errors.length ? `, ошибок ${result.errors.length}` : ""}`);
              await load();
            })}>Импортировать</button>
          </form>
        ) : <p className="muted">Справочник ведёт менеджер. Закупка его только смотрит.</p>}
      </div>
    </div>
  );
}
