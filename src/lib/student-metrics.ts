/**
 * Moyenne et assiduité d'un élève : calcul UNIQUE pour tous les écrans du portail parent, qui
 * affichaient trois moyennes différentes pour le même enfant. Moyenne simple des notes ramenées
 * sur 20, comme les indicateurs de l'établissement (le bulletin, lui, applique les coefficients).
 * `null` = aucune donnée : ne jamais afficher 0 ni 100 % à la place.
 */
export interface ScoredGrade { score: number | null; max_score?: number | null }

export function averageOn20(grades: ScoredGrade[]): number | null {
  const values = grades.flatMap(({ score, max_score }) =>
    score !== null && max_score ? [(score / max_score) * 20] : []);
  return values.length > 0 ? values.reduce((sum, value) => sum + value, 0) / values.length : null;
}

export function attendanceSummary(records: { status?: string | null }[]) {
  const count = (status: string) => records.filter((r) => r.status?.toUpperCase() === status).length;
  const present = count("PRESENT");
  const excused = count("EXCUSED");
  return {
    present,
    excused,
    absent: count("ABSENT"),
    late: count("LATE"),
    total: records.length,
    rate: records.length > 0 ? ((present + excused) / records.length) * 100 : null,
  };
}
