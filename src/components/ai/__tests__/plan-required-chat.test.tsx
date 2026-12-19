import { describe, expect, it, vi, beforeEach } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { AIChatWidget } from "@/components/ai/AIChatWidget";
import { ChatBot } from "@/components/chat/ChatBot";

const mockHasRole = vi.fn();
const mockChatWithAI = vi.fn();
const translation = (key: string) => key;
const mockToastError = vi.fn();

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: translation, i18n: { language: "fr" } }),
}));

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => ({ profile: { id: "u1", first_name: "Fanta", last_name: "Diallo" }, hasRole: mockHasRole }),
}));

vi.mock("@/contexts/TenantContext", () => ({
  useTenant: () => ({ tenant: { id: "t1", name: "École Test", slug: "ecole-test" } }),
}));

vi.mock("@/hooks/useSettings", () => ({
  useSettings: () => ({ settings: {} }),
}));

vi.mock("@/queries/ai", () => ({
  streamChatWithAI: (...args: unknown[]) => mockChatWithAI(...args),
}));

vi.mock("sonner", () => ({
  toast: { error: (...args: unknown[]) => mockToastError(...args), success: vi.fn() },
}));

const plan402 = { response: { status: 402, data: { error: "PLAN_REQUIRED", message: "Plan requis" } } };

beforeEach(() => {
  vi.clearAllMocks();
  Element.prototype.scrollIntoView = vi.fn();
});

function renderAt(ui: React.ReactElement) {
  return render(<MemoryRouter>{ui}</MemoryRouter>);
}

describe("AIChatWidget — 402 abonnement requis", () => {
  async function sendMessage() {
    fireEvent.click(screen.getByRole("button", { name: "aiChat.open" }));
    fireEvent.change(screen.getByLabelText("aiChat.inputLabel"), { target: { value: "Bonjour" } });
    fireEvent.click(screen.getByRole("button", { name: "aiChat.send" }));
    return screen.findByText(/planRequired\.aiAssistant/);
  }

  it("affiche le message d'abonnement, sans erreur ni toast", async () => {
    mockHasRole.mockReturnValue(false);
    mockChatWithAI.mockRejectedValue(plan402);
    renderAt(<AIChatWidget />);

    await sendMessage();
    expect(screen.queryByText(/PLAN_REQUIRED/)).toBeNull();
    expect(screen.queryByText(/aiChat\.(errorPrefix|retryError)/)).toBeNull();
    expect(mockToastError).not.toHaveBeenCalled();
    expect(screen.queryByRole("link", { name: "planRequired.viewPlans" })).toBeNull();
  });

  it("propose « Voir les offres » au TENANT_ADMIN, vers la facturation de l'établissement", async () => {
    mockHasRole.mockImplementation((role: string) => role === "TENANT_ADMIN");
    mockChatWithAI.mockRejectedValue(plan402);
    renderAt(<AIChatWidget />);

    await sendMessage();
    expect(screen.getByRole("link", { name: "planRequired.viewPlans" })).toHaveAttribute(
      "href",
      "/ecole-test/admin/billing",
    );
  });

  it("n'envoie pas la bulle d'abonnement dans l'historique suivant", async () => {
    mockHasRole.mockReturnValue(false);
    mockChatWithAI.mockRejectedValueOnce(plan402).mockImplementationOnce(async (_messages, _signal, onDelta) => onDelta("ok"));
    renderAt(<AIChatWidget />);

    await sendMessage();
    fireEvent.change(screen.getByLabelText("aiChat.inputLabel"), { target: { value: "Encore" } });
    fireEvent.click(screen.getByRole("button", { name: "aiChat.send" }));
    await screen.findByText("ok");

    const history = mockChatWithAI.mock.calls[1][0] as { content: string }[];
    expect(history.every((m) => m.content !== "")).toBe(true);
  });
});

describe("ChatBot — 402 abonnement requis", () => {
  it("affiche le message d'abonnement au lieu de « PLAN_REQUIRED »", async () => {
    mockHasRole.mockReturnValue(false);
    mockChatWithAI.mockRejectedValue(plan402);
    renderAt(<ChatBot />);

    fireEvent.click(screen.getByRole("button", { name: "chatbot.open" }));
    fireEvent.change(screen.getByLabelText("chatbot.inputLabel"), { target: { value: "Bonjour" } });
    fireEvent.click(screen.getByRole("button", { name: "chatbot.send" }));

    await screen.findByText(/planRequired\.aiAssistant/);
    expect(screen.queryByText(/Sorry, an error occurred/)).toBeNull();
    expect(mockToastError).not.toHaveBeenCalled();

  });
});


describe("AIChatWidget – flux réel", () => {
  it("affiche le premier fragment avant la fin puis annule le flux", async () => {
    mockHasRole.mockReturnValue(false);
    let signal: AbortSignal;
    let emit: (fragment: string) => void = () => undefined;
    mockChatWithAI.mockImplementation((_messages, incomingSignal, onDelta) => {
      signal = incomingSignal;
      emit = onDelta;
      return new Promise<void>((_resolve, reject) => {
        signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
      });
    });
    renderAt(<AIChatWidget />);
    fireEvent.click(screen.getByRole("button", { name: "aiChat.open" }));
    fireEvent.change(screen.getByLabelText("aiChat.inputLabel"), { target: { value: "Bonjour" } });
    fireEvent.click(screen.getByRole("button", { name: "aiChat.send" }));
    act(() => emit("Première"));
    expect(screen.getByText("Première")).toBeInTheDocument();
    act(() => emit(" réponse"));
    expect(screen.getByText("Première réponse")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "aiChat.stop" }));
    expect(await screen.findByText("aiChat.incomplete")).toBeInTheDocument();
    expect(signal!.aborted).toBe(true);
    expect(mockToastError).not.toHaveBeenCalled();
  });
});
