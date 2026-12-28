import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";

import { useAIStream } from "@/hooks/useAIStream";

const stream = vi.fn();
vi.mock("@/queries/ai", () => ({ streamChatWithAI: (...args: unknown[]) => stream(...args) }));
vi.mock("@/contexts/TenantContext", () => ({ useTenant: () => ({ tenant: { id: "t1" } }) }));
vi.mock("@/contexts/AuthContext", () => ({ useAuth: () => ({ profile: { id: "u1" } }) }));

describe("useAIStream", () => {
  beforeEach(() => { stream.mockReset().mockResolvedValue(undefined); });

  it("envoie la question seule et le contexte à part", async () => {
    const { result } = renderHook(() => useAIStream());
    await act(() => result.current.sendMessage("BONJOUR", { systemContext: "Taux de réussite des élèves : 50 %" }));
    const [messages, , , context] = stream.mock.calls[0];
    expect(messages).toEqual([{ role: "user", content: "BONJOUR" }]);
    expect(context).toBe("Taux de réussite des élèves : 50 %");
  });
});
