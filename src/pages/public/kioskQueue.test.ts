import { beforeEach, describe, expect, it, vi } from "vitest";

import { offlineDb } from "@/offline/db";
import { getQueuedActions, type HttpClient } from "@/offline/outbox";
import { clearRefusedScans, getRefusedScans, kioskOldestPending, recordKioskScan, syncKioskScans } from "./kioskQueue";

function networkError() {
  return { request: {}, response: undefined, message: "Network Error" };
}

function client(post: ReturnType<typeof vi.fn>): HttpClient {
  return {
    post: post as HttpClient["post"],
    patch: vi.fn() as HttpClient["patch"],
    put: vi.fn() as HttpClient["put"],
  };
}

beforeEach(async () => {
  await offlineDb.offline_actions.clear();
  // Le localStorage de vitest.setup.ts est factice : il en faut un qui conserve vraiment.
  const store = new Map<string, string>();
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => { store.set(k, v); },
      removeItem: (k: string) => { store.delete(k); },
    },
  });
});

describe("file hors ligne du kiosque", () => {
  it("conserve un scan sans réseau puis renvoie la même clé au retour en ligne", async () => {
    const post = vi.fn().mockRejectedValueOnce(networkError());
    const offline = await recordKioskScan("ecole", "device-token", "MAT-1", "IN", client(post));

    expect(offline.status).toBe("PENDING");
    expect(offline.pending).toBe(1);
    const firstKey = post.mock.calls[0][2].headers["X-Idempotency-Key"];
    expect(post.mock.calls[0][2].headers["X-Kiosk-Token"]).toBe("device-token");

    post.mockResolvedValueOnce({ data: { student_first_name: "Aïcha", student_last_name: "Camara" } });
    expect(await syncKioskScans("ecole", "device-token", client(post))).toBe(0);
    expect(post.mock.calls[1][2].headers["X-Idempotency-Key"]).toBe(firstKey);
    expect((await getQueuedActions())[0].status).toBe("SYNCED");
  });

  it("restitue l'accusé serveur à l'écran", async () => {
    const receipt = {
      student_first_name: "Aïcha",
      student_last_name: "Camara",
      direction: "IN" as const,
      attendance_marked: true,
      course_name: "Mathématiques",
    };
    const post = vi.fn().mockResolvedValue({ data: receipt });
    const result = await recordKioskScan("ecole-a", "token-a", "MAT-1", "IN", client(post));

    expect(result.status).toBe("SYNCED");
    expect(result.data).toEqual(receipt);
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("n'envoie jamais la file d'une autre école", async () => {
    const post = vi.fn().mockRejectedValueOnce(networkError());
    await recordKioskScan("ecole-a", "token-a", "MAT-1", "IN", client(post));
    post.mockClear();
    post.mockResolvedValue({ data: {} });

    expect(await syncKioskScans("ecole-b", "token-b", client(post))).toBe(0);
    expect(post).not.toHaveBeenCalled();
    const rows = await getQueuedActions();
    expect(rows).toHaveLength(1);
    expect(rows[0].tenantId).toBe("kiosk:ecole-a");
    expect(rows[0].status).toBe("PENDING");
  });
});

describe("scans différés (P15-L7)", () => {
  it.each([429, 502, 503, 504])("conserve le scan quand le serveur répond %i", async (status) => {
    const post = vi.fn().mockRejectedValueOnce({ request: {}, response: { status } });
    expect((await recordKioskScan("ecole", "jeton", "SF-1", "IN", client(post))).status).toBe("PENDING");
    expect(await kioskOldestPending("ecole")).not.toBeNull();
    post.mockResolvedValueOnce({ data: {} });
    expect(await syncKioskScans("ecole", "jeton", client(post))).toBe(0);
    expect(getRefusedScans("ecole")).toBeNull();
  });

  it("garde la trace des scans différés refusés, même après la purge de la file", async () => {
    const post = vi.fn().mockRejectedValueOnce(networkError()).mockRejectedValueOnce(networkError());
    await recordKioskScan("ecole", "jeton", "SF-1", "IN", client(post));
    await recordKioskScan("ecole", "jeton", "SF-2", "IN", client(post));
    post.mockRejectedValue({ request: {}, response: { status: 422 } });
    await syncKioskScans("ecole", "jeton", client(post));
    await offlineDb.offline_actions.clear();
    expect(getRefusedScans("ecole")?.count).toBe(2);
    expect(getRefusedScans("autre")).toBeNull();
    clearRefusedScans("ecole");
    expect(getRefusedScans("ecole")).toBeNull();
  });

  it("ne compte pas le refus du scan en cours, déjà affiché", async () => {
    const post = vi.fn().mockRejectedValue({ request: {}, response: { status: 404 } });
    const result = await recordKioskScan("ecole", "jeton", "SF-X", "IN", client(post));
    expect([result.status, result.httpStatus]).toEqual(["REJECTED", 404]);
    expect(getRefusedScans("ecole")).toBeNull();
  });
});
