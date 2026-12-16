import { describe, expect, it } from "vitest";
import { isJsonResponse, readJsonChatReply } from "../ai-chat-response";

const json = (body: unknown) =>
  new Response(JSON.stringify(body), { headers: { "content-type": "application/json" } });

describe("ai-chat-response", () => {
  it("reconnaît une réponse JSON et pas un flux SSE", () => {
    expect(isJsonResponse(json({ response: "x" }))).toBe(true);
    expect(isJsonResponse(new Response("data: [DONE]\n\n", { headers: { "content-type": "text/event-stream" } }))).toBe(false);
  });

  it("renvoie le texte de la réponse du backend", async () => {
    const r = json({ response: "Bonjour", conversation_id: null, model: "m", tokens: { total: 3 } });
    await expect(readJsonChatReply(r)).resolves.toBe("Bonjour");
  });

  it("refuse une réponse vide, absente ou mal formée", async () => {
    await expect(readJsonChatReply(json({ response: "  " }))).resolves.toBeNull();
    await expect(readJsonChatReply(json({ detail: "x" }))).resolves.toBeNull();
    await expect(readJsonChatReply(json({ response: 3 }))).resolves.toBeNull();
    await expect(readJsonChatReply(new Response("pas du json", { headers: { "content-type": "application/json" } }))).resolves.toBeNull();
  });
});
