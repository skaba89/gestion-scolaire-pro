/**
 * Sens du prochain pointage d'un élève à partir de son dernier mouvement.
 * L'API renvoie `direction` (« IN » / « OUT ») : après une entrée vient une
 * sortie ; sans mouvement précédent, ou après une sortie, une entrée.
 */
export function nextCheckInType(lastDirection: string | null | undefined): "ENTRY" | "EXIT" {
  return lastDirection === "IN" ? "EXIT" : "ENTRY";
}
