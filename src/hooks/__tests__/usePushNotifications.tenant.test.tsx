import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const { get, tenantRef } = vi.hoisted(() => ({
  get: vi.fn(),
  tenantRef: { current: null as null | { id: string } },
}));
vi.mock("@/api/client", () => ({ apiClient: { get, post: vi.fn(), put: vi.fn(), delete: vi.fn() } }));
vi.mock("@/contexts/AuthContext", () => ({ useAuth: () => ({ user: { id: "u1" } }) }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: tenantRef.current }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { usePushNotifications } from "../usePushNotifications";

beforeEach(() => {
  get.mockReset();
  get.mockResolvedValue({ data: [] });
  // Navigateur compatible avec les notifications push.
  vi.stubGlobal("Notification", { permission: "default" });
  vi.stubGlobal("PushManager", function PushManager() {});
  Object.defineProperty(navigator, "serviceWorker", { value: {}, configurable: true });
});
afterEach(() => vi.unstubAllGlobals());

it("ne demande pas les abonnements sans établissement actif (compte plateforme : 400 évité)", async () => {
  tenantRef.current = null;
  renderHook(() => usePushNotifications());
  await new Promise((r) => setTimeout(r, 50));
  expect(get).not.toHaveBeenCalledWith("/notifications/subscriptions/");
});

it("demande les abonnements dans un établissement", async () => {
  tenantRef.current = { id: "t1" };
  renderHook(() => usePushNotifications());
  await waitFor(() => expect(get).toHaveBeenCalledWith("/notifications/subscriptions/"));
});
