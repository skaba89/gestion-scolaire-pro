import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, expect, it, vi } from "vitest";

import i18n from "@/i18n/config";
import Departments from "../Departments";

/** Avant : chaque modification d'un département envoyait `head_id: null` et effaçait son chef. */
const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock("@/api/client", () => ({ apiClient: { get, put }, default: { get, put } }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { id: "t1" } }) }));
vi.mock("@/queries/programs", () => ({ usePrograms: () => ({ data: [] }) }));
vi.mock("@/components/departments/DepartmentHeader", () => ({ DepartmentHeader: () => null }));
vi.mock("@/components/departments/DepartmentTable", () => ({
  DepartmentTable: ({ departments, onEdit }: { departments: { id: string }[]; onEdit: (d: unknown) => void }) => (
    <>{departments.map((d) => <button key={d.id} onClick={() => onEdit(d)}>ouvrir</button>)}</>
  ),
}));
// Sélecteur natif : Radix Select ne s'ouvre pas en jsdom.
vi.mock("@/components/ui/select", () => ({
  Select: ({ value, onValueChange, children }: { value: string; onValueChange: (v: string) => void; children: React.ReactNode }) => (
    <select value={value} onChange={(e) => onValueChange(e.target.value)}>{children}</select>
  ),
  SelectTrigger: () => null,
  SelectValue: () => null,
  SelectContent: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  SelectItem: ({ value, children }: { value: string; children: React.ReactNode }) => <option value={value}>{children}</option>,
}));

beforeEach(async () => {
  vi.clearAllMocks();
  await i18n.changeLanguage("fr");
  get.mockImplementation((url: string) => Promise.resolve({
    data: url === "/users/"
      ? { items: [{ id: "u2", first_name: "Awa", last_name: "Bah", email: "a@x.gn" }], total: 1 }
      : [{ id: "d1", tenant_id: "t1", name: "Sciences", code: "SCI", description: null, head_id: "u1" }],
  }));
  put.mockResolvedValue({ data: { tenant_id: "t1" } });
});

async function open() {
  render(<QueryClientProvider client={new QueryClient()}><Departments /></QueryClientProvider>);
  fireEvent.click(await screen.findByText("ouvrir"));
  await screen.findByRole("option", { name: "Awa Bah" });
}

it("garde le chef quand on modifie autre chose", async () => {
  await open();
  expect(screen.getByRole("combobox")).toHaveValue("u1");
  fireEvent.click(screen.getByRole("button", { name: "Modifier" }));
  await waitFor(() => expect(put).toHaveBeenCalled());
  expect(put.mock.calls[0][1]).not.toHaveProperty("head_id");
});

it("désigne un autre chef, ou aucun", async () => {
  await open();
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "u2" } });
  fireEvent.click(screen.getByRole("button", { name: "Modifier" }));
  await waitFor(() => expect(put).toHaveBeenCalledWith("/departments/d1/", expect.objectContaining({ head_id: "u2" })));
});
