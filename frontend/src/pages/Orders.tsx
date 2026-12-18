import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, ApiError, apiOrNull } from "../api";
import { useAuth } from "../auth";
import { deadlineText, isDatePast, LINE_STATUS, NEXT_STATUS, ORDER_STATUS, qty, todayPlus, todayWindow } from "../labels";
import type { BomTemplate, Carrier, Customer, Order, OrderComment, OrderLine, OrderStatus, Part, ProcurementSummary } from "../types";

const COLUMNS: OrderStatus[] = ["draft", "confirmed", "in_procurement", "completed", "cancelled"];

export function OrdersPage() {
  const { user } = useAuth();
  const manager = user?.role === "manager";
  const buyer = user?.role === "manager" || user?.role === "procurement";
  const [orders, setOrders] = useState<Order[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [parts, setParts] = useState<Part[]>([]);
  const [templates, setTemplates] = useState<BomTemplate[]>([]);
  const [status, setStatus] = useState("");
  const [customerId, setCustomerId] = useState("");
  const [overdue, setOverdue] = useState(false);
  const [selected, setSelected] = useState<Order | null>(null);
  const [lines, setLines] = useState<OrderLine[]>([]);
  const [summary, setSummary] = useState<ProcurementSummary | null>(null);
  const [carriers, setCarriers] = useState<Carrier[] | null>(null);
  const [unordered, setUnordered] = useState<Record<string, number>>({});
  const [error, setError] = useState("");
  const selectedId = useRef<string | null>(null);
  const openedFromQuery = useRef<string | null>(null);
  const [params] = useSearchParams();

  const load = useCallback(async () => {
    const params = new URLSearchParams({ limit: "100" });
    if (status) params.set("status", status);
    if (customerId) params.set("customer_id", customerId);
    if (overdue) params.set("overdue", "true");
    const [nextOrders, nextCustomers, nextParts, nextTemplates] = await Promise.all([
      api<Order[]>(`/orders?${params}`),
      api<Customer[]>("/customers?limit=100&sort=name"),
      api<Part[]>("/parts?limit=200"),
      api<BomTemplate[]>("/bom-templates"),
    ]);
    setOrders(nextOrders);
    setCustomers(nextCustomers);
    setParts(nextParts);
    setTemplates(nextTemplates);
    const nextCarriers = await apiOrNull<Carrier[]>("/carriers");
    setCarriers(Array.isArray(nextCarriers) ? nextCarriers : null);
    setUnordered(await unorderedCounts());
  }, [status, customerId, overdue]);

  useEffect(() => {
    void load().catch((reason: unknown) => setError(reason instanceof ApiError ? reason.message : "Не загрузилось"));
  }, [load]);

  useEffect(() => {
    const id = params.get("id");
    if (!id || openedFromQuery.current === id) return;
    const order = orders.find((item) => item.id === id);
    if (!order) return;
    openedFromQuery.current = id;
    void open(order).catch((reason: unknown) => setError(reason instanceof ApiError ? reason.message : "Не открылся"));
  }, [params, orders]);

  async function open(order: Order) {
    selectedId.current = order.id;
    setSelected(order);
    const [full, nextLines, nextSummary] = await Promise.all([
      api<Order>(`/orders/${order.id}`),
      api<OrderLine[]>(`/orders/${order.id}/lines`),
      api<ProcurementSummary>(`/reports/orders/${order.id}/procurement-summary`),
    ]);
    setSelected(full);
    setLines(nextLines);
    setSummary(nextSummary);
  }

  async function run(action: () => Promise<void>) {
    setError("");
    try {
      await action();
      await load();
      if (!selectedId.current) return;
      const fresh = await api<Order>(`/orders/${selectedId.current}`).catch(() => null);
      if (fresh) await open(fresh);
      else {
        selectedId.current = null;
        setSelected(null);
      }
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Не получилось");
    }
  }

  async function createOrder() {
    const customer = customers.find((item) => item.name === "АвиаТех") || customers[0];
    if (!customer) throw new ApiError("Нет заказчиков");
    const created = await api<Order>("/orders", {
      method: "POST",
      body: JSON.stringify({
        customer_id: customer.id,
        description: "Партия разведчиков",
        deadline_date: todayPlus(21),
      }),
    });
    setStatus("");
    setOverdue(false);
    selectedId.current = created.id;
  }

  const nameOf = (id: string) => customers.find((item) => item.id === id)?.name || "Заказчик";
  const draft = selected?.status === "draft";
  const buying = selected?.status === "confirmed" || selected?.status === "in_procurement";

  return (
    <div>
      <header className="page-head">
        <div>
          <h1>Заказы</h1>
          <p>Черновик собирает менеджер. После подтверждения состав закрыт, закупка двигает позиции.</p>
        </div>
        {manager ? <button onClick={() => void run(createOrder)}>Новый заказ</button> : null}
      </header>
      <div className="toolbar">
        <select value={status} onChange={(event) => setStatus(event.target.value)}>
          <option value="">Все статусы</option>
          {COLUMNS.map((code) => (
            <option key={code} value={code}>{ORDER_STATUS[code]}</option>
          ))}
        </select>
        <select value={customerId} onChange={(event) => setCustomerId(event.target.value)}>
          <option value="">Все заказчики</option>
          {customers.map((item) => (
            <option key={item.id} value={item.id}>{item.name}</option>
          ))}
        </select>
        <label className="chk">
          <input type="checkbox" checked={overdue} onChange={(event) => setOverdue(event.target.checked)} />
          Просроченные
        </label>
      </div>
      {error ? <p className="error">{error}</p> : null}
      <div className="workspace">
        <div className="board">
          {COLUMNS.map((code) => (
            <section key={code}>
              <h2>{ORDER_STATUS[code]}</h2>
              {orders.filter((order) => order.status === code).map((order) => (
                <button
                  key={order.id}
                  className={selected?.id === order.id ? "ticket on" : "ticket"}
                  onClick={() => void open(order).catch((reason: unknown) => setError(reason instanceof ApiError ? reason.message : "Не открылся"))}
                >
                  <b>{order.number}</b>
                  <span>{nameOf(order.customer_id)}</span>
                  <small className={deadlineText(order).startsWith("просрочен") ? "late" : ""}>
                    {deadlineText(order)}
                    {unordered[order.id] ? ` · не заказано ${unordered[order.id]}` : ""}
                  </small>
                </button>
              ))}
            </section>
          ))}
        </div>
        <aside className="drawer">
          {!selected ? <p className="muted">Выберите заказ на доске.</p> : (
            <>
              <h2>{selected.number}</h2>
              <p>{nameOf(selected.customer_id)} · {selected.order_type === "standard" ? "типовой" : "нетиповой"}</p>
              <p className="muted">{selected.description || "Без описания"}</p>
              <p className={deadlineText(selected).startsWith("просрочен") ? "late" : ""}>{deadlineText(selected)}</p>
              {buying && lines.some((line) => line.procurement_status === "not_ordered") ? (
                <div className="banner">
                  <strong>Есть незаказанные позиции</strong>
                  {lines.filter((line) => line.procurement_status === "not_ordered").map((line) => line.part_sku || line.part_name).filter(Boolean).join(", ")}
                </div>
              ) : null}
              <AddressBlock order={selected} />
              <div className="meter"><span style={{ width: `${summary?.percent_received ?? 0}%` }} /></div>
              <p className="muted">Получено {summary?.percent_received ?? 0}%</p>
              {draft && manager && selected ? (
                <DraftEditor
                  key={selected.id}
                  order={selected}
                  customers={customers}
                  parts={parts}
                  templates={templates}
                  carriers={carriers}
                  onApply={(templateId) => run(() => api(`/orders/${selected.id}/apply-template`, { method: "POST", body: JSON.stringify({ template_id: templateId }) }))}
                  onAdd={(partId, quantity, note) => run(async () => {
                    await api(`/orders/${selected.id}/lines`, {
                      method: "POST",
                      body: JSON.stringify({ part_id: partId, quantity, ...(note ? { note } : {}) }),
                    });
                  })}
                  onSave={(body) => run(() => api(`/orders/${selected.id}`, { method: "PATCH", body: JSON.stringify(body) }))}
                  onConfirm={() => run(() => api(`/orders/${selected.id}/confirm`, { method: "POST" }))}
                />
              ) : null}
              {manager && selected && selected.status !== "completed" && selected.status !== "cancelled" ? (
                <button className="danger" onClick={() => void run(() => api(`/orders/${selected.id}/cancel`, { method: "POST" }))}>
                  Отменить заказ
                </button>
              ) : null}
              {buyer && buying && lines.some((line) => line.procurement_status === "not_ordered") ? (
                <button
                  className="secondary"
                  onClick={() => void run(() => api(`/orders/${selected!.id}/lines/procurement-bulk`, {
                    method: "PATCH",
                    body: JSON.stringify(lines.filter((line) => line.procurement_status === "not_ordered").slice(0, 50).map((line) => ({ line_id: line.id, procurement_status: "ordered" }))),
                  }))}
                >
                  Заказать все незаказанные
                </button>
              ) : null}
              <table>
                <thead>
                  <tr><th>Запчасть</th><th>Кол-во</th><th>Закупка</th></tr>
                </thead>
                <tbody>
                  {lines.map((line) => {
                    const next = NEXT_STATUS[line.procurement_status];
                    return (
                      <tr key={line.id}>
                        <td>
                          <b>{line.part_sku}</b>
                          <div className="muted">{line.part_name}</div>
                          <div className="muted">{line.source === "manual" ? "вручную" : "из шаблона"}</div>
                          <DeliveryHint line={line} />
                        </td>
                        <td>
                          {draft && manager ? (
                            <LineEdit
                              key={line.id}
                              line={line}
                              onSave={(quantity, note) => run(() => api(`/orders/${selected!.id}/lines/${line.id}`, {
                                method: "PATCH",
                                body: JSON.stringify({ quantity, note }),
                              }))}
                              onDelete={() => run(() => api(`/orders/${selected!.id}/lines/${line.id}`, { method: "DELETE" }))}
                            />
                          ) : qty(line.quantity)}
                        </td>
                        <td>
                          {LINE_STATUS[line.procurement_status]}
                          {buyer && buying ? (
                            <div className="stack">
                              {next ? (
                                <button onClick={() => void run(() => api(`/orders/${selected!.id}/lines/${line.id}/procurement`, {
                                  method: "PATCH",
                                  body: JSON.stringify({ procurement_status: next }),
                                }))}
                                >{LINE_STATUS[next]}</button>
                              ) : null}
                              {line.procurement_status !== "received" && line.procurement_status !== "cancelled" ? (
                                <button className="secondary" onClick={() => void run(() => api(`/orders/${selected!.id}/lines/${line.id}/procurement`, {
                                  method: "PATCH",
                                  body: JSON.stringify({ procurement_status: "cancelled" }),
                                }))}
                                >Отменить позицию</button>
                              ) : null}
                              <ProcurementFields
                                key={`${line.id}-${line.supplier_name}-${line.expected_delivery_date}`}
                                line={line}
                                onSave={(body) => run(() => api(`/orders/${selected!.id}/lines/${line.id}/procurement`, {
                                  method: "PATCH",
                                  body: JSON.stringify(body),
                                }))}
                              />
                            </div>
                          ) : null}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <Comments orderId={selected.id} canWrite={buyer} />
            </>
          )}
        </aside>
      </div>
    </div>
  );
}

function DraftEditor({
  order, customers, parts, templates, carriers, onApply, onAdd, onSave, onConfirm,
}: {
  order: Order;
  customers: Customer[];
  parts: Part[];
  templates: BomTemplate[];
  carriers: Carrier[] | null;
  onApply: (templateId: string) => Promise<void>;
  onAdd: (partId: string, quantity: number, note: string) => Promise<void>;
  onSave: (body: Record<string, unknown>) => Promise<void>;
  onConfirm: () => Promise<void>;
}) {
  const addressReady = "ship_city" in order;
  const [customerId, setCustomerId] = useState(order.customer_id);
  const [description, setDescription] = useState(order.description || "");
  const [deadline, setDeadline] = useState(order.deadline_date || "");
  const [city, setCity] = useState(order.ship_city || "");
  const [address, setAddress] = useState(order.ship_address || "");
  const [shipNote, setShipNote] = useState(order.ship_note || "");
  const [carrierId, setCarrierId] = useState(order.carrier_id || "");
  const [templateId, setTemplateId] = useState(templates.find((item) => item.name.includes("Разведчик"))?.id || templates[0]?.id || "");
  const [partId, setPartId] = useState(parts[0]?.id || "");
  const [quantity, setQuantity] = useState("1");
  const [note, setNote] = useState("");

  return (
    <div className="stack">
      <select value={customerId} onChange={(event) => setCustomerId(event.target.value)}>
        {customers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select>
      <input value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Описание" />
      <input type="date" value={deadline} onChange={(event) => setDeadline(event.target.value)} />
      <input value={city} onChange={(event) => setCity(event.target.value)} placeholder="Город отправки" />
      <input value={address} onChange={(event) => setAddress(event.target.value)} placeholder="Улица и дом" />
      <input value={shipNote} onChange={(event) => setShipNote(event.target.value)} placeholder="Комментарий курьеру" />
      {carriers ? (
        <select value={carrierId} onChange={(event) => setCarrierId(event.target.value)}>
          <option value="">Перевозчик не выбран</option>
          {carriers.filter((item) => item.is_active).map((item) => (
            <option key={item.id} value={item.id}>{item.name} · {todayWindow(item.hours)}</option>
          ))}
        </select>
      ) : <p className="muted">Перевозчика можно будет выбрать, когда появится справочник.</p>}
      <div className="toolbar">
        <button className="secondary" onClick={() => void onSave({
          customer_id: customerId,
          description,
          deadline_date: deadline || null,
          ...(addressReady ? {
            ship_city: city || null,
            ship_address: address || null,
            ship_note: shipNote || null,
            carrier_id: carrierId || null,
          } : {}),
        })}
        >Сохранить</button>
        <button className="secondary" onClick={() => void onSave({ customer_id: customerId, description, deadline_date: null })}>Убрать срок</button>
        {!addressReady ? <span className="muted">Адрес и перевозчик на экране есть, сервер их сохранит после своих задач.</span> : null}
      </div>
      <div className="toolbar">
        <select value={templateId} onChange={(event) => setTemplateId(event.target.value)}>
          {templates.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
        <button onClick={() => void onApply(templateId)}>Применить шаблон</button>
      </div>
      <div className="toolbar">
        <select value={partId} onChange={(event) => setPartId(event.target.value)}>
          {parts.map((item) => <option key={item.id} value={item.id}>{item.sku} — {item.name}</option>)}
        </select>
        <input type="number" min="0.001" step="0.001" value={quantity} onChange={(event) => setQuantity(event.target.value)} />
        <input value={note} onChange={(event) => setNote(event.target.value)} placeholder="Примечание" />
        <button onClick={() => void onAdd(partId, Number(quantity), note)}>Добавить</button>
      </div>
      <button onClick={() => void onConfirm()}>Подтвердить заказ</button>
    </div>
  );
}

function LineEdit({ line, onSave, onDelete }: { line: OrderLine; onSave: (quantity: number, note: string | null) => Promise<void>; onDelete: () => Promise<void> }) {
  const [quantity, setQuantity] = useState(qty(line.quantity));
  const [note, setNote] = useState(line.note || "");
  return (
    <div className="stack">
      <input type="number" min="0.001" step="0.001" value={quantity} onChange={(event) => setQuantity(event.target.value)} />
      <input value={note} onChange={(event) => setNote(event.target.value)} placeholder="Примечание" />
      <button className="secondary" onClick={() => void onSave(Number(quantity), note || null)}>Сохранить</button>
      <button className="danger" onClick={() => void onDelete()}>Удалить</button>
    </div>
  );
}

async function unorderedCounts(): Promise<Record<string, number>> {
  const remote = await apiOrNull<Record<string, unknown>[]>("/reports/unordered");
  if (Array.isArray(remote)) {
    const counts: Record<string, number> = {};
    for (const row of remote) {
      const id = String(row.order_id || row.id || "");
      const count = typeof row.not_ordered_count === "number"
        ? row.not_ordered_count
        : typeof row.count === "number"
          ? row.count
          : Array.isArray(row.skus) ? row.skus.length : 0;
      if (id) counts[id] = count;
    }
    return counts;
  }
  const [confirmed, buying] = await Promise.all([
    api<Order[]>("/orders?status=confirmed&limit=100"),
    api<Order[]>("/orders?status=in_procurement&limit=100"),
  ]);
  const counts: Record<string, number> = {};
  await Promise.all([...confirmed, ...buying].map(async (order) => {
    const orderLines = await api<OrderLine[]>(`/orders/${order.id}/lines`);
    const count = orderLines.filter((line) => line.procurement_status === "not_ordered").length;
    if (count > 0) counts[order.id] = count;
  }));
  return counts;
}

function AddressBlock({ order }: { order: Order }) {
  if (order.status === "draft") return null;
  const place = [order.ship_city, order.ship_address].filter(Boolean).join(", ");
  if (!place && !order.ship_note && !order.carrier) return null;
  return (
    <div>
      {place ? <p>{place}</p> : null}
      {order.ship_note ? <p className="muted">{order.ship_note}</p> : null}
      {order.carrier ? (
        <p>{order.carrier.name} · {order.carrier.closed_today ? "сегодня выходной" : order.carrier.today_hours || "часы не заданы"}</p>
      ) : null}
    </div>
  );
}

function DeliveryHint({ line }: { line: OrderLine }) {
  const waiting = line.procurement_status === "ordered" || line.procurement_status === "in_transit";
  if (waiting && !line.expected_delivery_date) return <div className="late">нет даты поставки</div>;
  if (!line.expected_delivery_date) return null;
  const late = waiting && isDatePast(line.expected_delivery_date);
  return <div className={late ? "late" : "muted"}>поставка {line.expected_delivery_date}</div>;
}

function Comments({ orderId, canWrite }: { orderId: string; canWrite: boolean }) {
  const [items, setItems] = useState<OrderComment[] | null>(null);
  const [missing, setMissing] = useState(false);
  const [text, setText] = useState("");
  const [localError, setLocalError] = useState("");

  const loadComments = useCallback(async () => {
    const rows = await apiOrNull<OrderComment[]>(`/orders/${orderId}/comments`);
    const list = Array.isArray(rows) ? rows : null;
    setMissing(list === null);
    setItems(list);
  }, [orderId]);

  useEffect(() => {
    void loadComments().catch((reason: unknown) => {
      setLocalError(reason instanceof ApiError ? reason.message : "Комментарии не загрузились");
    });
  }, [loadComments]);

  return (
    <div>
      <h2>Комментарии</h2>
      {missing ? <p className="muted">Список и поле уже на месте. Сохранение включится, когда появится маршрут комментариев.</p> : null}
      {items?.length === 0 ? <p className="muted">Пока пусто.</p> : null}
      {items?.map((item) => (
        <div key={item.id} className="comment">
          <b>{item.author_name || "Сотрудник"}</b>
          <span>{item.text}</span>
          <span className="muted">{new Date(item.created_at).toLocaleString("ru-RU")}</span>
        </div>
      ))}
      {canWrite && !missing ? (
        <div className="stack">
          <textarea value={text} onChange={(event) => setText(event.target.value)} placeholder="Комментарий к заказу" />
          <button onClick={() => void (async () => {
            setLocalError("");
            try {
              await api(`/orders/${orderId}/comments`, { method: "POST", body: JSON.stringify({ text }) });
              setText("");
              await loadComments();
            } catch (reason) {
              setLocalError(reason instanceof ApiError ? reason.message : "Не отправилось");
            }
          })()}
          >Добавить</button>
        </div>
      ) : null}
      {localError ? <p className="error">{localError}</p> : null}
    </div>
  );
}

function ProcurementFields({ line, onSave }: { line: OrderLine; onSave: (body: { supplier_name: string | null; expected_delivery_date: string | null }) => Promise<void> }) {
  const [supplier, setSupplier] = useState(line.supplier_name || "");
  const [expected, setExpected] = useState(line.expected_delivery_date || "");
  return (
    <div className="stack">
      <input value={supplier} onChange={(event) => setSupplier(event.target.value)} placeholder="Поставщик" />
      <input type="date" value={expected} onChange={(event) => setExpected(event.target.value)} />
      <button className="secondary" onClick={() => void onSave({ supplier_name: supplier || null, expected_delivery_date: expected || null })}>Сохранить поставку</button>
    </div>
  );
}
