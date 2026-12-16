/** V15 : résumé de session pour ouvrir l'application sans réseau. */
import { beforeEach, expect, it } from "vitest";
import { useMemoryLocalStorage } from "@/test/memoryLocalStorage";
import {
  OFFLINE_SESSION_MAX_AGE_MS,
  clearOfflineSession,
  isUnreachableError,
  loadOfflineSession,
  saveOfflineSession,
  tokenSubject,
} from "@/lib/offline-session";

const jwt = (sub: string) =>
  `h.${btoa(JSON.stringify({ sub, exp: 1 })).replace(/=+$/, "").replace(/\+/g, "-").replace(/\//g, "_")}.s`;

const me = {
  user: { id: "u1", email: "prof@demo.test", must_change_password: false, mfa_enabled: true },
  roles: ["TEACHER"],
  tenant: { id: "t1", slug: "demo", settings: {} },
  profile: { first_name: "Hawa", last_name: "Camara", phone: "+224 000", created_at: "x", updated_at: "y" },
};

let store: Map<string, string>;
beforeEach(() => {
  store = useMemoryLocalStorage();
});

it("lit le sujet d'un jeton et refuse un jeton illisible", () => {
  expect(tokenSubject(jwt("u1"))).toBe("u1");
  expect(tokenSubject("pas-un-jwt")).toBeNull();
  expect(tokenSubject(null)).toBeNull();
});

it("rend le résumé au titulaire du jeton, sans champ superflu", () => {
  saveOfflineSession(me);
  const data = loadOfflineSession(jwt("u1"));
  expect(data?.user).toEqual({ id: "u1", email: "prof@demo.test", must_change_password: false });
  expect(data?.roles).toEqual(["TEACHER"]);
  expect(data?.tenant).toEqual(me.tenant);
  expect(data?.profile).not.toHaveProperty("phone");
  expect(JSON.stringify([...store.values()])).not.toContain("mfa_enabled");
});

it("refuse et efface le résumé d'un autre utilisateur", () => {
  saveOfflineSession(me);
  expect(loadOfflineSession(jwt("u2"))).toBeNull();
  expect(loadOfflineSession(jwt("u1"))).toBeNull(); // effacé au refus précédent
});

it("refuse un résumé plus vieux que la durée maximale de session, ou sans jeton", () => {
  saveOfflineSession(me);
  expect(loadOfflineSession(null)).toBeNull();
  saveOfflineSession(me);
  expect(loadOfflineSession(jwt("u1"), Date.now() + OFFLINE_SESSION_MAX_AGE_MS + 1)).toBeNull();
});

it("n'enregistre rien sans utilisateur et s'efface", () => {
  saveOfflineSession({ roles: [] });
  expect(store.size).toBe(0);
  saveOfflineSession(me);
  clearOfflineSession();
  expect(loadOfflineSession(jwt("u1"))).toBeNull();
});

it("distingue serveur injoignable et refus du serveur", () => {
  expect(isUnreachableError({ request: {} })).toBe(true);
  expect(isUnreachableError({ request: {}, response: { status: 503 } })).toBe(true);
  expect(isUnreachableError({ request: {}, response: { status: 401 } })).toBe(false);
  expect(isUnreachableError({ request: {}, response: { status: 500 } })).toBe(false);
  expect(isUnreachableError(null)).toBe(false);
});
