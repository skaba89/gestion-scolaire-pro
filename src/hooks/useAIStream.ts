import { useState, useCallback, useRef, useEffect } from "react";
import { streamChatWithAI } from "../queries/ai";
import { ChatStreamError } from "../lib/ai-chat-response";
import { useTranslation } from "react-i18next";
import { useTenant } from "@/contexts/TenantContext";
import { useAuth } from "@/contexts/AuthContext";

interface Message {
  role: "user" | "assistant";
  content: string;
  timestamp: Date;
  incomplete?: boolean;
}

interface UseAIStreamOptions {
  onError?: (error: string) => void;
}

export function useAIStream(options: UseAIStreamOptions = {}) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const active = useRef<AbortController | null>(null);
  const { t } = useTranslation();
  const { tenant } = useTenant();
  const { profile } = useAuth();

  useEffect(() => {
    setMessages([]);
    setIsStreaming(false);
    return () => {
      active.current?.abort();
      active.current = null;
    };
  }, [tenant?.id, profile?.id]);

  const sendMessage = useCallback(async (
    userMessage: string,
    context?: { tenantId?: string; tenantName?: string; language?: string; systemContext?: string }
  ) => {
    if (!userMessage.trim() || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    const newMessages: Message[] = [...messages, { role: "user", content: userMessage, timestamp: new Date() }];
    setMessages(newMessages);
    setIsStreaming(true);
    let response = "";
    const timestamp = new Date();
    try {
      const apiMessages = [
        ...messages.filter(m => !m.incomplete).map(({ role, content }) => ({ role, content })),
        { role: "user" as const, content: context?.systemContext
          ? `${context.systemContext}\n\nQuestion: ${userMessage}`
          : userMessage },
      ];
      await streamChatWithAI(apiMessages, controller.signal, (chunk) => {
        if (controller.signal.aborted) return;
        response += chunk;
        setMessages([...newMessages, { role: "assistant", content: response, timestamp }]);
      });
    } catch (error) {
      if (active.current !== controller) return;
      const message = controller.signal.aborted
        ? t("aiChat.stopped")
        : error instanceof ChatStreamError && error.message ? error.message : t("aiChat.genericError");
      if (!controller.signal.aborted) options.onError?.(message);
      setMessages([...newMessages, {
        role: "assistant", content: [response, message].filter(Boolean).join("\n\n"),
        timestamp, incomplete: true,
      }]);
    } finally {
      if (active.current === controller) {
        active.current = null;
        setIsStreaming(false);
      }
    }
  }, [messages, options, t]);

  const clearHistory = useCallback(() => {
    active.current?.abort();
    active.current = null;
    setMessages([]);
    setIsStreaming(false);
  }, []);

  const stopStream = useCallback(() => active.current?.abort(), []);

  return { messages, isStreaming, sendMessage, clearHistory, stopStream };
}
