/**
 * Outbox operations — enqueue/read/flush the IndexedDB offline queue
 * (Phase 6, WhatsApp/offline hardening brief).
 *
 * Règles de sécurité (issue #23, préservées depuis l'ancienne file
 * localStorage) :
 * - chaque entrée est liée à un utilisateur + tenant ; au flush, seules
 *   celles du tenant ET de l'utilisateur courants sont envoyées — les
 *   autres sont conservées, jamais envoyées ni supprimées en silence (O4,
 *   O5, lot hors-ligne n°2) ;
 * - la file est purgée au logout (auth:clear-cache) ;
 * - taille bornée (cap) : quand la file est pleine de saisies non envoyées,
 *   une nouvelle saisie est REFUSÉE (OfflineQueueFullError, visible) au lieu
 *   d'effacer les plus anciennes (O3) ;
 * - un envoi interrompu (statut SYNCING laissé par un onglet fermé ou une
 *   coupure) est remis en attente au démarrage (O2) : sans risque, la même
 *   idempotencyKey est renvoyée.
 *
 * Nouveau vs. l'ancienne file : chaque action porte une idempotencyKey
 * stable, envoyée en en-tête X-Idempotency-Key à chaque tentative — un
 * flush rejoué après une coupure réseau en plein envoi ne peut plus créer
 * deux fois la même présence côté serveur (voir app/core/idempotency.py).
 */
import { apiClient } from "@/api/client";
import { offlineDb, type OfflineAction } from "./db";

export const OFFLINE_QUEUE_CAP = 200;

/** File pleine de saisies non envoyées : la nouvelle saisie est refusée. */
export class OfflineQueueFullError extends Error {
  constructor() {
    super(
      `File hors ligne pleine (${OFFLINE_QUEUE_CAP} saisies non envoyées). ` +
        "Reconnectez-vous au réseau pour les envoyer avant d'en saisir d'autres.",
    );
    this.name = "OfflineQueueFullError";
  }
}

export interface FlushResult {
  sent: number;
  rejected: OfflineAction[];
  remaining: number;
}

/** Erreur axios sans réponse HTTP = problème réseau (offline, DNS, timeout). */
export function isNetworkError(error: unknown): boolean {
  const err = error as { response?: unknown; request?: unknown } | null;
  return !!err && typeof err === "object" && "request" in (err as object) && !err.response;
}

function newId(): string {
  return crypto.randomUUID();
}

// La file est rejouée dans l'ordre d'insertion (voir flushOfflineQueue),
// trié sur createdAt — un simple `new Date().toISOString()` n'a qu'une
// résolution milliseconde. Deux enqueueAction() dans le même tick (ex :
// marquer plusieurs élèves présents d'affilée, hors-ligne) peuvent
// obtenir le même createdAt, rendant l'ordre de rejeu non déterministe
// (constaté en CI : src/offline/__tests__/outbox.test.ts échouait de
// façon intermittente, sur des assertions différentes selon l'ordre
// gagnant). Horloge monotone : garantit createdAt strictement croissant
// au sein d'une même session d'onglet, sans changer le format stocké
// (toujours une chaîne ISO valide).
let _lastCreatedAtMs = 0;
function monotonicIsoNow(): string {
  const ms = Math.max(Date.now(), _lastCreatedAtMs + 1);
  _lastCreatedAtMs = ms;
  return new Date(ms).toISOString();
}

/** Full history — every status, including resolved (SYNCED/REJECTED) rows
 * still within their retention window. Use this for a "brouillons"/drafts
 * UI that must show PENDING/SYNCING/SYNCED/REJECTED, not just what's left
 * to send. */
export async function getQueuedActions(): Promise<OfflineAction[]> {
  return offlineDb.offline_actions.orderBy("createdAt").toArray();
}

/** Rows terminally rejected by the server (including 409 conflicts) —
 * kept after a flush instead of being silently deleted, so the UI can
 * surface them instead of a draft just vanishing without explanation. */
