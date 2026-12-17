import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { expect, it, vi } from "vitest";

/**
 * Tableau de bord de décision, onglet financier (FINAL99 phase 5, P522) :
 * il affichait des valeurs inventées (« +12.5% vs an dernier », « 14.2k € »
 * de bourses, « 12 bénéficiaires actifs ») et des montants en euros alors
 * que l'établissement facture en GNF. Seuls les montants de l'API restent.
 */

vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { id: "tenant-1" } }) }));
vi.mock("@/hooks/useCurrency", () => ({
  useCurrency: () => ({ formatCurrency: (n: number) => `${n} GNF`, formatCurrencyCompact: (n: number) => `${n} GNF` }),
}));
// t renvoie le texte par défaut fourni par le composant : c'est là que se trouvaient les chiffres inventés.
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string, fallback?: unknown) => (typeof fallback === "string" ? fallback : key) }),
}));
vi.mock("@/hooks/useStudentLabel", () => ({
  useStudentLabel: () => ({ studentsLabel: "élèves", studentLabel: "élève", StudentsLabel: "Élèves" }),
}));
vi.mock("@/hooks/useTerminology", () => ({
  useTerminology: () => ({ termLabel: "trimestre", levelLabel: "niveau", isUniversity: false }),
}));
vi.mock("@/queries/dashboardKPIs", () => ({
  financialKPIs: {
    revenueTrend: async () => [],
    revenue: async () => ({ totalRevenue: 1500000, paidRevenue: 950000, pendingRevenue: 550000, collectionRate: 63.3 }),
  },
  academicKPIs: { successRateByClass: async () => [], overallSuccessRate: async () => ({}) },
  operationalKPIs: { studentAttendanceRate: async () => ({}) },
}));
vi.mock("@/queries/analytics", () => ({
  analyticsQueries: { studentsAtRisk: () => ({ queryKey: ["at-risk"], queryFn: async () => [] }) },
}));

import DecisionDashboard from "../DecisionDashboard";

it("l'onglet financier n'affiche que les montants calculés par l'API", async () => {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={queryClient}><DecisionDashboard /></QueryClientProvider>);

  const financialTab = screen.getByRole("tab", { name: /Analyse Financière/ });
  fireEvent.mouseDown(financialTab);
  fireEvent.click(financialTab);

  expect(await screen.findAllByText("550000 GNF")).not.toHaveLength(0); // reste à payer réel
  const text = document.body.textContent ?? "";
  expect(text).not.toContain("14.2k");
  expect(text).not.toContain("+12.5%");
  expect(text).not.toContain("12 bénéficiaires");
  expect(text).not.toContain("€");
});
