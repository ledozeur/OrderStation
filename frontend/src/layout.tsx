import { NavLink, Navigate, Outlet } from "react-router-dom";
import { useAuth } from "./auth";

const LINKS = [
  ["/orders", "Заказы"],
  ["/customers", "Заказчики"],
  ["/parts", "Запчасти"],
  ["/bom", "Шаблоны"],
  ["/carriers", "Перевозчики"],
  ["/reports", "Сроки"],
];

export function Shell() {
  const { user, loading, logout } = useAuth();
  if (loading) return <p className="center">Загрузка…</p>;
  if (!user) return <Navigate to="/login" replace />;

  return (
    <div className="shell">
      <aside>
        <div className="brand">OrderStation</div>
        <nav>
          {LINKS.map(([to, title]) => (
            <NavLink key={to} to={to}>
              {title}
            </NavLink>
          ))}
        </nav>
        <div className="me">
          <b>{user.full_name || user.email}</b>
          <span>{user.role === "manager" ? "Менеджер" : user.role === "procurement" ? "Закупка" : "Просмотр"}</span>
          <button className="ghost" onClick={logout}>
            Выйти
          </button>
        </div>
      </aside>
      <section className="content">
        <Outlet />
      </section>
    </div>
  );
}
