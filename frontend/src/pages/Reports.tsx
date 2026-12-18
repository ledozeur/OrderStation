import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, apiOrNull } from "../api";
import { calendarDays, isDatePast, LINE_STATUS, ORDER_STATUS } from "../labels";
import type { Customer, Order, OrderLine, PartDeliveryRow, UnorderedRow } from "../types";

type AlertKind = "overdue" | "today" | "due_soon";

type Alert = {
  id: string;
  number: string;
  customer: string;
  deadline: string;
  kind: AlertKind;
};

const KIND: Record<AlertKind, string> = {
  overdue: "просрочен",
  today: "сегодня",
  due_soon: "скоро",
};

function textOf(row: Record<string, unknown>, keys: string[]): string {
  for (const key of keys) {
    const value = row[key];
    if (typeof value === "string" && value) return value;
    if (typeof value === "number") return String(value);
  }
  return "";
}

function alertsFromOrders(orders: Order[], customers: Customer[]): Alert[] {
  return orders.flatMap((order) => {
    if (!order.deadline_date) return [];
    const left = typeof order.days_left === "number" ? order.days_left : calendarDays(order.deadline_date);
    if (left > 3) return [];
    const kind: AlertKind = left < 0 ? "overdue" : left === 0 ? "today" : "due_soon";
    const customer = customers.find((item) => item.id === order.customer_id)?.name || "Заказчик";
    return [{ id: order.id, number: order.number, customer, deadline: order.deadline_date, kind }];
  });
}

