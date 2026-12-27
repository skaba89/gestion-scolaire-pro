import { useState, useRef, useEffect } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import { MessageCircle, X, Send, Bot, User, Loader2, Trash2, Square } from "lucide-react";
import { cn } from "@/lib/utils";
import { toast } from "sonner";
import { useAuth } from "@/contexts/AuthContext";
import { useTenant } from "@/contexts/TenantContext";
import { useSettings } from "@/hooks/useSettings";
import { resolveUploadUrl } from "@/utils/url";
import { isPlanRequiredError } from "@/lib/plan-required";
import { PlanRequiredNotice } from "@/components/ai/PlanRequiredNotice";
import { ChatStreamError, chatErrorKey } from "@/lib/ai-chat-response";
import { streamChatWithAI } from "@/queries/ai";

interface Message {
  role: "user" | "assistant";
  content: string;
  /** Bulle locale « abonnement requis » : jamais renvoyée à l'API. */
  planRequired?: boolean;
  incomplete?: boolean;
}

// AI assistant avatar: shows the tenant's custom photo if configured,
// otherwise falls back to a branded gradient badge with a bot icon.
function AIAvatar({
  avatarUrl,
  size = "sm",
  onHeader = false,
}: {
  avatarUrl?: string;
  size?: "sm" | "md";
  onHeader?: boolean;
}) {
  const dimension = size === "md" ? "w-9 h-9" : "w-8 h-8";
  const iconSize = size === "md" ? "h-5 w-5" : "h-4 w-4";
  const [imgError, setImgError] = useState(false);

  if (avatarUrl && !imgError) {
    return (
      <img
        src={resolveUploadUrl(avatarUrl)}
        alt="Assistant IA"
        className={cn(dimension, "rounded-full object-cover flex-shrink-0 border border-border/50")}
        onError={() => setImgError(true)}
      />
    );
  }

  return (
    <div
      className={cn(
        dimension,
        "rounded-full flex-shrink-0 flex items-center justify-center",
        onHeader ? "bg-white/15" : "bg-gradient-to-br from-primary to-primary/60"
      )}
    >
      <Bot className={cn(iconSize, onHeader ? "text-primary-foreground" : "text-primary-foreground")} aria-hidden="true" />
    </div>
  );
}

