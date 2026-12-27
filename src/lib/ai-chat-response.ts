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

/** Erreur de flux contrôlée par notre API, jamais un détail fournisseur. */
export class ChatStreamError extends Error {}

/** Clé du message à afficher : refus connus de l'API (IA coupée, quota ou débit atteint), sinon générique. */
export function chatErrorKey(error: unknown): string {
  const status = (error as { response?: { status?: number } } | null)?.response?.status;
  return status === 429 ? "aiChat.limitReached" : status === 403 ? "aiChat.unavailable" : "aiChat.genericError";
}

/** Décodage incrémental UTF-8/SSE : un événement peut traverser plusieurs chunks
 * HTTP, et plusieurs événements peuvent arriver simultanément. Un EOF sans
 * done est une interruption, pas une réponse valide. */
export async function readChatStream(
  body: ReadableStream<Uint8Array>,
  onDelta: (text: string) => void,
): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let event = "";
  let data: string[] = [];
  let hasText = false;
  try {
    while (true) {
      const next = await reader.read();
      if (next.done) throw new ChatStreamError();
      buffer += decoder.decode(next.value, { stream: true });
      let index: number;
      while ((index = buffer.indexOf("\n")) !== -1) {
        const line = buffer.slice(0, index).replace(/\r$/, "");
        buffer = buffer.slice(index + 1);
        if (line.startsWith("event:")) {
          event = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          data.push(line.slice(5).replace(/^ /, ""));
        } else if (!line && data.length) {
          const payload: unknown = JSON.parse(data.join("\n"));
          if (!payload || typeof payload !== "object") throw new ChatStreamError();
          if (event === "delta" && "text" in payload && typeof payload.text === "string") {
            if (payload.text) {
              hasText ||= !!payload.text.trim();
              onDelta(payload.text);
            }
          } else if (event === "done" && hasText) {
            return;
          } else if (event === "error" && "message" in payload && typeof payload.message === "string") {
            throw new ChatStreamError(payload.message);
          } else {
            throw new ChatStreamError();
          }
          event = "";
          data = [];
        } else if (!line) {
          event = "";
        }
      }
      if (buffer.length > 64_000 || data.join("").length > 64_000) {
        throw new ChatStreamError();
      }
    }
  } finally {
    try {
      await reader.cancel();
    } finally {
      reader.releaseLock();
    }
  }
}
