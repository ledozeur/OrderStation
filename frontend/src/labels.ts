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
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return new Date(`${deadline}T00:00:00`) < today;
}
