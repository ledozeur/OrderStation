import { useState } from "react";
import { Navigate } from "react-router-dom";
import { ApiError, login } from "../api";
import { useAuth } from "../auth";

const DEMOS = [
  { email: "admin@example.com", password: "admin", title: "Менеджер", text: "Заказчики, запчасти, заказы, шаблоны" },
  { email: "procurement@example.com", password: "procurement", title: "Закупка", text: "Статусы и поставки по позициям заказа" },
];

export function LoginPage() {
  const { user, loading, refresh } = useAuth();
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  if (!loading && user) return <Navigate to="/orders" replace />;

  async function enter(email: string, password: string) {
    setPending(true);
    setError("");
    try {
      await login(email, password);
      await refresh();
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Не удалось войти");
    } finally {
      setPending(false);
    }
  }

  return (
    <main className="login">
      <p className="eyebrow">OrderStation</p>
      <h1>Учёт заказов БПЛА</h1>
      <p className="lead">Менеджер собирает заказ. Закупка ведёт поставку уже подтверждённых позиций.</p>
      <div className="role-grid">
        {DEMOS.map((demo) => (
          <button key={demo.email} disabled={pending} onClick={() => void enter(demo.email, demo.password)}>
            <strong>{demo.title}</strong>
            <span>{demo.email}</span>
            <small>{demo.text}</small>
          </button>
        ))}
      </div>
      {error ? <p className="error">{error}</p> : null}
    </main>
  );
}