export function ReportsPage() {
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [rows, setRows] = useState<Order[]>([]);
  const [unordered, setUnordered] = useState<UnorderedRow[]>([]);
  const [deliveries, setDeliveries] = useState<PartDeliveryRow[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [days, setDays] = useState("");
  const [overdue, setOverdue] = useState(false);
  const [deliveryDays, setDeliveryDays] = useState("");
  const [deliveryOverdue, setDeliveryOverdue] = useState(false);
  const [error, setError] = useState("");

  async function load(nextDays = days, nextOverdue = overdue, nextDeliveryDays = deliveryDays, nextDeliveryOverdue = deliveryOverdue) {
    const params = new URLSearchParams();
    if (nextDays !== "") params.set("due_in_days", nextDays);
    if (nextOverdue) params.set("overdue", "true");
    const query = params.toString();
    const [orders, nextCustomers] = await Promise.all([
      api<Order[]>(`/reports/deadlines${query ? `?${query}` : ""}`),
      api<Customer[]>("/customers?limit=100"),
    ]);
    setRows(orders);
    setCustomers(nextCustomers);

    const remoteAlerts = await apiOrNull<Record<string, unknown>[]>("/reports/deadline-alerts");
    if (Array.isArray(remoteAlerts)) {
      setAlerts(remoteAlerts.flatMap((row) => {
        const id = textOf(row, ["order_id", "id"]);
        const number = textOf(row, ["order_number", "number"]);
        const deadline = textOf(row, ["deadline_date", "date"]);
        if (!id || !number || !deadline) return [];
        const flag = textOf(row, ["flag", "kind", "state"]);
        const left = calendarDays(deadline);
        const kind: AlertKind = flag === "overdue" || left < 0 ? "overdue" : flag === "today" || left === 0 ? "today" : "due_soon";
        return [{
          id,
          number,
          customer: textOf(row, ["customer_name", "customer"]) || nextCustomers.find((item) => item.id === textOf(row, ["customer_id"]))?.name || "Заказчик",
          deadline,
          kind,
        }];
      }));
    } else {
      const open = await api<Order[]>("/reports/deadlines");
      setAlerts(alertsFromOrders(open, nextCustomers));
    }

    const remoteUnordered = await apiOrNull<Record<string, unknown>[]>("/reports/unordered");
    const remoteDeliveries = await apiOrNull<Record<string, unknown>[]>(deliveryQuery(nextDeliveryDays, nextDeliveryOverdue));
    if (Array.isArray(remoteUnordered) && Array.isArray(remoteDeliveries)) {
      setUnordered(remoteUnordered.flatMap(asUnordered));
      setDeliveries(remoteDeliveries.flatMap(asDelivery));
      return;
    }

    const all = await api<Order[]>("/orders?limit=100");
    const watched = all.filter((order) => order.status !== "cancelled");
    const packs = await Promise.all(watched.map(async (order) => ({
      order,
      lines: await api<OrderLine[]>(`/orders/${order.id}/lines`),
    })));
    if (!Array.isArray(remoteUnordered)) setUnordered(packs.flatMap(({ order, lines }) => localUnordered(order, lines, nextCustomers)));
    else setUnordered(remoteUnordered.flatMap(asUnordered));
    if (!Array.isArray(remoteDeliveries)) setDeliveries(filterDeliveries(packs.flatMap(({ order, lines }) => localDeliveries(order, lines)), nextDeliveryDays, nextDeliveryOverdue));
    else setDeliveries(remoteDeliveries.flatMap(asDelivery));
  }

  useEffect(() => {
    void load("", false, "", false).catch((reason: unknown) => setError(reason instanceof ApiError ? reason.message : "Не загрузилось"));
  }, []);

  const nameOf = (id: string) => customers.find((item) => item.id === id)?.name || "Заказчик";

  return (
    <div>
      <header className="page-head">
        <div>
          <h1>Сроки</h1>
          <p>Сначала то, что горит сегодня и в ближайшие три дня. Ниже — незаказанные позиции и поставки запчастей.</p>
        </div>
      </header>
      {error ? <p className="error">{error}</p> : null}

      <h2>Надо успеть</h2>
      {alerts.length === 0 ? <p className="muted">Нет просроченных заказов и нет сроков на ближайшие три дня.</p> : alerts.map((alert) => (
        <article key={alert.id} className="report-row">
          <div>
            <b>{alert.number}</b>
            <span>{alert.customer}</span>
          </div>
          <span className={alert.kind === "overdue" ? "late" : ""}>{alert.deadline}</span>
          <span className={alert.kind === "overdue" ? "tag late" : "tag"}>{KIND[alert.kind]}</span>
          <Link to={`/orders?id=${alert.id}`}>К заказу</Link>
        </article>
      ))}

      <h2 className="section-gap">Не заказано</h2>
      {unordered.length === 0 ? <p className="muted">У подтверждённых заказов все позиции уже заказаны или отменены.</p> : unordered.map((row) => (
        <article key={row.order_id} className="report-row">
          <div>
            <b>{row.order_number}</b>
            <span>{row.customer_name || ""}</span>
            <div className="muted">{row.skus.join(", ")}</div>
          </div>
          <span className="late">{row.not_ordered_count} не заказано</span>
          <Link to={`/orders?id=${row.order_id}`}>К заказу</Link>
        </article>
      ))}

      <h2 className="section-gap">Поставки запчастей</h2>
      <div className="toolbar">
        <input type="number" min="0" value={deliveryDays} onChange={(event) => setDeliveryDays(event.target.value)} placeholder="Приедут за N дней" />
        <label className="chk">
          <input type="checkbox" checked={deliveryOverdue} onChange={(event) => setDeliveryOverdue(event.target.checked)} />
          Опаздывают
        </label>
        <button onClick={() => void load().catch((reason: unknown) => setError(reason instanceof ApiError ? reason.message : "Не получилось"))}>Показать поставки</button>
      </div>
      {deliveries.length === 0 ? <p className="muted">Нет заказанных позиций с датой поставки по этому фильтру.</p> : deliveries.map((row) => (
        <article key={`${row.order_id}-${row.part_sku}-${row.expected_delivery_date}`} className="report-row">
          <div>
            <b>{row.part_sku}</b>
            <span>{row.part_name}</span>
            <div className="muted">{row.order_number}</div>
          </div>
          <span className={isDatePast(row.expected_delivery_date) ? "late" : ""}>{row.expected_delivery_date}</span>
          <span>{LINE_STATUS[row.procurement_status]}</span>
          <Link to={`/orders?id=${row.order_id}`}>К заказу</Link>
        </article>
      ))}

      <h2 className="section-gap">Все сроки заказов</h2>
      <div className="toolbar">
        <input type="number" min="0" value={days} onChange={(event) => setDays(event.target.value)} placeholder="Ближайшие N дней" />
        <label className="chk"><input type="checkbox" checked={overdue} onChange={(event) => setOverdue(event.target.checked)} /> Только просроченные</label>
        <button onClick={() => void load().catch((reason: unknown) => setError(reason instanceof ApiError ? reason.message : "Не получилось"))}>Показать</button>
      </div>
      {rows.length === 0 ? <p className="muted">Нет заказов со сроком по этому фильтру.</p> : rows.map((order) => (
        <article key={order.id} className="report-row">
          <div>
            <b>{order.number}</b>
            <span>{nameOf(order.customer_id)}</span>
          </div>
          <span className={isDatePast(order.deadline_date) && order.status !== "completed" && order.status !== "cancelled" ? "late" : ""}>{order.deadline_date}</span>
          <span>{ORDER_STATUS[order.status]}</span>
          <Link to={`/orders?id=${order.id}`}>К заказу</Link>
        </article>
      ))}
    </div>
  );
}

function deliveryQuery(days: string, overdue: boolean): string {
  const params = new URLSearchParams();
  if (days !== "") params.set("due_in_days", days);
  if (overdue) params.set("overdue", "true");
  const query = params.toString();
  return `/reports/part-deliveries${query ? `?${query}` : ""}`;
}

function asUnordered(row: Record<string, unknown>): UnorderedRow[] {
  const orderId = textOf(row, ["order_id", "id"]);
  const number = textOf(row, ["order_number", "number"]);
  if (!orderId || !number) return [];
  const skus = Array.isArray(row.skus) ? row.skus.map(String) : Array.isArray(row.part_skus) ? row.part_skus.map(String) : [];
  const count = typeof row.not_ordered_count === "number" ? row.not_ordered_count : typeof row.count === "number" ? row.count : skus.length;
  return [{ order_id: orderId, order_number: number, customer_name: textOf(row, ["customer_name", "customer"]), not_ordered_count: count, skus }];
}

function asDelivery(row: Record<string, unknown>): PartDeliveryRow[] {
  const orderId = textOf(row, ["order_id", "id"]);
  const sku = textOf(row, ["part_sku", "sku"]);
  const date = textOf(row, ["expected_delivery_date", "date"]);
  const status = textOf(row, ["procurement_status", "status"]);
  if (!orderId || !sku || !date) return [];
  if (status !== "ordered" && status !== "in_transit") return [];
  return [{
    order_id: orderId,
    order_number: textOf(row, ["order_number", "number"]),
    part_sku: sku,
    part_name: textOf(row, ["part_name", "name"]),
    expected_delivery_date: date,
    procurement_status: status === "in_transit" ? "in_transit" : "ordered",
  }];
}

function localUnordered(order: Order, lines: OrderLine[], customers: Customer[]): UnorderedRow[] {
  if (order.status !== "confirmed" && order.status !== "in_procurement") return [];
  const pending = lines.filter((line) => line.procurement_status === "not_ordered");
  if (pending.length === 0) return [];
  return [{
    order_id: order.id,
    order_number: order.number,
    customer_name: customers.find((item) => item.id === order.customer_id)?.name,
    not_ordered_count: pending.length,
    skus: pending.map((line) => line.part_sku || line.part_id),
  }];
}

function localDeliveries(order: Order, lines: OrderLine[]): PartDeliveryRow[] {
  return lines.flatMap((line) => {
    if (!line.expected_delivery_date) return [];
    if (line.procurement_status !== "ordered" && line.procurement_status !== "in_transit") return [];
    return [{
      order_id: order.id,
      order_number: order.number,
      part_sku: line.part_sku || line.part_id,
      part_name: line.part_name || "",
      expected_delivery_date: line.expected_delivery_date,
      procurement_status: line.procurement_status,
    }];
  });
}

function filterDeliveries(rows: PartDeliveryRow[], days: string, overdue: boolean): PartDeliveryRow[] {
  const limit = days === "" ? null : Number(days);
  return rows.filter((row) => {
    const left = calendarDays(row.expected_delivery_date);
    const late = left < 0;
    const soon = limit !== null && left >= 0 && left <= limit;
    if (overdue && limit !== null) return late || soon;
    if (overdue) return late;
    if (limit !== null) return soon;
    return true;
  });
}
