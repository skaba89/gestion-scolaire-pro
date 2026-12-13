import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ScheduleFormDialog } from "../ScheduleFormDialog";

// Sélecteurs natifs : Radix Select ne s'ouvre pas en jsdom.
vi.mock("@/components/ui/select", () => ({
  Select: ({ value, onValueChange, children }: { value: string; onValueChange: (v: string) => void; children: React.ReactNode }) => (
    <select value={value} onChange={(e) => onValueChange(e.target.value)}><option value="" />{children}</select>
  ),
  SelectTrigger: () => null,
  SelectValue: () => null,
  SelectContent: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  SelectItem: ({ value, children }: { value: string; children: React.ReactNode }) => <option value={value}>{children}</option>,
}));

it("n'envoie qu'un créneau complet, sans salle vide", () => {
  const onSubmit = vi.fn();
  render(
    <ScheduleFormDialog
      open onOpenChange={vi.fn()} onSubmit={onSubmit} isPending={false}
      subjects={[{ id: "s1", name: "Maths" }]} rooms={[]} days={[{ value: 1, label: "Lundi" }]}
      timeSlots={["07:00", "08:00", "09:00"]}
    />,
  );
  const submit = screen.getByRole("button", { name: "Ajouter au planning" });
  expect(submit).toBeDisabled(); // aucune matière

  const [subject, , , , end] = screen.getAllByRole("combobox");
  fireEvent.change(subject, { target: { value: "s1" } });
  fireEvent.change(end, { target: { value: "07:00" } });
  expect(submit).toBeDisabled(); // finit avant de commencer

  fireEvent.change(end, { target: { value: "09:00" } });
  fireEvent.click(submit);
  expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ subject_id: "s1", room_id: null }));
});
