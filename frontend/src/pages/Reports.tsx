import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api";
import { isOverdue, ORDER_STATUS } from "../labels";
import type { Customer, Order } from "../types";

export function ReportsPage() {
  const [rows, setRows] = useState<Order[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [days, setDays] = useState("");
  const [overdue, setOverdue] = useState(false);
  const [error, setError] = useState("");

  async function load(nextDays = days, nextOverdue = overdue) {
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
  }

  useEffect(() => {
    void load("", false).catch((reason: unknown) => setError(reason instanceof ApiError ? reason.message : "Не загрузилось"));
  }, []);

  const nameOf = (id: string) => customers.find((item) => item.id === id)?.name || "Заказчик";

  return (
    <div>
      <header className="page-head">
        <div>
          <h1>Сроки</h1>
          <p>Открытые заказы с датой. Просрочка — срок раньше сегодня, заказ не завершён и не отменён.</p>
        </div>
      </header>
      <div className="toolbar">
        <input type="number" min="0" value={days} onChange={(event) => setDays(event.target.value)} placeholder="Ближайшие N дней" />
        <label className="chk"><input type="checkbox" checked={overdue} onChange={(event) => setOverdue(event.target.checked)} /> Только просроченные</label>
        <button onClick={() => void load().catch((reason: unknown) => setError(reason instanceof ApiError ? reason.message : "Не получилось"))}>Показать</button>
      </div>
      {error ? <p className="error">{error}</p> : null}
      {rows.length === 0 ? <p className="muted">Нет заказов со сроком по этому фильтру.</p> : rows.map((order) => (
        <article key={order.id} className="report-row">
          <div>
            <b>{order.number}</b>
            <span>{nameOf(order.customer_id)}</span>
          </div>
          <span className={isOverdue(order.deadline_date, order.status) ? "late" : ""}>{order.deadline_date}</span>
          <span>{ORDER_STATUS[order.status]}</span>
          <Link to="/orders">К доске</Link>
        </article>
      ))}
    </div>
  );
}
