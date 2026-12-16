/** V15 : un enseignant doit voir que sa présence hors connexion a été refusée. */
import { beforeEach, expect, it } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { OfflineConflictNotice } from "../OfflineConflictNotice";
import { offlineDb, replaceClassroomStudents } from "@/lib/offlineDb";

const rejected = (tenantId: string, studentId: string, syncStatus = "REJECTED") =>
  offlineDb.pendingAttendance.add({
    localId: `l-${tenantId}-${studentId}`, tenantId, studentId, classroomId: "c1", date: "2026-12-16",
    status: "PRESENT", synced: 0, syncStatus, conflict: syncStatus === "REJECTED", retries: 0, createdAt: Date.now(),
  } as never);

beforeEach(async () => {
  await Promise.all(offlineDb.tables.map((t) => t.clear()));
});

it("n'affiche rien sans présence refusée", async () => {
  await rejected("t1", "s1", "SYNCED");
  const { container } = render(<OfflineConflictNotice tenantId="t1" />);
  await act(async () => {
    await new Promise((r) => setTimeout(r, 50));
  });
  expect(container).toBeEmptyDOMElement();
});

it("liste les élèves refusés de l'établissement courant et disparaît après confirmation", async () => {
  await replaceClassroomStudents("t1", "c1", [{ id: "s1", firstName: "Aminata", lastName: "Diallo" }]);
  await rejected("t1", "s1");
  await rejected("t2", "s9"); // autre établissement : jamais affiché

  render(<OfflineConflictNotice tenantId="t1" />);
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("Diallo Aminata — 2026-12-16");
  expect(alert).not.toHaveTextContent("s9");

  await userEvent.click(screen.getByRole("button"));
  await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  expect(await offlineDb.pendingAttendance.where("tenantId").equals("t1").count()).toBe(0);
  expect(await offlineDb.pendingAttendance.where("tenantId").equals("t2").count()).toBe(1);
});
