import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import { useAuth } from "../auth";
import { qty } from "../labels";
import type { BomPreview, BomTemplate, Part } from "../types";

export function BomPage() {
  const { user } = useAuth();
  const manager = user?.role === "manager";
  const [templates, setTemplates] = useState<BomTemplate[]>([]);
  const [parts, setParts] = useState<Part[]>([]);
  const [currentId, setCurrentId] = useState("");
  const [inactive, setInactive] = useState(false);
  const [preview, setPreview] = useState<BomPreview[]>([]);
  const [kits, setKits] = useState("2");
  const [error, setError] = useState("");
  const [draft, setDraft] = useState({ code: "", name: "", product_line: "", version: "1.0" });
  const [partId, setPartId] = useState("");
  const [quantity, setQuantity] = useState("1");
  const [optional, setOptional] = useState(false);

  const current = templates.find((item) => item.id === currentId) || null;

  async function load(withInactive = inactive) {
    const [nextTemplates, nextParts] = await Promise.all([
      api<BomTemplate[]>(`/bom-templates${withInactive ? "?include_inactive=true" : ""}`),
      api<Part[]>("/parts?limit=200"),
    ]);
    setTemplates(nextTemplates);
    setParts(nextParts);
    setPartId((value) => value || nextParts[0]?.id || "");
    setCurrentId((value) => nextTemplates.some((item) => item.id === value) ? value : nextTemplates[0]?.id || "");
  }

  useEffect(() => {
    void load(false).catch((reason: unknown) => setError(reason instanceof ApiError ? reason.message : "Не загрузилось"));
  }, []);

  async function run(action: () => Promise<void>) {
    setError("");
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Не получилось");
    }
  }

  async function select(id: string) {
    setCurrentId(id);
    setPreview([]);
    const full = await api<BomTemplate>(`/bom-templates/${id}`);
    setTemplates((items) => items.map((item) => (item.id === id ? full : item)));
  }

  const partName = (id: string) => parts.find((item) => item.id === id)?.sku || id;

  return (
    <div>
      <header className="page-head"><h1>Шаблоны BOM</h1></header>
      {error ? <p className="error">{error}</p> : null}
      <div className="toolbar">
        <select value={currentId} onChange={(event) => void run(() => select(event.target.value))}>
          {templates.map((item) => <option key={item.id} value={item.id}>{item.name}{item.is_active ? "" : " (архив)"}</option>)}
        </select>
        <label className="chk"><input type="checkbox" checked={inactive} onChange={(event) => { setInactive(event.target.checked); void run(() => load(event.target.checked)); }} /> Архив</label>
      </div>
      {manager ? (
        <form className="toolbar" onSubmit={(event) => {
          event.preventDefault();
          void run(async () => {
            const created = await api<BomTemplate>("/bom-templates", {
              method: "POST",
              body: JSON.stringify({ ...draft, product_line: draft.product_line || null }),
            });
            setDraft({ code: "", name: "", product_line: "", version: "1.0" });
            await load();
            setCurrentId(created.id);
          });
        }}>
          <input required value={draft.code} onChange={(event) => setDraft({ ...draft, code: event.target.value })} placeholder="Код" />
          <input required value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })} placeholder="Название" />
          <input value={draft.product_line} onChange={(event) => setDraft({ ...draft, product_line: event.target.value })} placeholder="Линейка" />
          <input value={draft.version} onChange={(event) => setDraft({ ...draft, version: event.target.value })} placeholder="Версия" />
          <button type="submit">Новый шаблон</button>
        </form>
      ) : null}
      {current ? (
        <div className="card">
          <h2>{current.name}</h2>
          <p className="muted">{current.code} · версия {current.version}{current.product_line ? ` · ${current.product_line}` : ""}</p>
          {manager ? (
            <TemplateFields
              key={current.id}
              template={current}
              onSave={(body) => run(async () => {
                const saved = await api<BomTemplate>(`/bom-templates/${current.id}`, { method: "PATCH", body: JSON.stringify(body) });
                setTemplates((items) => items.map((item) => (item.id === saved.id ? { ...item, ...saved, items: item.items } : item)));
              })}
              onArchive={() => run(async () => { await api(`/bom-templates/${current.id}`, { method: "DELETE" }); await load(); })}
            />
          ) : null}
          <table>
            <thead><tr><th>Запчасть</th><th>Кол-во</th><th></th></tr></thead>
            <tbody>
              {current.items.map((item) => (
                <tr key={item.id}>
                  <td>{partName(item.part_id)}{item.is_optional ? " · необязательная" : ""}</td>
                  <td>{qty(item.quantity)}</td>
                  <td>
                    {manager ? (
                      <>
                        <button className="secondary" onClick={() => void run(async () => {
                          await api(`/bom-templates/${current.id}/items/${item.id}`, { method: "PATCH", body: JSON.stringify({ quantity: Number(item.quantity) + 1 }) });
                          await select(current.id);
                        })}>+1</button>
                        <button className="danger" onClick={() => void run(async () => {
                          await api(`/bom-templates/${current.id}/items/${item.id}`, { method: "DELETE" });
                          await select(current.id);
                        })}>Удалить</button>
                      </>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {manager ? (
            <div className="toolbar">
              <select value={partId} onChange={(event) => setPartId(event.target.value)}>
                {parts.map((item) => <option key={item.id} value={item.id}>{item.sku} — {item.name}</option>)}
              </select>
              <input type="number" min="0.001" step="0.001" value={quantity} onChange={(event) => setQuantity(event.target.value)} />
              <label className="chk"><input type="checkbox" checked={optional} onChange={(event) => setOptional(event.target.checked)} /> Необязательная</label>
              <button onClick={() => void run(async () => {
                await api(`/bom-templates/${current.id}/items`, {
                  method: "POST",
                  body: JSON.stringify({ part_id: partId, quantity: Number(quantity), is_optional: optional }),
                });
                await select(current.id);
              })}>Добавить позицию</button>
            </div>
          ) : null}
          <div className="toolbar">
            <input type="number" min="1" value={kits} onChange={(event) => setKits(event.target.value)} />
            <button className="secondary" onClick={() => void run(async () => {
              setPreview(await api<BomPreview[]>(`/bom-templates/${current.id}/preview?quantity=${kits}`));
            })}>Предпросмотр на N изделий</button>
          </div>
          {preview.map((item) => (
            <p key={item.sku}>{item.sku} · {item.name} · {qty(item.quantity)} {item.unit}</p>
          ))}
        </div>
      ) : <p className="muted">Шаблонов нет.</p>}
    </div>
  );
}

function TemplateFields({
  template, onSave, onArchive,
}: {
  template: BomTemplate;
  onSave: (body: { code: string; name: string; product_line: string | null; version: string }) => Promise<void>;
  onArchive: () => Promise<void>;
}) {
  const [code, setCode] = useState(template.code);
  const [name, setName] = useState(template.name);
  const [productLine, setProductLine] = useState(template.product_line || "");
  const [version, setVersion] = useState(template.version);
  return (
    <div className="toolbar">
      <input value={code} onChange={(event) => setCode(event.target.value)} />
      <input value={name} onChange={(event) => setName(event.target.value)} />
      <input value={productLine} onChange={(event) => setProductLine(event.target.value)} placeholder="Линейка" />
      <input value={version} onChange={(event) => setVersion(event.target.value)} />
      <button className="secondary" onClick={() => void onSave({ code, name, product_line: productLine || null, version })}>Сохранить</button>
      <button className="danger" onClick={() => void onArchive()}>В архив</button>
    </div>
  );
}
