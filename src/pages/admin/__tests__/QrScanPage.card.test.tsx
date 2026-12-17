import "@/i18n/config";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

const { get, post, toastError, toastSuccess } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  toastError: vi.fn(),
  toastSuccess: vi.fn(),
}));

vi.mock("@/api/client", () => ({ apiClient: { get, post } }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { id: "tenant-1" } }) }));
vi.mock("@/hooks/useStudentLabel", () => ({ useStudentLabel: () => ({ studentLabel: "élève" }) }));
vi.mock("@/hooks/useTenantNavigate", () => ({ useTenantNavigate: () => vi.fn() }));
vi.mock("sonner", () => ({ toast: { success: toastSuccess, error: toastError } }));
// Le vrai scanner ouvre la caméra : on le remplace par un bouton qui « scanne » un code.
vi.mock("@/components/badges/QRScanner", () => ({
  default: ({ onScan }: { onScan: (v: string) => void }) => (
    <>
      <button onClick={() => onScan("SF-CARTE-1")}>scan-carte</button>
      <button onClick={() => onScan("INCONNU")}>scan-inconnu</button>
    </>
  ),
}));

import QrScanPage from "../QrScanPage";

beforeEach(() => {
  vi.clearAllMocks();
  get.mockImplementation((url: string, cfg?: { params?: Record<string, string> }) => {
    if (url === "/school-life/check-ins/badges/") {
      return Promise.resolve({
        data: cfg?.params?.qr_code_data === "SF-CARTE-1"
          ? { student_id: "stu-1", first_name: "Aïssatou", last_name: "Diallo", registration_number: "M-1" }
          : null,
      });
    }
    if (url === "/students/") return Promise.resolve({ data: [] });
    return Promise.reject(new Error(`unexpected GET ${url}`));
  });
  post.mockResolvedValue({ data: {} });
});

it("pointe l'élève quand le QR scanné est le code d'une carte imprimée", async () => {
  render(<QrScanPage />);
  fireEvent.click(screen.getByText("scan-carte"));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/school-life/check-ins/", {
    student_id: "stu-1", source: "QR_SCAN", direction: "IN",
  }));
  expect(get).toHaveBeenCalledWith("/school-life/check-ins/badges/", { params: { qr_code_data: "SF-CARTE-1" } });
  expect(toastSuccess).toHaveBeenCalled();
  expect(toastError).not.toHaveBeenCalled();
  expect(await screen.findByText("Aïssatou Diallo")).toBeInTheDocument();
});

it("signale un code inconnu sans enregistrer de pointage", async () => {
  render(<QrScanPage />);
  fireEvent.click(screen.getByText("scan-inconnu"));
  await waitFor(() => expect(toastError).toHaveBeenCalled());
  expect(post).not.toHaveBeenCalled();
});
