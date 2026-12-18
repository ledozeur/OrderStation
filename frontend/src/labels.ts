import type { OrderStatus, ProcurementStatus } from "./types";

export const ORDER_STATUS: Record<OrderStatus, string> = {
  draft: "Черновик",
  confirmed: "Подтверждён",
  in_procurement: "В закупке",
  completed: "Завершён",
  cancelled: "Отменён",
};

export const LINE_STATUS: Record<ProcurementStatus, string> = {
  not_ordered: "Не заказано",
  ordered: "Заказано",
  in_transit: "В пути",
  received: "Получено",
  cancelled: "Отменено",
};

export const NEXT_STATUS: Partial<Record<ProcurementStatus, ProcurementStatus>> = {
  not_ordered: "ordered",
  ordered: "in_transit",
  in_transit: "received",
};

export function qty(value: string | number): string {
  const number = Number(value);
  return Number.isFinite(number) ? String(number) : String(value);
}

export function todayPlus(days: number): string {
  const date = new Date();
  date.setDate(date.getDate() + days);
  return date.toISOString().slice(0, 10);
}

export function isOverdue(deadline: string | null, status: OrderStatus): boolean {
  if (!deadline || status === "completed" || status === "cancelled") return false;
  return calendarDays(deadline) < 0;
}

export function calendarDays(deadline: string): number {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const end = new Date(`${deadline.slice(0, 10)}T00:00:00`);
  return Math.round((end.getTime() - today.getTime()) / 86_400_000);
}

export function daysWord(value: number): string {
  const abs = Math.abs(value) % 100;
  const last = abs % 10;
  if (abs > 10 && abs < 20) return "дней";
  if (last === 1) return "день";
  if (last >= 2 && last <= 4) return "дня";
  return "дней";
}

export function deadlineText(order: {
  deadline_date: string | null;
  status: OrderStatus;
  deadline_state?: "none" | "ok" | "today" | "overdue";
  days_left?: number | null;
}): string {
  if (order.deadline_state === "none" || !order.deadline_date) return "срок не задан";
  if (order.status === "completed" || order.status === "cancelled") return order.deadline_date;
  const left = typeof order.days_left === "number" ? order.days_left : calendarDays(order.deadline_date);
  if (order.deadline_state === "today" || left === 0) return "срок сегодня";
  if (order.deadline_state === "overdue" || left < 0) {
    return `просрочен на ${Math.abs(left)} ${daysWord(left)}`;
  }
  return `осталось ${left} ${daysWord(left)}`;
}

export function isDatePast(value: string | null): boolean {
  if (!value) return false;
  return calendarDays(value) < 0;
}

const WEEKDAYS = ["", "Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];

export function weekdayName(day: number): string {
  return WEEKDAYS[day] || String(day);
}

export function todayWindow(hours: { weekday: number; opens_at: string | null; closes_at: string | null; is_closed: boolean }[] | undefined): string {
  if (!hours?.length) return "часы на сегодня не заданы";
  const js = new Date().getDay();
  const iso = js === 0 ? 7 : js;
  const row = hours.find((item) => item.weekday === iso);
  if (!row) return "часы на сегодня не заданы";
  if (row.is_closed) return "сегодня выходной";
  if (!row.opens_at || !row.closes_at) return "часы на сегодня не заданы";
  return `сегодня ${row.opens_at.slice(0, 5)}–${row.closes_at.slice(0, 5)}`;
}
