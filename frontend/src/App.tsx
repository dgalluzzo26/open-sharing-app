import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./components/layout/AppShell";
import { ConnectionPage } from "./pages/ConnectionPage";
import { DownloadQueuePage } from "./pages/DownloadQueuePage";
import { ShareExplorerPage } from "./pages/ShareExplorerPage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 15_000,
    },
  },
});

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route element={<AppShell />}>
            <Route path="/" element={<ShareExplorerPage />} />
            <Route path="/downloads" element={<DownloadQueuePage />} />
            <Route path="/connection" element={<ConnectionPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
