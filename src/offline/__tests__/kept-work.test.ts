/** V15 : une session expirée ne doit plus effacer les saisies hors ligne. */
import { beforeEach, expect, it, vi } from "vitest";

vi.mock("@/api/client", () => ({ apiClient: { post: vi.fn(), get: vi.fn() } }));

import { offlineDb } from "@/lib/offlineDb";
import { useMemoryLocalStorage } from "@/test/memoryLocalStorage";
import {
  KEPT_WORK_OWNER_KEY,
  keptOfflineWorkOwner,
  markOfflineWorkKeptFor,
  purgeOfflineReferenceData,
  settleKeptOfflineWork,
} from "@/offline/purge";

const draft = () =>
  offlineDb.pendingAttendance.add({
    localId: crypto.randomUUID(), tenantId: "t1", studentId: "s1", classroomId: "c1", date: "2026-12-16",
    status: "ABSENT", synced: 0, syncStatus: "PENDING", retries: 0, createdAt: Date.now(),
  } as never);

beforeEach(async () => {
  useMemoryLocalStorage();
  await Promise.all(offlineDb.tables.map((t) => t.clear()));
  await offlineDb.cachedStudents.put({ id: "s1", tenantId: "t1", classroomId: "c1", firstName: "A", lastName: "B", cachedAt: 1 });
  await draft();
});

it("efface les données de référence mais garde les saisies en attente", async () => {
  await purgeOfflineReferenceData();
  expect(await offlineDb.cachedStudents.count()).toBe(0);
  expect(await offlineDb.pendingAttendance.count()).toBe(1);
});

it("même utilisateur à la reconnexion : saisies gardées, marque retirée", async () => {
  markOfflineWorkKeptFor("u1");
  expect(await settleKeptOfflineWork("u1")).toBe(0);
  expect(await offlineDb.pendingAttendance.count()).toBe(1);
  expect(keptOfflineWorkOwner()).toBeNull();
});

it("autre utilisateur : saisies effacées et comptées, jamais envoyées sous son nom", async () => {
  markOfflineWorkKeptFor("u1");
  expect(await settleKeptOfflineWork("u2")).toBe(1);
  expect(await offlineDb.pendingAttendance.count()).toBe(0);
  expect(localStorage.getItem(KEPT_WORK_OWNER_KEY)).toBeNull();
});

it("sans saisie gardée, la reconnexion ne touche à rien", async () => {
  expect(await settleKeptOfflineWork("u2")).toBe(0);
  expect(await offlineDb.pendingAttendance.count()).toBe(1);
});
