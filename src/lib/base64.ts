/** Base64 → texte UTF-8. `atob` seul rend des octets bruts : écrits tels
 * quels dans une page, « RÉPUBLIQUE » devenait « RÃ‰PUBLIQUE » (aperçu du
 * bulletin, V27). */
export function decodeBase64Utf8(base64: string): string {
  const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
  return new TextDecoder("utf-8").decode(bytes);
}
