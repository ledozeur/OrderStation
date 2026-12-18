import { Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider } from "./auth";
import { Shell } from "./layout";
import { BomPage } from "./pages/Bom";
import { CarriersPage } from "./pages/Carriers";
import { CustomersPage } from "./pages/Customers";
import { LoginPage } from "./pages/Login";
import { OrdersPage } from "./pages/Orders";
import { PartsPage } from "./pages/Parts";
import { ReportsPage } from "./pages/Reports";

export default function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route element={<Shell />}>
          <Route path="/orders" element={<OrdersPage />} />
          <Route path="/customers" element={<CustomersPage />} />
          <Route path="/parts" element={<PartsPage />} />
          <Route path="/bom" element={<BomPage />} />
          <Route path="/carriers" element={<CarriersPage />} />
          <Route path="/reports" element={<ReportsPage />} />
        </Route>
        <Route path="*" element={<Navigate to="/orders" replace />} />
      </Routes>
    </AuthProvider>
  );
}
