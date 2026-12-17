import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/api/client";
import { toast } from "sonner";
import { useAuth } from "@/contexts/AuthContext";
import { useTenant } from "@/contexts/TenantContext";
import { enqueueAction, isNetworkError } from "@/offline/syncEngine";

export interface Announcement {
    id: string;
    tenant_id: string;
    author_id: string | null;
    title: string;
    content: string;
    target_roles: string[];
    pinned: boolean;
    published_at: string | null;
    created_at: string;
    deleted_at: string | null;
}

export const communicationQueries = {
    announcements: (tenantId: string) => ({
        queryKey: ["announcements", tenantId],
        queryFn: async () => {
            if (!tenantId) return [];
            const response = await apiClient.get<Announcement[]>("/communication/announcements/");
            return response.data;
        },
    }),
    messagingUsers: (tenantId: string) => ({
        queryKey: ["all-users-for-messaging", tenantId],
        queryFn: async () => {
            if (!tenantId) return [];
            const response = await apiClient.get("/communication/messaging/recipients/");
            return response.data;
        },
        staleTime: 5 * 60 * 1000,
    }),
    teacherMessagingRecipients: (userId: string, tenantId: string) => ({
        queryKey: ['teacher-messaging-recipients', userId, tenantId] as const,
        queryFn: async () => {
            if (!userId || !tenantId) return [];
            const response = await apiClient.get("/communication/messaging/teacher-recipients/");
            return response.data;
        },
        enabled: !!userId && !!tenantId,
    }),
};

export const useCreateAnnouncement = () => {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (announcement: Omit<Announcement, "id" | "created_at" | "deleted_at" | "published_at">) => {
            const response = await apiClient.post("/communication/announcements/", announcement);
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ["announcements"] });
            toast.success("Annonce publiée");
        },
        onError: (error: any) => {
            toast.error("Erreur lors de la publication : " + (error.response?.data?.detail || error.message));
        },
    });
};

export const useDeleteAnnouncement = () => {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async (id: string) => {
            await apiClient.delete(`/communication/announcements/${id}/`);
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ["announcements"] });
            toast.success("Annonce supprimée");
        },
        onError: (error: any) => {
            toast.error("Erreur lors de la suppression : " + (error.response?.data?.detail || error.message));
        },
    });
};
export interface Conversation {
    id: string;
    title?: string | null;
    sender_name?: string | null;
    other_user_id?: string | null;
    unread_count?: number;
    unreadCount?: number;
    last_message?: string | null;
    last_message_at?: string | null;
}

export interface ConversationMessage {
    id: string;
    created_at: string;
    [key: string]: unknown;
}

export const useConversations = () => {
    return useQuery({
        queryKey: ["conversations"],
        queryFn: async () => {
            const response = await apiClient.get<Conversation[]>("/communication/conversations/");
            return response.data;
        },
    });
};

export const useMessages = (conversationId: string | null) => {
    return useQuery({
        queryKey: ["messages", conversationId],
        queryFn: async (): Promise<ConversationMessage[]> => {
            if (!conversationId) return [];
            const response = await apiClient.get<ConversationMessage[]>(`/communication/conversations/${conversationId}/messages/`);
            return response.data;
        },
        enabled: !!conversationId,
    });
};

export const useSendMessage = () => {
    const queryClient = useQueryClient();
    const { user } = useAuth();
    const { tenant } = useTenant();
    return useMutation({
        mutationFn: async ({ conversationId, content }: { conversationId: string; content: string }) => {
            const url = `/communication/conversations/${conversationId}/messages/`;
            try {
                const response = await apiClient.post(url, { content });
                return { ...response.data, queued: false };
            } catch (error) {
                if (!isNetworkError(error) || !tenant?.id) throw error;
                // Offline fallback — queued locally (IndexedDB outbox) and
                // replayed with an idempotency key once the network is back
                // (see src/offline/outbox.ts and useOfflineQueueSync).
                await enqueueAction({
                    kind: "internal_message",
                    method: "POST",
                    url,
                    body: { content },
                    tenantId: String(tenant.id),
                    userId: user?.id ? String(user.id) : null,
                });
                return { queued: true };
            }
        },
        onSuccess: (_, variables) => {
            queryClient.invalidateQueries({ queryKey: ["messages", variables.conversationId] });
            queryClient.invalidateQueries({ queryKey: ["conversations"] });
        },
    });
};

