import { describe, it, expect, vi, beforeEach } from "vitest";

const post = vi.fn();
vi.mock("@/api/client", () => ({ apiClient: { post: (...a: unknown[]) => post(...a) }, default: { post: (...a: unknown[]) => post(...a) } }));

import { chatWithAI, AI_CHAT_TIMEOUT_MS } from "../ai";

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
