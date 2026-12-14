import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { AxiosError, AxiosHeaders } from "axios";

import i18n from "@/i18n/config";
import { SecurityAlerts } from "./SecurityAlerts";

const useAuditLogs = vi.fn();
vi.mock("@/hooks/queries/useAuditLogs", () => ({ useAuditLogs: () => useAuditLogs() }));

const auth = vi.hoisted(() => ({ roles: ["TENANT_ADMIN"] }));
vi.mock("@/contexts/AuthContext", () => ({ useAuth: () => auth }));

function httpError(status: number) {
  const config = { headers: new AxiosHeaders() };
  return new AxiosError("x", undefined, config, undefined, { status, statusText: "", data: {}, headers: {}, config });
}

describe("SecurityAlerts", () => {
  it.each(["SECRETARY", "ACCOUNTANT", "STAFF"])("ne demande pas le journal pour %s", (role) => {
    auth.roles = [role];
    const { container } = render(<SecurityAlerts />);
    expect(container).toBeEmptyDOMElement();
    expect(useAuditLogs).not.toHaveBeenCalled();
    auth.roles = ["TENANT_ADMIN"];
  });

  it("n'affiche rien à un rôle qui n'a pas accès au journal", () => {
    useAuditLogs.mockReturnValue({ isLoading: false, isError: true, error: httpError(403), refetch: vi.fn() });
    const { container } = render(<SecurityAlerts />);
    expect(container).toBeEmptyDOMElement();
  });

  it("signale une panne au lieu d'annoncer « aucune menace »", () => {
    useAuditLogs.mockReturnValue({ isLoading: false, isError: true, error: httpError(503), refetch: vi.fn() });
    render(<SecurityAlerts />);
    expect(screen.getByRole("alert")).toHaveTextContent(i18n.t("dashboard.analyticsUnavailable.title"));
  });
});
