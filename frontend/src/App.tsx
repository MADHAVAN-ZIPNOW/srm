import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { Layout } from "./components/Layout";
import { AuthProvider, useAuth } from "./hooks/useAuth";
import { Dashboard } from "./pages/Dashboard";
import { Devices } from "./pages/Devices";
import { LiveViewer } from "./pages/LiveViewer";
import { Login } from "./pages/Login";
import { Recordings } from "./pages/Recordings";
import { Security } from "./pages/Security";
import { Sessions } from "./pages/Sessions";
import { Settings } from "./pages/Settings";

function Pages() {
  const { user, loading } = useAuth();
  if (loading) return <p className="p-8 text-slate-500">Loading…</p>;
  if (!user) return <Login />;
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="devices" element={<Devices />} />
        <Route path="live/:deviceId" element={<LiveViewer />} />
        <Route path="sessions" element={<Sessions />} />
        <Route path="recordings" element={<Recordings />} />
        <Route path="settings" element={<Settings />} />
        <Route path="security" element={<Security />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Pages />
      </AuthProvider>
    </BrowserRouter>
  );
}
