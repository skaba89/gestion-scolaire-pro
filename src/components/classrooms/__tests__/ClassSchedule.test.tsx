import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "@/api/client";
import { ClassSchedule } from "../ClassSchedule";

vi.mock("@/api/client", () => ({ apiClient: { get: vi.fn() } }));

const show = () => render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <ClassSchedule tenantId="t1" classId="c1" />
    </QueryClientProvider>,
);
const slot = (id: string, day: number, name: string) => ({
    id, day_of_week: day, start_time: "08:00", end_time: "10:00", subject: { name },
    teacher: { first_name: "Awa", last_name: "Bah" }, room: { name: "Salle 2" },
});

describe("ClassSchedule", () => {
    beforeEach(() => vi.clearAllMocks());

    it("range les créneaux par jour, dimanche en dernier", async () => {
        vi.mocked(apiClient.get).mockResolvedValue({ data: [slot("a", 0, "Sport"), slot("b", 1, "Maths")] });
        show();
        const monday = await screen.findByRole("region", { name: "Lundi" });
        expect(within(monday).getByText("Maths")).toBeInTheDocument();
        expect(within(monday).getByText("Awa Bah")).toBeInTheDocument();
        expect(screen.getAllByRole("heading").map((h) => h.textContent)).toEqual(["Lundi", "Dimanche"]);
        expect(apiClient.get).toHaveBeenCalledWith("/schedule/", { params: { class_id: "c1" } });
    });

    it("distingue une erreur d'un emploi du temps vide", async () => {
        vi.mocked(apiClient.get).mockRejectedValueOnce(new Error("500")).mockResolvedValueOnce({ data: [] });
        show();
        expect(await screen.findByRole("alert")).toBeInTheDocument();
        await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
        expect(await screen.findByText("Aucun créneau pour cette classe")).toBeInTheDocument();
    });
});
