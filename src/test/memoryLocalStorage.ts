import { vi } from "vitest";

/** vitest.setup.ts remplace localStorage par des vi.fn() sans mémoire ; les
 * tests qui vérifient ce qui est réellement gardé sur l'appareil branchent
 * ce stockage en mémoire sur ces mêmes fonctions. */
export function useMemoryLocalStorage(): Map<string, string> {
  const store = new Map<string, string>();
  vi.mocked(localStorage.getItem).mockImplementation((k: string) => store.get(k) ?? null);
  vi.mocked(localStorage.setItem).mockImplementation((k: string, v: string) => void store.set(k, String(v)));
  vi.mocked(localStorage.removeItem).mockImplementation((k: string) => void store.delete(k));
  vi.mocked(localStorage.clear).mockImplementation(() => store.clear());
  return store;
}
