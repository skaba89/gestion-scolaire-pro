import { describe, expect, it } from "vitest";
import { isJsonResponse, readJsonChatReply, readChatStream } from "../ai-chat-response";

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

describe("flux SSE en plusieurs fragments", () => {
  const bytes = (text: string) => new TextEncoder().encode(text);
  it("reconstruit l'UTF-8 et ne bloque pas avant done", async () => {
    const input = bytes('event: delta\r\ndata: {"text":"école"}\r\n\r\n');
    const split = input.indexOf(195) + 1;
    let ctl: ReadableStreamDefaultController<Uint8Array>;
    const stream = new ReadableStream<Uint8Array>({ start(controller) { ctl = controller; } });
    const chunks: string[] = [];
    const result = readChatStream(stream, (chunk) => chunks.push(chunk));
    ctl!.enqueue(input.slice(0, split));
    ctl!.enqueue(input.slice(split));
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(chunks).toEqual(["école"]);
    ctl!.enqueue(bytes('event: done\ndata: {}\n\n'));
    await expect(result).resolves.toBeUndefined();
  });

  it("refuse EOF sans done", async () => {
    const stream = new ReadableStream<Uint8Array>({ start(controller) {
      controller.enqueue(bytes('event: delta\ndata: {"text":"partiel"}\n\n'));
      controller.close();
    }});
    await expect(readChatStream(stream, () => undefined)).rejects.toThrow();
  });
  it("ne présente pas une erreur SSE comme un succès", async () => {
    const stream = new ReadableStream<Uint8Array>({ start(controller) {
      controller.enqueue(bytes('event: error\ndata: {"message":"Quota atteint"}\n\n'));
      controller.close();
    }});
    await expect(readChatStream(stream, () => undefined)).rejects.toThrow("Quota atteint");
  });
});
