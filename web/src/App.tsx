import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { BrowserRouter, Link, Route, Routes } from "react-router-dom";

import { Card } from "./components/Card";
import { EmptyState } from "./components/EmptyState";
import { Shell } from "./components/Shell";
import { SettingsProvider } from "./lib/settings";
import { ComponentsPage } from "./pages/Components";
import { CreditCardsPage } from "./pages/CreditCards";
import { InvestmentsPage } from "./pages/Investments";
import { NetWorthPage } from "./pages/NetWorth";
import { OpsPage } from "./pages/Ops";
import { ProjectionPage } from "./pages/Projection";
import { TaxesPage } from "./pages/Taxes";

const NotFoundPage = () => (
  <Card title="Not Found">
    <EmptyState caption="No page here.">
      <Link to="/" className="axis-action axis-hit">
        Net Worth ↗
      </Link>
    </EmptyState>
  </Card>
);

export function App() {
  const [client] = useState(
    () => new QueryClient({ defaultOptions: { queries: { staleTime: 15_000, retry: 1 } } }),
  );
  return (
    <QueryClientProvider client={client}>
      <SettingsProvider>
        <BrowserRouter>
          <Routes>
            <Route element={<Shell />}>
              <Route index element={<NetWorthPage />} />
              <Route path="projection" element={<ProjectionPage />} />
              <Route path="investments" element={<InvestmentsPage />} />
              <Route path="taxes" element={<TaxesPage />} />
              <Route path="credit-cards" element={<CreditCardsPage />} />
              <Route path="ops" element={<OpsPage />} />
              <Route path="components" element={<ComponentsPage />} />
              <Route path="*" element={<NotFoundPage />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </SettingsProvider>
    </QueryClientProvider>
  );
}