export async function getRejectedActions(): Promise<OfflineAction[]> {
  return offlineDb.offline_actions.where("status").equals("REJECTED").toArray();
}

/** Work still to be attempted — excludes SYNCED/REJECTED (terminal), so a
 * caller like useOfflineQueueSync can tell "nothing left to try" apart
 * from "there's unresolved history sitting around". */
export async function queueLength(): Promise<number> {
  return offlineDb.offline_actions.where("status").equals("PENDING").count();
}

const RESOLVED_RETENTION_MS = 24 * 60 * 60 * 1000; // keep SYNCED/REJECTED visible for 24h

async function pruneOldResolvedActions(): Promise<void> {
  const cutoff = new Date(Date.now() - RESOLVED_RETENTION_MS).toISOString();
  await offlineDb.offline_actions
    .where("status").anyOf("SYNCED", "REJECTED")
    .and((a) => a.createdAt < cutoff)
    .delete();
}

export async function enqueueAction(
  action: Pick<OfflineAction, "kind" | "method" | "url" | "body" | "dedupeKey" | "tenantId" | "userId">,
): Promise<OfflineAction> {
  const now = monotonicIsoNow();
  const entry: OfflineAction = {
    ...action,
    id: newId(),
    idempotencyKey: newId(),
    status: "PENDING",
    retryCount: 0,
    createdAt: now,
    lastAttemptAt: null,
    syncedAt: null,
  };

  await offlineDb.transaction("rw", offlineDb.offline_actions, async () => {
    if (entry.dedupeKey) {
      // A new action with the same dedupeKey replaces the previous one —
      // the idempotencyKey is regenerated too, since this is a genuinely
      // new payload (e.g. a corrected attendance status), not a retry.
      await offlineDb.offline_actions.where("dedupeKey").equals(entry.dedupeKey).delete();
    }
    // Place libérée d'abord sur l'historique déjà tranché (SYNCED/REJECTED),
    // jamais sur une saisie en attente (O3).
    const total = await offlineDb.offline_actions.count();
    if (total >= OFFLINE_QUEUE_CAP) {
      const resolved = await offlineDb.offline_actions
        .where("status").anyOf("SYNCED", "REJECTED")
        .sortBy("createdAt");
      const excess = total - OFFLINE_QUEUE_CAP + 1;
      await offlineDb.offline_actions.bulkDelete(resolved.slice(0, excess).map((a) => a.id));
    }
    const unsent = await offlineDb.offline_actions.where("status").anyOf("PENDING", "SYNCING").count();
    if (unsent >= OFFLINE_QUEUE_CAP) {
      throw new OfflineQueueFullError();
    }
    await offlineDb.offline_actions.add(entry);
  });

  return entry;
}

/** O2 : remet en attente les envois interrompus (SYNCING orphelins). À
 * appeler au démarrage, avant tout envoi. Renvoie le nombre d'actions
 * reprises. */
export async function recoverInterruptedActions(): Promise<number> {
  return offlineDb.offline_actions.where("status").equals("SYNCING").modify({ status: "PENDING" });
}

/** Purge complète (logout / changement d'utilisateur). */
export async function clearOfflineQueue(): Promise<void> {
  await offlineDb.offline_actions.clear();
}

// Seule option transmise au rejeu : l'en-tête d'idempotence. Un type
// précis (et non unknown) permet d'y passer l'instance axios apiClient.
export type HttpRequestConfig = { headers: Record<string, string> };

export type HttpClient = {
  post: (url: string, body?: unknown, config?: HttpRequestConfig) => Promise<unknown>;
  patch: (url: string, body?: unknown, config?: HttpRequestConfig) => Promise<unknown>;
  put: (url: string, body?: unknown, config?: HttpRequestConfig) => Promise<unknown>;
};

