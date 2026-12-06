import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { AppShell } from "./components/AppShell";
import { NexusLogo } from "./components/NexusLogo";
import { AuthProvider, useAuth } from "./hooks/useAuth";
import { AssistantPage } from "./pages/AssistantPage";
import { DependencyGraphPage } from "./pages/DependencyGraphPage";
import { HistoryKnowledgePage } from "./pages/HistoryKnowledgePage";
import { IncidentsPage } from "./pages/IncidentsPage";
import { LoginPage } from "./pages/LoginPage";
import { LogsTracesPage } from "./pages/LogsTracesPage";
import { MonitoringPage } from "./pages/MonitoringPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ServicesPage } from "./pages/ServicesPage";

function AppRoutes() {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen bg-canvas text-slate-400 flex flex-col items-center justify-center gap-3 text-xs">
        <NexusLogo size="md" showWordmark={false} />
        <span>Loading workspace...</span>
      </div>
    );
  }

  if (!user) {
    return (
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    );
  }

  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route path="/" element={<OverviewPage />} />
        <Route path="/incidents" element={<IncidentsPage />} />
        <Route path="/assistant" element={<AssistantPage />} />
        <Route path="/monitoring" element={<MonitoringPage />} />
        <Route path="/logs" element={<LogsTracesPage />} />
        <Route path="/graph" element={<DependencyGraphPage />} />
        <Route path="/history" element={<HistoryKnowledgePage />} />
        <Route path="/services" element={<ServicesPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </BrowserRouter>
  );
}

export default App;
