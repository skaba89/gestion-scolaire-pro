import { describe, expect, it } from "vitest";
import { ownTenantPath } from "./tenant-path";

/**
 * Frontière de navigation entre deux établissements.
 * Tests purs : aucune session réelle, aucun changement des gardes d'accès.
 */
describe("ownTenantPath — isolation des URL", () => {
  it("redirige un administrateur témoin vers son propre établissement", () => {
    expect(ownTenantPath("/uls/admin/students", "uls", "temoin-e2e", false))
      .toBe("/temoin-e2e/admin/students");
  });

  it("préserve le chemin métier sans conserver l'identité de l'autre établissement", () => {
    expect(ownTenantPath("/ecole-a/admin/finances", "ecole-a", "ecole-b", false))
      .toBe("/ecole-b/admin/finances");
  });

  it("n'intervient jamais sur l'URL de son propre établissement", () => {
    expect(ownTenantPath("/ecole-b/admin/students", "ecole-b", "ecole-b", false))
      .toBeNull();
  });

  it("autorise le SUPER_ADMIN à consulter une autre école", () => {
    expect(ownTenantPath("/ecole-a/admin/students", "ecole-a", "ecole-b", true))
      .toBeNull();
  });

  it("échoue fermé lorsque le tenant utilisateur est inconnu", () => {
    expect(ownTenantPath("/ecole-a/admin/students", "ecole-a", null, false))
      .toBeNull();
    expect(ownTenantPath("/ecole-a/admin/students", undefined, "ecole-b", false))
      .toBeNull();
  });

  it("ignore les URL ne correspondant pas au slug demandé", () => {
    expect(ownTenantPath("/autre-ecole/admin/students", "ecole-a", "ecole-b", false))
      .toBeNull();
  });

  it("refuse les préfixes similaires qui ne sont pas un segment complet", () => {
    expect(ownTenantPath("/ecole-aa/admin/students", "ecole-a", "ecole-b", false))
      .toBeNull();
    expect(ownTenantPath("/ecole-a-copie/admin/students", "ecole-a", "ecole-b", false))
      .toBeNull();
  });

  it("redirige aussi la racine exacte de l'établissement étranger", () => {
    expect(ownTenantPath("/ecole-a", "ecole-a", "ecole-b", false))
      .toBe("/ecole-b");
    expect(ownTenantPath("/ecole-a/", "ecole-a", "ecole-b", false))
      .toBe("/ecole-b/");
  });

  it("préserve les sous-routes et segments d'URL encodés", () => {
    expect(ownTenantPath("/ecole-a/admin/students/abc%20xyz", "ecole-a", "ecole-b", false))
      .toBe("/ecole-b/admin/students/abc%20xyz");
  });
});
