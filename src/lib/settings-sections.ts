/** Réglages de l'établissement, par groupe. Libellés : `settingsHub.*` dans les fichiers de langue. */
export const SETTINGS_GROUPS = [
  { id: "school", sections: ["establishment", "branding", "language", "menu"] },
  { id: "teaching", sections: ["modules", "cycles", "grading", "schedule", "attendance"] },
  { id: "finance", sections: ["finance", "matricule", "signatures"] },
  { id: "communication", sections: ["notifications", "push"] },
  { id: "access", sections: ["users", "roles", "security", "privacy"] },
  { id: "system", sections: ["system", "accessibility", "governance"] },
] as const;

export type SettingsSectionId = (typeof SETTINGS_GROUPS)[number]["sections"][number];

/** Ordre conseillé pour configurer un nouvel établissement. */
export const SETUP_STEPS: SettingsSectionId[] = ["establishment", "schedule", "grading", "finance", "roles"];

const ALL: readonly string[] = SETTINGS_GROUPS.flatMap((group) => [...group.sections]);

export const isSettingsSection = (value: string | null): value is SettingsSectionId =>
  value !== null && ALL.includes(value);

const fold = (text: string) =>
  text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

/** Vrai si chaque mot cherché figure dans le texte, sans tenir compte des accents ni des majuscules. */
export const matchesSearch = (text: string, query: string) => {
  const target = fold(text);
  return fold(query).split(/\s+/).filter(Boolean).every((word) => target.includes(word));
};
