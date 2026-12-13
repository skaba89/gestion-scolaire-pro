/** Couleur de texte (variables HSL de Tailwind) la plus lisible sur un fond « H S% L% ». */
const DARK_TEXT = "222 47% 11%";
const LIGHT_TEXT = "0 0% 100%";

function luminance(hsl: string): number | null {
  const match = /^(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)%\s+(\d+(?:\.\d+)?)%$/.exec(hsl.trim());
  if (!match) return null;
  const [h, s, l] = [Number(match[1]), Number(match[2]) / 100, Number(match[3]) / 100];
  const channel = (n: number) => {
    const k = (n + h / 30) % 12;
    const value = l - s * Math.min(l, 1 - l) * Math.max(-1, Math.min(k - 3, 9 - k, 1));
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(0) + 0.7152 * channel(8) + 0.0722 * channel(4);
}

export function readableForeground(background: string): string | null {
  const bg = luminance(background);
  if (bg === null) return null;
  const onWhite = 1.05 / (bg + 0.05);
  const onDark = (bg + 0.05) / ((luminance(DARK_TEXT) ?? 0) + 0.05);
  // Blanc dès qu'il atteint 3:1 (boutons et libellés en gras), sinon le plus contrasté des deux.
  return onWhite >= 3 || onWhite >= onDark ? LIGHT_TEXT : DARK_TEXT;
}
