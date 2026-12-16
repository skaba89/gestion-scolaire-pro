/** V15 : hors connexion, la liste des classes vient du cache de l'appareil. */
import { beforeEach, expect, it } from "vitest";
import {
  acknowledgeRejectedAttendance,
  cacheClassrooms,
  getOfflineClassrooms,
  offlineDb,
  replaceClassroomStudents,
} from "@/lib/offlineDb";

beforeEach(async () => {
  await Promise.all(offlineDb.tables.map((t) => t.clear()));
});

it("propose seulement les classes dont les élèves sont en cache, triées, pour l'établissement courant", async () => {
  await cacheClassrooms("t1", [
    { id: "c1", tenantId: "t1", name: "CM2 A" },
    { id: "c2", tenantId: "t1", name: "CE1 A" },
    { id: "c3", tenantId: "t1", name: "CP1 A" }, // pas d'élèves en cache
  ]);
  await replaceClassroomStudents("t1", "c1", [{ id: "s1", firstName: "Aminata", lastName: "Diallo" }]);
  await replaceClassroomStudents("t1", "c2", [{ id: "s2", firstName: "Sékou", lastName: "Camara" }]);
  await replaceClassroomStudents("t2", "cx", [{ id: "s9", firstName: "Autre", lastName: "École" }]);

  expect(await getOfflineClassrooms("t1")).toEqual([
    { id: "c2", name: "CE1 A" },
    { id: "c1", name: "CM2 A" },
  ]);
});

it("ne reprend pas le nom d'une classe d'un autre établissement", async () => {
  await cacheClassrooms("t2", [{ id: "c1", tenantId: "t2", name: "Classe étrangère" }]);
  await replaceClassroomStudents("t1", "c1", [{ id: "s1", firstName: "A", lastName: "B" }]);
  expect(await getOfflineClassrooms("t1")).toEqual([{ id: "c1", name: "c1" }]);
});

it("renvoie une liste vide sans cache", async () => {
  expect(await getOfflineClassrooms("t1")).toEqual([]);
});

it("retire de l'appareil les présences refusées dont l'enseignant a pris connaissance", async () => {
  const id = await offlineDb.pendingAttendance.add({
    localId: "l1", tenantId: "t1", studentId: "s1", classroomId: "c1", date: "2026-12-16",
    status: "PRESENT", synced: 0, syncStatus: "REJECTED", conflict: true, retries: 0, createdAt: Date.now(),
  } as never);
  await acknowledgeRejectedAttendance([id as number]);
  expect(await offlineDb.pendingAttendance.count()).toBe(0);
});
