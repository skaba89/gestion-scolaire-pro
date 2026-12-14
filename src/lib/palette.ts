/**
 * Palette par défaut de l'application (maquettes du lot 3, 2026-12-13).
 * Les valeurs d'affichage clair/sombre sont dans `index.css` ; celles-ci servent de valeurs
 * initiales aux formulaires d'apparence.
 */
export const DEFAULT_PALETTE = {
  primary_color: "#17324f",
  secondary_color: "#e8edf2",
  accent_color: "#1f5fa8",
  menu_active_color: "#17324f",
  menu_bg_color: "#ffffff",
  tab_active_color: "#17324f",
} as const;

export type PaletteKey = keyof typeof DEFAULT_PALETTE;

/** Anciennes valeurs par défaut, enregistrées telles quelles par toute école ayant validé le formulaire. */
const FORMER_DEFAULTS: Partial<Record<PaletteKey, string>> = {
  primary_color: "#3b82f6",
  secondary_color: "#64748b",
  accent_color: "#f59e0b",
};

/**
 * Couleur réellement choisie par l'école, ou `null` si elle a gardé la valeur par défaut
 * (nouvelle ou ancienne) : la palette d'`index.css` s'applique alors, en clair comme en sombre.
 */
export function chosenColor(key: PaletteKey, value: string | null | undefined): string | null {
  if (!value) return null;
  const normalized = value.trim().toLowerCase();
  return normalized === DEFAULT_PALETTE[key] || normalized === FORMER_DEFAULTS[key] ? null : value;
}
