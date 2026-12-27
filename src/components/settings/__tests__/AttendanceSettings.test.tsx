import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AttendanceSettings from "../AttendanceSettings";

const patch = vi.hoisted(() => vi.fn());
const tenant = vi.hoisted(() => ({ id: "t1", settings: { lateThresholdMinutes: 20, autre: "conservé" } }));
vi.mock("@/api/client", () => ({ apiClient: { patch } }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant }) }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (k: string) => k }) }));

describe("AttendanceSettings — absence automatique", () => {
  beforeEach(() => { patch.mockReset().mockResolvedValue({}); });

  it("est désactivée par défaut et s'enregistre sans toucher aux autres réglages", async () => {
    const user = userEvent.setup();
    render(<AttendanceSettings />);
    const option = screen.getByRole("switch", { name: "badges.scanSettings.autoAbsence" });
    expect(option).not.toBeChecked();
    await user.click(option);
    await user.click(screen.getByRole("button", { name: /Enregistrer/ }));
    await waitFor(() => expect(patch).toHaveBeenCalledWith("/tenants/t1/", {
      settings: expect.objectContaining({ autoAbsenceFromBadge: true, lateThresholdMinutes: 20, autre: "conservé" }),
    }));
  });
});
