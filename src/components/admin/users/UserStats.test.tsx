import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import "@/i18n/config";
import { UserStats } from "./UserStats";

vi.mock("@/hooks/useStudentLabel", () => ({ useStudentLabel: () => ({ StudentLabel: "Élève" }) }));

it("affiche les totaux du serveur, secrétaire compris, et filtre au clic", () => {
  const setRoleFilter = vi.fn();
  const { rerender } = render(
    <UserStats roleCounts={{ TEACHER: 42, SECRETARY: 1 }} roleFilter="all" setRoleFilter={setRoleFilter} />,
  );
  expect(screen.getByRole("button", { name: /Enseignant/ })).toHaveTextContent("42");
  expect(screen.getByRole("button", { name: /Directeur/ })).toHaveTextContent("0");
  fireEvent.click(screen.getByRole("button", { name: /Secrétaire/ }));
  expect(setRoleFilter).toHaveBeenCalledWith("SECRETARY");

  rerender(<UserStats roleFilter="SECRETARY" setRoleFilter={setRoleFilter} />);
  const active = screen.getByRole("button", { name: /Secrétaire/ });
  expect(active).toHaveAttribute("aria-pressed", "true");
  expect(active).toHaveTextContent("–"); // pas encore chargé : jamais un faux zéro
  fireEvent.click(active);
  expect(setRoleFilter).toHaveBeenLastCalledWith("all");
});
