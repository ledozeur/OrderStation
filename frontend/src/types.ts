export type Role = "manager" | "procurement" | "viewer";

export type User = {
  id: string;
  email: string;
  full_name: string | null;
  role: Role;
};

export type Customer = {
  id: string;
  name: string;
  contact_person: string | null;
  phone: string | null;
  email: string | null;
  notes: string | null;
};

export type Part = {
  id: string;
  sku: string;
  name: string;
  unit: string;
  category: string | null;
  is_active: boolean;
};

export type BomItem = {
  id: string;
  template_id: string;
  part_id: string;
  quantity: string;
  is_optional: boolean;
  note: string | null;
};

export type BomTemplate = {
  id: string;
  code: string;
  name: string;
  product_line: string | null;
  version: string;
  is_active: boolean;
  items: BomItem[];
};

export type BomPreview = {
  sku: string;
  name: string;
  unit: string;
  quantity: string;
  is_optional: boolean;
};

export type OrderStatus =
  | "draft"
  | "confirmed"
  | "in_procurement"
  | "completed"
  | "cancelled";

export type DeadlineState = "none" | "ok" | "today" | "overdue";

export type Order = {
  id: string;
  number: string;
  customer_id: string;
  template_id: string | null;
  order_type: "standard" | "custom";
  status: OrderStatus;
  deadline_date: string | null;
  description: string | null;
  confirmed_at: string | null;
  ship_city?: string | null;
  ship_address?: string | null;
  ship_note?: string | null;
  carrier_id?: string | null;
  deadline_state?: DeadlineState;
  days_left?: number | null;
  carrier?: {
    id: string;
    name: string;
    today_hours?: string | null;
    closed_today?: boolean;
  } | null;
};

export type OrderComment = {
  id: string;
  order_id: string;
  author_id: string;
  author_name?: string | null;
  text: string;
  created_at: string;
};

export type CarrierHour = {
  weekday: number;
  opens_at: string | null;
  closes_at: string | null;
  is_closed: boolean;
};

export type Carrier = {
  id: string;
  name: string;
  phone: string | null;
  is_active: boolean;
  hours?: CarrierHour[];
};

export type UnorderedRow = {
  order_id: string;
  order_number: string;
  customer_name?: string;
  not_ordered_count: number;
  skus: string[];
};

export type PartDeliveryRow = {
  order_id: string;
  order_number: string;
  part_sku: string;
  part_name: string;
  expected_delivery_date: string;
  procurement_status: ProcurementStatus;
};

export type ProcurementStatus =
  | "not_ordered"
  | "ordered"
  | "in_transit"
  | "received"
  | "cancelled";

export type OrderLine = {
  id: string;
  order_id: string;
  part_id: string;
  part_sku?: string;
  part_name?: string;
  quantity: string;
  source: "template" | "manual";
  procurement_status: ProcurementStatus;
  supplier_name: string | null;
  expected_delivery_date: string | null;
  actual_delivery_date: string | null;
  note: string | null;
};

export type ProcurementSummary = {
  order_id: string;
  total_lines: number;
  by_status: Record<ProcurementStatus, number>;
  percent_received: number;
};

export type PartImportResult = {
  created: number;
  skipped: number;
  errors: string[];
};
