/** V15 : démarrage sans réseau avec un résumé de session, et session expirée. */
import type { ReactNode } from "react";
import { act, renderHook, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";

const { mockApiGet, mockApiPost } = vi.hoisted(() => ({ mockApiGet: vi.fn(), mockApiPost: vi.fn() }));
vi.mock("@/api/client", () => ({
  TOKEN_STORAGE_KEY: "schoolflow_access_token",
  apiClient: { get: mockApiGet, post: mockApiPost },
}));

import { AuthProvider, useAuth } from "@/contexts/AuthContext";
import { offlineDb } from "@/lib/offlineDb";
import { saveOfflineSession } from "@/lib/offline-session";
import { KEPT_WORK_OWNER_KEY } from "@/offline/purge";
import { useMemoryLocalStorage } from "@/test/memoryLocalStorage";

const jwt = (sub: string) => `h.${btoa(JSON.stringify({ sub })).replace(/=+$/, "")}.s`;
const me = (id = "user-123") => ({
  user: { id, email: "prof@demo.test" },
  profile: { first_name: "Hawa", last_name: "Camara", created_at: "x", updated_at: "y" },
  roles: ["TEACHER"],
  tenant: { id: "tenant-123", slug: "demo" },
});
const offline = Object.assign(new Error("Network Error"), { request: {} });
const wrapper = ({ children }: { children: ReactNode }) => (
  <MemoryRouter>
    <AuthProvider>{children}</AuthProvider>
  </MemoryRouter>
);

beforeEach(async () => {
  vi.clearAllMocks();
  useMemoryLocalStorage();
  sessionStorage.clear();
  await Promise.all(offlineDb.tables.map((t) => t.clear()));
});

it("sans réseau, reprend le résumé du titulaire du jeton, puis revérifie au retour du réseau", async () => {
  localStorage.setItem("schoolflow_access_token", jwt("user-123"));
  saveOfflineSession(me());
  mockApiGet.mockRejectedValueOnce(offline);

  const { result } = renderHook(() => useAuth(), { wrapper });
  await waitFor(() => expect(result.current.isLoading).toBe(false));
  expect(result.current.user?.id).toBe("user-123");
  expect(result.current.roles).toEqual(["TEACHER"]);
  expect(result.current.tenant?.slug).toBe("demo");

  mockApiGet.mockResolvedValueOnce({ data: me() });
  await act(async () => {
    window.dispatchEvent(new Event("online"));
  });
  await waitFor(() => expect(mockApiGet).toHaveBeenCalledTimes(2));
});

it("sans réseau et sans résumé valide (autre utilisateur), personne n'est connecté", async () => {
  localStorage.setItem("schoolflow_access_token", jwt("someone-else"));
  saveOfflineSession(me());
  mockApiGet.mockRejectedValueOnce(offline);

  const { result } = renderHook(() => useAuth(), { wrapper });
  await waitFor(() => expect(result.current.isLoading).toBe(false));
  expect(result.current.user).toBeNull();
});

it("un refus 401 au démarrage déconnecte, efface le résumé et garde les saisies pour leur auteur", async () => {
  localStorage.setItem("schoolflow_access_token", jwt("user-123"));
  saveOfflineSession(me());
  mockApiGet.mockRejectedValueOnce(Object.assign(new Error("401"), { request: {}, response: { status: 401 } }));

  const { result } = renderHook(() => useAuth(), { wrapper });
  await waitFor(() => expect(result.current.isLoading).toBe(false));
  expect(result.current.user).toBeNull();
  expect(localStorage.getItem("schoolflow:offline-session")).toBeNull();
  expect(localStorage.getItem(KEPT_WORK_OWNER_KEY)).toBe("user-123");
});

it("la déconnexion volontaire ne garde rien", async () => {
  mockApiPost.mockResolvedValue({ data: { access_token: jwt("user-123") } });
  mockApiGet.mockResolvedValue({ data: me() });
  localStorage.setItem(KEPT_WORK_OWNER_KEY, "user-123");
  const { result } = renderHook(() => useAuth(), { wrapper });
  await waitFor(() => expect(result.current.isLoading).toBe(false));
  await act(async () => {
    await result.current.signIn("prof@demo.test", "x");
  });
  expect(localStorage.getItem("schoolflow:offline-session")).not.toBeNull();
  await act(async () => {
    await result.current.signOut();
  });
  expect(localStorage.getItem("schoolflow:offline-session")).toBeNull();
  expect(localStorage.getItem(KEPT_WORK_OWNER_KEY)).toBeNull();
});
