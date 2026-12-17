/**
 * InvoiceItemsEditor — lignes sans id (invoiceItemSchema : id facultatif).
 *
 * Les lignes étaient modifiées et supprimées par id : deux lignes
 * enregistrées sans id étaient modifiées (ou supprimées) ensemble. Elles le
 * sont désormais par position.
 */
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { InvoiceItemsEditor, type InvoiceItem } from "../InvoiceItemsEditor";

vi.mock("@/hooks/useCurrency", () => ({ useCurrency: () => ({ formatCurrency: (n: number) => `${n} GNF` }) }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

const withoutIds: InvoiceItem[] = [
  { name: "Scolarité", quantity: 1, unit_price: 1000, total: 1000 },
  { name: "Cantine", quantity: 1, unit_price: 500, total: 500 },
];

describe("InvoiceItemsEditor", () => {
  it("modifie seulement la ligne éditée quand les lignes n'ont pas d'id", () => {
    const onItemsChange = vi.fn();
    render(<InvoiceItemsEditor items={withoutIds} fees={[]} onItemsChange={onItemsChange} />);

    fireEvent.change(screen.getByDisplayValue("Scolarité"), { target: { value: "Inscription" } });

    expect(onItemsChange).toHaveBeenCalledWith([
      { name: "Inscription", quantity: 1, unit_price: 1000, total: 1000 },
      { name: "Cantine", quantity: 1, unit_price: 500, total: 500 },
    ]);
  });

  it("supprime seulement la ligne choisie quand les lignes n'ont pas d'id", () => {
    const onItemsChange = vi.fn();
    render(<InvoiceItemsEditor items={withoutIds} fees={[]} onItemsChange={onItemsChange} />);

    fireEvent.click(screen.getAllByRole("button", { name: "common.delete" })[1]);

    expect(onItemsChange).toHaveBeenCalledWith([
      { name: "Scolarité", quantity: 1, unit_price: 1000, total: 1000 },
    ]);
  });

  it("recalcule le total de la ligne modifiée", () => {
    const onItemsChange = vi.fn();
    render(
      <InvoiceItemsEditor
        items={[{ id: "a", name: "Scolarité", quantity: 1, unit_price: 1000, total: 1000 }]}
        fees={[]}
        onItemsChange={onItemsChange}
      />,
    );

    fireEvent.change(screen.getByDisplayValue("1"), { target: { value: "3" } });

    expect(onItemsChange).toHaveBeenCalledWith([
      { id: "a", name: "Scolarité", quantity: 3, unit_price: 1000, total: 3000 },
    ]);
  });
});
