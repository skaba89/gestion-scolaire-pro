/**
 * Nom de l'année scolaire créée avec un nouvel établissement.
 * Miroir de backend/app/api/v1/endpoints/core/tenants.py (create-with-admin) :
 * à partir d'août, l'année commence cette année ; sinon l'année précédente.
 * Le résumé affichait auparavant « 2025-2026 » en dur (V27, scénario 1).
 */
export function defaultAcademicYearName(now: Date = new Date()): string {
  const start = now.getMonth() + 1 >= 8 ? now.getFullYear() : now.getFullYear() - 1;
  return `${start}-${start + 1}`;
}