export const useCreateConversation = () => {
    const queryClient = useQueryClient();
    return useMutation({
        mutationFn: async ({ recipientId, subject, message }: { recipientId: string; subject?: string; message: string }) => {
            const response = await apiClient.post("/communication/conversations/", { 
                recipient_id: recipientId, 
                initial_message: message 
            });
            return response.data;
        },
        onSuccess: () => {
            queryClient.invalidateQueries({ queryKey: ["conversations"] });
            toast.success("Conversation créée");
        },
    });
};

export interface WhatsAppThread {
    id: string;
    status: string;
    parent_name: string | null;
    // Masked WhatsApp number for a sender we couldn't match to a parent
    // account (never the full number) — lets the inbox tell two different
    // unknown senders apart instead of showing "Numéro inconnu" for both.
    external_sender_masked?: string | null;
    student_name: string | null;
    last_message: string | null;
    last_message_direction: "INBOUND" | "OUTBOUND" | null;
    last_message_at: string | null;
    updated_at: string | null;
}

export interface WhatsAppThreadMessage {
    id: string;
    direction: "INBOUND" | "OUTBOUND";
    sender_type: string;
    body: string;
    status: string;
    created_at: string | null;
}

export const useWhatsAppThreads = () => {
    return useQuery({
        queryKey: ["whatsapp-threads"],
        queryFn: async () => {
            const response = await apiClient.get<WhatsAppThread[]>("/communication/whatsapp-threads/");
            return response.data;
        },
        refetchInterval: 30000,
    });
};

export const useWhatsAppThreadMessages = (threadId: string | null) => {
    return useQuery({
        queryKey: ["whatsapp-thread-messages", threadId],
        queryFn: async () => {
            if (!threadId) return [];
            const response = await apiClient.get<WhatsAppThreadMessage[]>(
                `/communication/whatsapp-threads/${threadId}/messages/`,
            );
            return response.data;
        },
        enabled: !!threadId,
        refetchInterval: 15000,
    });
};

export const useReplyWhatsApp = () => {
    const queryClient = useQueryClient();
    const { user } = useAuth();
    const { tenant } = useTenant();
    return useMutation({
        mutationFn: async ({ threadId, body }: { threadId: string; body: string }) => {
            const url = `/communication/conversations/${threadId}/reply-whatsapp/`;
            try {
                const response = await apiClient.post(url, { body });
                return { ...response.data, queued: false };
            } catch (error) {
                if (!isNetworkError(error) || !tenant?.id) throw error;
                // Offline fallback — the reply is saved locally and replayed
                // once the network is back (see src/offline/outbox.ts);
                // dedupeKey means editing-and-resending the same thread's
                // draft before it syncs replaces the earlier draft rather
                // than queuing both.
                await enqueueAction({
                    kind: "whatsapp_reply",
                    method: "POST",
                    url,
                    body: { body },
                    dedupeKey: `whatsapp-reply:${threadId}`,
                    tenantId: String(tenant.id),
                    userId: user?.id ? String(user.id) : null,
                });
                return { thread_id: threadId, status: "QUEUED_OFFLINE", queued: true };
            }
        },
        onSuccess: (data, variables) => {
            queryClient.invalidateQueries({ queryKey: ["whatsapp-thread-messages", variables.threadId] });
            queryClient.invalidateQueries({ queryKey: ["whatsapp-threads"] });
            if (data.queued) {
                toast.info("Hors ligne — la réponse sera envoyée automatiquement au retour du réseau.");
            }
        },
        onError: (error: any) => {
            toast.error("Erreur lors de l'envoi : " + (error.response?.data?.detail || error.message));
        },
    });
};

export const useUnreadCount = () => {
    return useQuery({
        queryKey: ["unread-messages-count"],
        queryFn: async () => {
            const response = await apiClient.get("/communication/messaging/unread-count/");
            return response.data;
        },
        refetchInterval: 30000, // Poll every 30 seconds
    });
};
