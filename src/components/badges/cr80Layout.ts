/**
 * Mise en page des cartes au format CR80 (ISO/IEC 7810 ID-1, 85,60 × 53,98 mm) — P15-L4.
 *
 * Deux sorties :
 * - « a4 » : planche A4 portrait, cartes jointives centrées, repères de coupe hors des cartes ;
 * - « pvc » : une carte par page de 85,60 × 53,98 mm (imprimante à cartes PVC).
 *
 * Recto verso sur planche : la page verso inverse l'ordre de chaque rangée, pour qu'une
 * impression recto verso retournée sur le bord long fasse tomber chaque verso derrière son recto.
 */

export const CR80_LONG_MM = 85.6;
export const CR80_SHORT_MM = 53.98;
export const A4_WIDTH_MM = 210;
export const A4_HEIGHT_MM = 297;
/** Marge minimale de la planche : la plupart des imprimantes n'impriment pas à moins de 5 mm du bord. */
export const A4_MIN_MARGIN_MM = 8;

export type CardOrientation = "portrait" | "landscape";
export type PrintFormat = "a4" | "pvc";

export interface CardSize {
  widthMm: number;
  heightMm: number;
}

export interface SheetLayout {
  card: CardSize;
  cols: number;
  rows: number;
  perPage: number;
  /** Décalage de la grille depuis le bord gauche et le bord haut de la page (grille centrée). */
  offsetXMm: number;
  offsetYMm: number;
}

export function cardSize(orientation: CardOrientation): CardSize {
  return orientation === "landscape"
    ? { widthMm: CR80_LONG_MM, heightMm: CR80_SHORT_MM }
    : { widthMm: CR80_SHORT_MM, heightMm: CR80_LONG_MM };
}

/** Grille de cartes jointives sur une page A4 portrait, centrée, en respectant la marge minimale. */
export function a4SheetLayout(orientation: CardOrientation): SheetLayout {
  const card = cardSize(orientation);
  const usableW = A4_WIDTH_MM - 2 * A4_MIN_MARGIN_MM;
  const usableH = A4_HEIGHT_MM - 2 * A4_MIN_MARGIN_MM;
  const cols = Math.max(1, Math.floor(usableW / card.widthMm));
  const rows = Math.max(1, Math.floor(usableH / card.heightMm));
  return {
    card,
    cols,
    rows,
    perPage: cols * rows,
    offsetXMm: round2((A4_WIDTH_MM - cols * card.widthMm) / 2),
    offsetYMm: round2((A4_HEIGHT_MM - rows * card.heightMm) / 2),
  };
}

/** Découpe une liste en pages de `perPage` éléments (la dernière page peut être incomplète). */
export function paginate<T>(items: readonly T[], perPage: number): T[][] {
  if (perPage < 1) throw new Error("perPage doit être >= 1");
  const pages: T[][] = [];
  for (let i = 0; i < items.length; i += perPage) pages.push(items.slice(i, i + perPage));
  return pages;
}

/**
 * Ordre des cases d'une page verso : chaque rangée est inversée (retournement sur le bord long).
 * Renvoie, pour chaque case de la grille, l'élément à y placer, ou `null` pour une case vide.
 */
export function versoCells<T>(page: readonly T[], cols: number, rows: number): (T | null)[] {
  const cells: (T | null)[] = [];
  for (let r = 0; r < rows; r += 1) {
    for (let c = cols - 1; c >= 0; c -= 1) {
      const item = page[r * cols + c];
      cells.push(item === undefined ? null : item);
    }
  }
  return cells;
}

/** Cases d'une page recto, complétées par `null` jusqu'à la taille de la grille. */
export function rectoCells<T>(page: readonly T[], cols: number, rows: number): (T | null)[] {
  const cells: (T | null)[] = [];
  for (let i = 0; i < cols * rows; i += 1) cells.push(page[i] === undefined ? null : page[i]);
  return cells;
}

/**
 * Positions des traits de coupe (en mm depuis le bord de la page) : une ligne par bord de colonne
 * et de rangée, dessinée seulement dans la marge, jamais sur une carte.
 */
export function cutLines(layout: SheetLayout): { xs: number[]; ys: number[] } {
  const xs = Array.from({ length: layout.cols + 1 }, (_, i) => round2(layout.offsetXMm + i * layout.card.widthMm));
  const ys = Array.from({ length: layout.rows + 1 }, (_, i) => round2(layout.offsetYMm + i * layout.card.heightMm));
  return { xs, ys };
}

function round2(value: number): number {
  return Math.round(value * 100) / 100;
}