/**
 * Rejoue la file séquentiellement (ordre d'insertion), sur les brouillons
 * encore PENDING uniquement.
 *
 * - succès → statut SYNCED (visible, pas supprimée immédiatement) ;
 * - 409 (conflit d'idempotence — même clé, contenu différent) → statut
 *   REJECTED avec `conflict: true`, affiché distinctement de tout autre
 *   refus serveur ;
 * - autre réponse 4xx/5xx → statut REJECTED (le serveur a tranché,
 *   abandonné définitivement, mais gardé visible) ;
 * - erreur réseau → repasse en PENDING, on s'arrête là, le reste attend
 *   le prochain flush ;
 * - tenant ou utilisateur différent du contexte courant (ou contexte
 *   inconnu) → jamais envoyée, mais conservée en attente (O4/O5) : elle
 *   partira quand son auteur sera de retour dans cet établissement, ou sera
 *   purgée à la déconnexion.
 */
export async function flushOfflineQueue(
  currentTenantId: string | null | undefined,
  client: HttpClient = apiClient,
  currentUserId: string | null = null,
  onSynced?: (action: OfflineAction, response: unknown) => void | Promise<void>,
): Promise<FlushResult> {
  await pruneOldResolvedActions();

  const queue = await offlineDb.offline_actions.where("status").equals("PENDING").sortBy("createdAt");
  if (queue.length === 0) return { sent: 0, rejected: [], remaining: 0 };

  const rejected: OfflineAction[] = [];
  let sent = 0;
  let remaining = queue.length;

  for (const action of queue) {
    const otherTenant = !currentTenantId || action.tenantId !== currentTenantId;
    const otherUser = !!currentUserId && !!action.userId && action.userId !== currentUserId;
    if (otherTenant || otherUser) {
      // Autre contexte : jamais envoyé ici, mais conservé (O4/O5).
      continue;
    }

    await offlineDb.offline_actions.update(action.id, {
      status: "SYNCING",
      lastAttemptAt: new Date().toISOString(),
    });

    const config: HttpRequestConfig = { headers: { "X-Idempotency-Key": action.idempotencyKey } };
    try {
      let response: unknown;
      if (action.method === "POST") response = await client.post(action.url, action.body, config);
      else if (action.method === "PATCH") response = await client.patch(action.url, action.body, config);
      else response = await client.put(action.url, action.body, config);
      sent += 1;
      remaining -= 1;
      await offlineDb.offline_actions.update(action.id, {
        status: "SYNCED",
        syncedAt: new Date().toISOString(),
        error: undefined,
        httpStatus: undefined,
      });
      if (onSynced) {
        // The write is already acknowledged and persisted as SYNCED. A UI
        // callback must never turn a successful business operation into a
        // retry merely because rendering its receipt failed.
        try {
          await onSynced(action, response);
        } catch (callbackError) {
          console.error("Offline sync receipt callback failed", callbackError);
        }
      }
    } catch (error) {
      if (isNetworkError(error)) {
        // Toujours hors ligne : on repasse en PENDING et on s'arrête ici —
        // celle-ci et les suivantes attendent le prochain flush.
        await offlineDb.offline_actions.update(action.id, { status: "PENDING" });
        break;
      }
      // Le serveur a refusé (validation, permission, conflit) : abandonné
      // définitivement, mais gardé visible sous statut REJECTED — jamais
      // supprimé silencieusement.
      const status = (error as { response?: { status?: number } })?.response?.status;
      const isConflict = status === 409;
      remaining -= 1;
      await offlineDb.offline_actions.update(action.id, {
        status: "REJECTED",
        conflict: isConflict,
        httpStatus: status,
        error: isConflict
          ? "Conflit : cette donnée a déjà été synchronisée avec un contenu différent."
          : `Refusé par le serveur (${status ?? "erreur"}).`,
      });
      rejected.push({ ...action, status: "REJECTED", conflict: isConflict });
    }
  }

  return { sent, rejected, remaining };
}
