import { useEffect, useState } from "react";
import { api, ApiError, apiOrNull } from "../api";
import { useAuth } from "../auth";
import { todayWindow, weekdayName } from "../labels";
import type { Carrier, CarrierHour } from "../types";

const EMPTY_HOURS: CarrierHour[] = [1, 2, 3, 4, 5, 6, 7].map((weekday) => ({
  weekday,
  opens_at: weekday <= 5 ? "09:00" : "",
  closes_at: weekday <= 5 ? "18:00" : "",
  is_closed: weekday > 5,
}));

function clock(value: string | null): string {
  return value ? value.slice(0, 5) : "";
}

function toApiTime(value: string): string | null {
  if (!value) return null;
  return value.length === 5 ? `${value}:00` : value;
}

export function CarriersPage() {
  const { user } = useAuth();
  const manager = user?.role === "manager";
  const [rows, setRows] = useState<Carrier[]>([]);
  const [missing, setMissing] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [active, setActive] = useState(true);
  const [hours, setHours] = useState<CarrierHour[]>(EMPTY_HOURS);
  const [error, setError] = useState("");

  async function load() {
    const list = await apiOrNull<Carrier[]>("/carriers");
    if (!Array.isArray(list)) {
      setMissing(true);
      setRows([]);
      return;
    }
    setMissing(false);
    setRows(manager ? list : list.filter((item) => item.is_active));
  }

  useEffect(() => {
    void load().catch((reason: unknown) => setError(reason instanceof ApiError ? reason.message : "Не загрузилось"));
  }, []);

  async function run(action: () => Promise<void>) {
    setError("");
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Не получилось");
    }
  }

  function edit(carrier: Carrier) {
    setEditing(carrier.id);
    setName(carrier.name);
    setPhone(carrier.phone || "");
    setActive(carrier.is_active);
    const known = carrier.hours || [];
    setHours(EMPTY_HOURS.map((day) => {
      const row = known.find((item) => item.weekday === day.weekday);
      return row
        ? { ...row, opens_at: clock(row.opens_at), closes_at: clock(row.closes_at) }
        : day;
    }));
  }

  function changeHour(weekday: number, patch: Partial<CarrierHour>) {
    setHours((current) => current.map((row) => (row.weekday === weekday ? { ...row, ...patch } : row)));
  }

  async function save() {
    for (const row of hours) {
      if (row.is_closed) continue;
      if (!row.opens_at || !row.closes_at || row.closes_at <= row.opens_at) {
        throw new ApiError(`У ${weekdayName(row.weekday)} закрытие должно быть позже открытия`);
      }
    }
    const body = { name, phone: phone || null, is_active: active };
    const hourBody = hours.map((row) => ({
      weekday: row.weekday,
      opens_at: row.is_closed ? null : toApiTime(row.opens_at || ""),
      closes_at: row.is_closed ? null : toApiTime(row.closes_at || ""),
      is_closed: row.is_closed,
    }));
    const saved = editing
      ? await api<Carrier>(`/carriers/${editing}`, { method: "PATCH", body: JSON.stringify(body) })
      : await api<Carrier>("/carriers", { method: "POST", body: JSON.stringify(body) });
    await api(`/carriers/${saved.id}/hours`, { method: "PUT", body: JSON.stringify(hourBody) });
    setEditing(null);
    setName("");
    setPhone("");
    setActive(true);
    setHours(EMPTY_HOURS);
    await load();
  }

  return (
    <div>
      <header className="page-head">
        <div>
          <h1>Перевозчики</h1>
          <p>Компания и часы приёма по дням. В заказ её выбирают, пока он ещё черновик.</p>
        </div>
      </header>
      {error ? <p className="error">{error}</p> : null}
      {missing ? (
        <p className="muted">Справочник появится, когда заработает маршрут /carriers. Форма ниже уже отправляет название, телефон и семь дней.</p>
      ) : null}
      <div className="split">
        <div>
          {rows.map((carrier) => (
            <article key={carrier.id} className="report-row">
              <div>
                <b>{carrier.name}</b>
                <span className="muted"> {carrier.phone || "без телефона"} · {todayWindow(carrier.hours)}</span>
                {!carrier.is_active ? <span className="tag">скрыта</span> : null}
              </div>
              {manager ? (
                <span>
                  <button className="secondary" onClick={() => void run(async () => edit(await api<Carrier>(`/carriers/${carrier.id}`)))}>Открыть</button>
                  <button className="danger" onClick={() => void run(async () => { await api(`/carriers/${carrier.id}`, { method: "DELETE" }); await load(); })}>Удалить</button>
                </span>
              ) : null}
            </article>
          ))}
          {!missing && rows.length === 0 ? <p className="muted">Перевозчиков пока нет.</p> : null}
        </div>
        {manager ? (
          <form className="card form" onSubmit={(event) => { event.preventDefault(); void run(save); }}>
            <h2>{editing ? "Правка" : "Новая компания"}</h2>
            <input value={name} onChange={(event) => setName(event.target.value)} placeholder="Название" required />
            <input value={phone} onChange={(event) => setPhone(event.target.value)} placeholder="Телефон" />
            <label className="chk">
              <input type="checkbox" checked={active} onChange={(event) => setActive(event.target.checked)} />
              Активна
            </label>
            {hours.map((row) => (
              <div key={row.weekday} className="week">
                <b>{weekdayName(row.weekday)}</b>
                <input type="time" value={clock(row.opens_at)} disabled={row.is_closed} onChange={(event) => changeHour(row.weekday, { opens_at: event.target.value })} />
                <input type="time" value={clock(row.closes_at)} disabled={row.is_closed} onChange={(event) => changeHour(row.weekday, { closes_at: event.target.value })} />
                <label className="chk">
                  <input type="checkbox" checked={row.is_closed} onChange={(event) => changeHour(row.weekday, { is_closed: event.target.checked })} />
                  выходной
                </label>
              </div>
            ))}
            <button type="submit" disabled={missing}>{editing ? "Сохранить" : "Создать"}</button>
          </form>
        ) : null}
      </div>
    </div>
  );
}
