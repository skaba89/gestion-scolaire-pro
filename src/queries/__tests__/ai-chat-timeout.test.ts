import { describe, it, expect, vi, beforeEach } from "vitest";

const post = vi.fn();
vi.mock("@/api/client", () => ({ apiClient: { post: (...a: unknown[]) => post(...a) }, default: { post: (...a: unknown[]) => post(...a) } }));

import { chatWithAI, AI_CHAT_TIMEOUT_MS, streamChatWithAI } from "../ai";

describe("chatWithAI — délai d'attente aligné sur le serveur (V27)", () => {
  beforeEach(() => { post.mockReset(); post.mockResolvedValue({ data: { response: "ok" } }); });

  it("accorde plus que les 60 s du serveur, au lieu des 15 s par défaut", () => {
    expect(AI_CHAT_TIMEOUT_MS).toBeGreaterThan(60_000);
  });

  it("transmet ce délai avec le contexte de l'établissement", async () => {
    await chatWithAI("Bonjour", [], { tenantId: "t1", tenantName: "École", userId: "u1" });
    expect(post).toHaveBeenCalledWith("/ai/chat", expect.objectContaining({ tenantId: "t1" }), { timeout: AI_CHAT_TIMEOUT_MS });
  });

  it("transmet ce délai sans contexte (format v1)", async () => {
    await chatWithAI("Bonjour");
    expect(post).toHaveBeenCalledWith("/ai/chat", { message: "Bonjour" }, { timeout: AI_CHAT_TIMEOUT_MS });
  });
});

describe("streamChatWithAI — flux V2 via apiClient", () => {
  it("transmet le signal d'annulation et le contrat de streaming, sans données PII de session", async () => {
    const encoder = new TextEncoder();
    const response = new ReadableStream<Uint8Array>({ start(controller) {
      controller.enqueue(encoder.encode('event: delta\ndata: {"text":"Bonjour"}\n\nevent: done\ndata: {}\n\n'));
      controller.close();
    }});
    post.mockReset();
    post.mockResolvedValue({ data: response, headers: { "content-type": "text/event-stream" } });
    const signal = new AbortController().signal;
    const messages = [{ role: "user" as const, content: "Bonjour" }];
    const onDelta = vi.fn();
    await streamChatWithAI(messages, signal, onDelta);
    expect(onDelta).toHaveBeenCalledWith("Bonjour");
    expect(post).toHaveBeenCalledWith("/ai/chat", { messages, stream: true }, expect.objectContaining({
      responseType: "stream", adapter: "fetch", signal, timeout: 190_000,
    }));
  });
});
