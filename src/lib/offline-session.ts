/**
 * Résumé de session gardé sur l'appareil, pour ouvrir l'application sans
 * réseau (FINAL99 V15, essai hors connexion réel du 2026-12-16).
 *
 * Au démarrage, AuthContext redemande le profil (/users/me/) ; sans réseau,
 * il ne savait plus qui était connecté et renvoyait vers la page de
 * connexion, même avec un jeton valide sur l'appareil.
 *
 * Règles :
 * - écrit seulement à partir d'une réponse réelle du serveur ;
 * - ne contient ni mot de passe ni jeton : identifiant, rôles, établissement,
 *   nom affiché ;
 * - relu seulement si le jeton présent appartient au même utilisateur
 *   (`sub` du JWT) et si le résumé a moins de SESSION_MAX_AGE_DAYS ;
 * - le serveur reste seul juge : au retour du réseau, le profil est
 *   redemandé et un refus 401 déconnecte comme avant ;
 * - effacé à la déconnexion (clearAuth).
 */

const STORAGE_KEY = "schoolflow:offline-session";
/** Même borne que SESSION_MAX_AGE_DAYS côté serveur (backend/app/core/config.py). */
export const OFFLINE_SESSION_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;

/** Réponse de /users/me/ réduite au strict nécessaire à l'affichage. */
export interface OfflineProfileData {
  user: { id: string; email?: string; must_change_password?: boolean };
  roles: string[];
  tenant: Record<string, unknown> | null;
  profile: {
    first_name?: string;
    last_name?: string;
    avatar_url?: string;
    created_at?: string;
    updated_at?: string;
    must_change_password?: boolean;
  } | null;
  must_change_password?: boolean;
}

interface StoredSession {
  v: 1;
  savedAt: number;
  data: OfflineProfileData;
}

/** `sub` du JWT, sans vérification de signature : sert seulement à refuser
 * un résumé qui appartiendrait à un autre utilisateur que le jeton présent. */
export function tokenSubject(token: string | null | undefined): string | null {
  if (!token) return null;
  const part = token.split(".")[1];
  if (!part) return null;
  try {
    const json = atob(part.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(part.length / 4) * 4, "="));
    const sub = (JSON.parse(json) as { sub?: unknown }).sub;
    return typeof sub === "string" && sub ? sub : null;
  } catch {
    return null;
  }
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any -- réponse /users/me/ non typée (comme applyProfileData)
export function saveOfflineSession(me: any): void {
  if (!me?.user?.id) return;
  const p = me.profile ?? null;
  const data: OfflineProfileData = {
    user: { id: String(me.user.id), email: me.user.email, must_change_password: me.user.must_change_password },
    roles: Array.isArray(me.roles) ? me.roles.map(String) : [],
    tenant: me.tenant ?? null,
    profile: p
      ? {
          first_name: p.first_name,
          last_name: p.last_name,
          avatar_url: p.avatar_url,
          created_at: p.created_at,
          updated_at: p.updated_at,
          must_change_password: p.must_change_password,
        }
      : null,
    must_change_password: me.must_change_password,
  };
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ v: 1, savedAt: Date.now(), data } satisfies StoredSession));
  } catch (error) {
    console.warn("[offline] résumé de session non enregistré", error);
  }
}

/** Résumé utilisable pour ce jeton, ou null. Un résumé périmé ou d'un autre
 * utilisateur est effacé. */
export function loadOfflineSession(token: string | null | undefined, now = Date.now()): OfflineProfileData | null {
  let stored: StoredSession | null = null;
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    stored = raw ? (JSON.parse(raw) as StoredSession) : null;
  } catch {
    stored = null;
  }
  if (!stored || stored.v !== 1 || !stored.data?.user?.id) return null;
  const sub = tokenSubject(token);
  if (!sub || sub !== stored.data.user.id || now - stored.savedAt > OFFLINE_SESSION_MAX_AGE_MS) {
    clearOfflineSession();
    return null;
  }
  return stored.data;
}

export function clearOfflineSession(): void {
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch {
    // stockage indisponible : rien à effacer
  }
}

/** Erreur « serveur injoignable » : pas de réponse (hors ligne, DNS, délai)
 * ou passerelle en panne. Jamais un refus du serveur (401, 403…). */
export function isUnreachableError(error: unknown): boolean {
  const err = error as { response?: { status?: number }; request?: unknown } | null;
  if (!err || typeof err !== "object") return false;
  if (!err.response) return "request" in err || (typeof navigator !== "undefined" && !navigator.onLine);
  return [502, 503, 504].includes(err.response.status ?? 0);
}
