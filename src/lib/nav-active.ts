/**
 * Entrée de menu à surligner : celle dont l'adresse correspond le plus précisément à la page.
 * « /ecole/parent » est le préfixe de toutes les pages du portail : sans cette règle,
 * « Tableau de bord » restait surligné en plus de la page ouverte.
 */
export function activeHref(pathname: string, hrefs: string[]): string | undefined {
  return hrefs
    .filter((href) => pathname === href || pathname.startsWith(`${href}/`))
    .sort((a, b) => b.length - a.length)[0];
}
