/**
 * Politique de confidentialité (V28, 2026-12-17) : ne décrire que les protections réellement en
 * place. Le code ne contient aucun chiffrement applicatif (pas d'AES, `employee.bank_iban` en
 * clair) et aucun modèle de données « santé » : la page ne doit plus l'affirmer.
 */
import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import Privacy from "../Privacy";

function pageText(): string {
  const { container } = render(<MemoryRouter><Privacy /></MemoryRouter>);
  return container.textContent ?? "";
}

describe("Privacy — affirmations vérifiables uniquement", () => {
  it("n'affirme plus de chiffrement AES-256 ni de données de santé chiffrées", () => {
    const text = pageText();
    expect(text).not.toMatch(/AES/i);
    expect(text).not.toMatch(/santé/i);
    expect(text).not.toMatch(/IBAN/i);
    expect(text).not.toMatch(/conformes au RGPD/i);
  });

  it("décrit le chiffrement en transit, les sauvegardes chiffrées et le cloisonnement par établissement", () => {
    const text = pageText();
    expect(text).toMatch(/HTTPS \/ TLS/);
    expect(text).toMatch(/sauvegarde[^.]*chiffrées/i);
    expect(text).toMatch(/Row-Level Security/);
    expect(text).toMatch(/pas l'objet d'un chiffrement supplémentaire/);
  });
});
