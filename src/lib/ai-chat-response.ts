/**
 * Lecture de la réponse de POST /ai/chat.
 *
 * Le backend renvoie du JSON `{ response, model, tokens }` au format V2
 * (ChatBot, useAIStream) et du SSE seulement si `stream=true` (format V1).
 * Les deux lecteurs du front ne géraient que le SSE : une réponse JSON
 * valide n'était jamais affichée.
 */
export function isJsonResponse(resp: Response): boolean {
  return (resp.headers.get("content-type") ?? "").includes("application/json");
}

/** Texte de la réponse JSON, ou `null` si le contrat n'est pas respecté. */
export async function readJsonChatReply(resp: Response): Promise<string | null> {
  const data: unknown = await resp.json().catch(() => null);
  if (data && typeof data === "object" && "response" in data) {
    const text = (data as { response: unknown }).response;
    if (typeof text === "string" && text.trim()) return text;
  }
  return null;
}
