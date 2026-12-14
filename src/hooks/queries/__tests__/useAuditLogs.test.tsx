import type { ReactNode } from "react";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { expect, it, vi } from "vitest";

const get = vi.hoisted(() => vi.fn());
vi.mock("@/api/client", () => ({ apiClient: { get } }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ currentTenant: { id: "t1" } }) }));

import { useAuditLogs } from "../useAuditLogs";

const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>
);

it("envoie les filtres sous les noms attendus par le serveur et garde l'auteur, le type et le total", async () => {
  get.mockResolvedValue({
    data: [{ id: "1", action: "CREATE_PARENT", resource_type: "PARENT", resource_id: "p1", details: { a: 1, session_id: "s" }, user_name: "Awa Bah" }],
    headers: { "x-total-count": "42" },
  });
  const { result } = renderHook(
    () => useAuditLogs({ action: "CREATE", table: "PARENT", searchQuery: "awa", startDate: "2026-12-01", endDate: "2026-12-31" }),
    { wrapper },
  );
  await waitFor(() => expect(result.current.isSuccess).toBe(true));

  expect(get).toHaveBeenCalledWith("/audit/", {
    params: {
      page: 1, page_size: 20, action_prefix: "CREATE", resource_type: "PARENT", search: "awa",
      start_date: new Date("2026-12-01T00:00:00").toISOString(),
      end_date: new Date("2026-12-31T23:59:59.999").toISOString(),
    },
  });
  expect(result.current.data?.totalCount).toBe(42);
  const log = result.current.data?.logs[0];
  expect(log).toMatchObject({ user_name: "Awa Bah", entity_type: "PARENT" });
  expect(log?.new_values).toEqual({ a: 1 });
});
