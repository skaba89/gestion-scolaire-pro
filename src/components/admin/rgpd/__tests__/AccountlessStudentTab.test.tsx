/** Anonymisation d'un élève sans compte : rien ne part sans origine, motif et matricule exact. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AccountlessStudentTab } from "../AccountlessStudentTab";

const get = vi.fn();
const post = vi.fn();
vi.mock("@/api/client", () => ({
  apiClient: { get: (...a: unknown[]) => get(...a), post: (...a: unknown[]) => post(...a) },
}));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

const student = { id: "s1", registration_number: "MAT-7", first_name: "Awa", last_name: "Camara", class_name: "6e A" };

function mockPreview(overrides = {}) {
  get.mockImplementation((url: string) => Promise.resolve({
    data: url === "/rgpd/students/" ? [student] : {
      student, can_anonymize: true, blocking_reason: null,
      erased: { photo: true, badges: 0 }, kept: { invoices: 2 }, manual_review: { incidents: 1, payments: 0 },
      ...overrides,
    },
  }));
}

async function openPreview() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AccountlessStudentTab />
    </QueryClientProvider>,
  );
  fireEvent.change(screen.getByLabelText("rgpd.accountless.searchLabel"), { target: { value: "camara" } });
  fireEvent.click(screen.getByRole("button", { name: "rgpd.search" }));
  fireEvent.click(await screen.findByRole("button", { name: "rgpd.accountless.examine" }));
  await screen.findByRole("region", { name: "rgpd.accountless.previewTitle" });
}

describe("AccountlessStudentTab", () => {
  beforeEach(() => {
    get.mockReset();
    post.mockReset();
  });

  it("montre ce qui est effacé, conservé et à vérifier", async () => {
    mockPreview();
    await openPreview();
    expect(screen.getByText("rgpd.accountless.erased.photo")).toBeInTheDocument();
    expect(screen.queryByText(/erased\.badges/)).not.toBeInTheDocument();
    expect(screen.getByText("rgpd.accountless.kept.invoices : 2")).toBeInTheDocument();
    expect(screen.getByText("rgpd.accountless.manual.incidents : 1")).toBeInTheDocument();
    expect(screen.queryByText(/manual\.payments/)).not.toBeInTheDocument();
  });

  it("n'active la confirmation qu'avec l'origine, le motif et le matricule exact", async () => {
    mockPreview();
    post.mockResolvedValue({ data: { files_to_check: 0 } });
    await openPreview();
    const confirm = screen.getByRole("button", { name: "rgpd.confirmAnonymizeBtn" });
    expect(confirm).toBeDisabled();
    fireEvent.change(screen.getByLabelText("rgpd.accountless.originLabel"), { target: { value: "LEGAL_GUARDIAN" } });
    fireEvent.change(screen.getByLabelText("rgpd.anonymizeReason"), { target: { value: "Demande écrite" } });
    fireEvent.change(screen.getByLabelText("rgpd.accountless.confirmLabel"), { target: { value: "MAT-8" } });
    expect(confirm).toBeDisabled();
    fireEvent.change(screen.getByLabelText("rgpd.accountless.confirmLabel"), { target: { value: "MAT-7" } });
    expect(confirm).toBeEnabled();
    fireEvent.click(confirm);
    await waitFor(() => expect(post).toHaveBeenCalledWith("/rgpd/students/s1/anonymize/", {
      reason: "Demande écrite", request_origin: "LEGAL_GUARDIAN", registration_number: "MAT-7",
    }));
    await waitFor(() => expect(screen.queryByRole("region")).not.toBeInTheDocument());
  });

  it("affiche le motif de refus sans proposer l'action", async () => {
    mockPreview({ can_anonymize: false, blocking_reason: "Cet élève a un solde impayé" });
    await openPreview();
    expect(screen.getByRole("alert")).toHaveTextContent("Cet élève a un solde impayé");
    expect(screen.queryByRole("button", { name: "rgpd.confirmAnonymizeBtn" })).not.toBeInTheDocument();
  });

  it("signale une panne de recherche au lieu d'une liste vide", async () => {
    get.mockRejectedValue(new Error("réseau"));
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <AccountlessStudentTab />
      </QueryClientProvider>,
    );
    fireEvent.change(screen.getByLabelText("rgpd.accountless.searchLabel"), { target: { value: "camara" } });
    fireEvent.click(screen.getByRole("button", { name: "rgpd.search" }));
    await waitFor(() => expect(get).toHaveBeenCalled());
    await waitFor(() => expect(screen.getAllByRole("button").length).toBeGreaterThan(1));
    expect(screen.queryByText("rgpd.accountless.noResult")).not.toBeInTheDocument();
  });
});