export const ChatBot = () => {
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const active = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const { profile } = useAuth();
  const { tenant } = useTenant();
  const { settings } = useSettings();
  const { t } = useTranslation();

  const assistantAvatarUrl = settings.ai_assistant_avatar_url;
  const assistantName =
    settings.ai_assistant_name?.trim() ||
    `${t("chatbot.title")} · ${tenant?.name || "votre établissement"}`;

  // Dynamic suggestions based on language
  const suggestions = [
    t("chatbot.suggestions.howToAddStudent"),
    t("chatbot.suggestions.viewGrades"),
    t("chatbot.suggestions.contactAdmin"),
  ];

  // Initialiser à chaque changement de session/établissement sans réutiliser l'historique.
  useEffect(() => {
    const institutionName = tenant?.name || "votre établissement";
    const greeting = profile?.first_name
      ? `${t("dashboard.welcome")} ${profile.first_name} ! 👋`
      : `${t("dashboard.welcome")} ! 👋`;
    setMessages([{ role: "assistant", content: `${greeting}\n\n${t("chatbot.welcome")}\n\n${institutionName}` }]);
    setIsLoading(false);
    setInput("");
    return () => {
      active.current?.abort();
      active.current = null;
    };
  }, [profile?.id, profile?.first_name, tenant?.id, tenant?.name, t]);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages]);

  const handleSend = async (text?: string) => {
    const messageText = (text ?? input).trim();
    if (!messageText || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    const newMessages: Message[] = [...messages, { role: "user", content: messageText }];
    setMessages(newMessages);
    setInput("");
    setIsLoading(true);
    let response = "";
    try {
      const apiMessages = newMessages.slice(1)
        .filter((m) => !m.planRequired && !m.incomplete)
        .map(({ role, content }) => ({ role, content }));
      await streamChatWithAI(apiMessages, controller.signal, (chunk) => {
        if (controller.signal.aborted) return;
        response += chunk;
        const reply: Message = { role: "assistant", content: response };
        setMessages([...newMessages, reply]);
      });
    } catch (error) {
      if (active.current !== controller) return;
      if (controller.signal.aborted) {
        setMessages([...newMessages, { role: "assistant", content: response || t("aiChat.stopped"), incomplete: true }]);
      } else if (isPlanRequiredError(error)) {
        setMessages([...newMessages, { role: "assistant", content: "", planRequired: true }]);
      } else {
        const message = error instanceof ChatStreamError && error.message ? error.message : t(chatErrorKey(error));
        toast.error(t("aiChat.toastError"));
        setMessages([...newMessages, { role: "assistant", content: [response, message].filter(Boolean).join("\n\n"), incomplete: true }]);
      }
    } finally {
      if (active.current === controller) {
        active.current = null;
        setIsLoading(false);
      }
    }
  };

  const handleKeyPress = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const clearChat = () => {
    active.current?.abort();
    active.current = null;
    setIsLoading(false);
    const institutionName = tenant?.name || "votre établissement";
    setMessages([{
      role: "assistant",
      content: `${t("dashboard.welcome")}${profile?.first_name ? ` ${profile.first_name}` : ''} ! 👋\n\n${t("chatbot.welcome")}\n\n${institutionName}`,
    }]);
  };

  return (
    <>
      {/* Chat Button */}
      {/* Sits above the mobile bottom nav bar (h-16 + safe-area) on screens
          below lg, where MobileBottomNav is visible; reverts to the corner
          on lg+ where there's no bottom nav to clear. */}
      <Button
        onClick={() => setIsOpen(!isOpen)}
        className={cn(
          "fixed right-4 z-50 h-14 w-14 rounded-full shadow-lg",
          "bottom-[calc(5rem+env(safe-area-inset-bottom))] lg:bottom-4",
          "bg-primary hover:bg-primary/90 text-primary-foreground",
          "transition-all duration-300 hover:scale-105",
          isOpen && "rotate-90"
        )}
        size="icon"
        aria-label={isOpen ? t("chatbot.close", "Fermer l'assistant") : t("chatbot.open", "Ouvrir l'assistant")}
        aria-expanded={isOpen}
        aria-controls="chatbot-window"
      >
        {isOpen ? <X className="h-6 w-6" aria-hidden="true" /> : <MessageCircle className="h-6 w-6" aria-hidden="true" />}
      </Button>

      {/* Chat Window */}
      {isOpen && (
        <Card
          id="chatbot-window"
          role="dialog"
          aria-label={t("chatbot.title", "Assistant IA")}
          aria-modal="false"
          className={cn(
            "fixed z-50 shadow-2xl border-border/50 flex flex-col",
            "right-4 w-[calc(100vw-2rem)] max-w-[400px]",
            "bottom-[calc(9rem+env(safe-area-inset-bottom))] lg:bottom-20",
            "max-h-[min(600px,calc(100dvh-9rem-env(safe-area-inset-bottom)))]",
            "lg:max-h-[min(600px,calc(100dvh-6rem))]",
            "animate-in slide-in-from-bottom-5 fade-in duration-300"
          )}
        >
          <CardHeader className="bg-primary text-primary-foreground rounded-t-lg py-3 px-4 flex flex-row items-center justify-between flex-shrink-0">
            <CardTitle className="flex items-center gap-2 text-base min-w-0">
              <AIAvatar avatarUrl={assistantAvatarUrl} size="md" onHeader />
              <span className="truncate">{assistantName}</span>
            </CardTitle>
            <Button
              variant="ghost"
              size="icon"
              className="h-8 w-8 text-primary-foreground hover:bg-primary-foreground/20 flex-shrink-0"
              onClick={clearChat}
              aria-label={t("chatbot.clear", "Effacer la conversation")}
            >
              <Trash2 className="h-4 w-4" aria-hidden="true" />
            </Button>
          </CardHeader>
          <CardContent className="p-0 flex flex-col flex-1 min-h-0">
            <ScrollArea
              className="flex-1 min-h-0 p-4"
              ref={scrollRef}
              role="log"
              aria-live="polite"
              aria-label={t("chatbot.messages", "Messages de la conversation")}
            >
              <div className="space-y-4">
                {messages.map((message, index) => (
                  <div
                    key={index}
                    className={cn(
                      "flex gap-2",
                      message.role === "user" ? "justify-end" : "justify-start"
                    )}
                  >
                    {message.role === "assistant" && (
                      <AIAvatar avatarUrl={assistantAvatarUrl} />
                    )}
                    <div
                      className={cn(
                        "max-w-[80%] rounded-lg px-3 py-2 text-sm whitespace-pre-line",
                        message.role === "user"
                          ? "bg-primary text-primary-foreground"
                          : "bg-muted text-foreground"
                      )}
                    >
                      {message.planRequired ? <PlanRequiredNotice /> : message.content}
                      {message.incomplete && <p className="text-xs opacity-70 mt-1">{t("aiChat.incomplete")}</p>}
                    </div>
                    {message.role === "user" && (
                      <div className="w-8 h-8 rounded-full bg-secondary flex items-center justify-center flex-shrink-0">
                        <User className="h-4 w-4 text-secondary-foreground" />
                      </div>
                    )}
                  </div>
                ))}
                {isLoading && messages[messages.length - 1]?.role === "user" && (
                  <div className="flex gap-2">
                    <AIAvatar avatarUrl={assistantAvatarUrl} />
                    <div className="bg-muted rounded-lg px-3 py-2">
                      <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
                    </div>
                  </div>
                )}
              </div>
            </ScrollArea>

            {/* Quick Suggestions */}
            {messages.length <= 1 && !isLoading && (
              <div className="px-4 pb-2 flex-shrink-0" role="region" aria-label={t("chatbot.suggestionsLabel", "Suggestions rapides")}>
                <p className="text-xs text-muted-foreground mb-2">Suggestions :</p>
                <div className="flex flex-wrap gap-2" role="list">
                  {suggestions.map((suggestion, i) => (
                    <button
                      key={i}
                      onClick={() => handleSend(suggestion)}
                      className="text-xs bg-muted hover:bg-muted/80 text-foreground px-2 py-1 rounded-full transition-colors focus:ring-2 focus:ring-primary focus:outline-none"
                      role="listitem"
                    >
                      {suggestion}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="p-4 border-t border-border flex-shrink-0">
              <div className="flex gap-2">
                <Input
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyPress={handleKeyPress}
                  placeholder={t("chatbot.placeholder")}
                  disabled={isLoading}
                  className="flex-1"
                  aria-label={t("chatbot.inputLabel", "Votre message")}
                />
                <Button
                  onClick={() => isLoading ? active.current?.abort() : handleSend()}
                  disabled={!isLoading && !input.trim()}
                  size="icon"
                  aria-label={isLoading ? t("aiChat.stop") : t("chatbot.send", "Envoyer")}
                >
                  {isLoading ? <Square className="h-4 w-4" aria-hidden="true" /> : <Send className="h-4 w-4" aria-hidden="true" />}
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>
      )}
    </>
  );
};
