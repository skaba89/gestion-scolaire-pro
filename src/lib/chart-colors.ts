/**
 * Couleurs des graphiques, définies dans `index.css` pour les thèmes clair et sombre.
 * Ordre fixe : deux séries voisines restent distinctes pour un lecteur daltonien. Les couleurs d'état
 * (`CHART_STATUS`) sont réservées à un état (présent, absent, en retard), jamais à une simple catégorie.
 */
export const CHART_COLORS = [1, 2, 3, 4, 5, 6, 7, 8].map((slot) => `var(--chart-${slot})`);

export const CHART_STATUS = {
  good: "hsl(var(--success))",
  warning: "hsl(var(--warning))",
  bad: "hsl(var(--destructive))",
  neutral: "hsl(var(--muted-foreground))",
};
