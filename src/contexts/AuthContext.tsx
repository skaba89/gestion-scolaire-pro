import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import axios from "axios";
import { apiClient, TOKEN_STORAGE_KEY } from "@/api/client";
import { toast } from "sonner";
import {
  countUnsyncedOfflineWork,
  flushBeforeLogout,
  forgetKeptOfflineWork,
  markOfflineWorkKeptFor,
  settleKeptOfflineWork,
} from "@/offline/purge";
import {
  clearOfflineSession,
  isUnreachableError,
  loadOfflineSession,
  saveOfflineSession,
  tokenSubject,
} from "@/lib/offline-session";
import type { AppRole, Profile, Tenant } from "@/lib/types";

type AuthenticatedUser = {
  id: string;
  email?: string;
  metadata: Record<string, unknown>;
  audience: string;
  createdAt: string;
};

type AuthContextType = {
  user: AuthenticatedUser | null;
  session: null;
  profile: Profile | null;
  roles: AppRole[];
  tenant: Tenant | null;
  isLoading: boolean;
  mustChangePassword: boolean;
  isMfaVerified: boolean;
  signIn: (email: string, password: string, tenantId?: string | null) => Promise<{ error: Error | null; profileData?: any; mfaRequired?: boolean; mfaToken?: string; mfaSetupRequired?: boolean; mfaSetupToken?: string }>;
  completeMfaLogin: (mfaToken: string, code: string, tenantId?: string | null) => Promise<{ error: Error | null; profileData?: unknown }>;
  startMfaSetup: (mfaSetupToken: string) => Promise<{ error: Error | null; secret?: string; uri?: string }>;
  completeMfaSetup: (mfaSetupToken: string, code: string, tenantId?: string | null) => Promise<{ error: Error | null; profileData?: unknown }>;
  verifyMfa: (token: string) => Promise<{ success: boolean; error?: string }>;
  signUp: (email: string, password: string, metadata?: unknown) => Promise<{ error: Error | null }>;
  signOut: () => Promise<void>;
  refreshToken: () => Promise<boolean>;
  signOutAllDevices: () => Promise<void>;
  hasRole: (role: AppRole) => boolean;
  isAdmin: () => boolean;
  isSuperAdmin: () => boolean;
  refreshProfile: () => Promise<void>;
};

const AuthContext = createContext<AuthContextType | undefined>(undefined);

function toAuthenticatedUser(user: { id: string; email?: string }): AuthenticatedUser {
  return {
    id: user.id,
    email: user.email,
    metadata: {},
    audience: "authenticated",
    createdAt: new Date().toISOString(),
  };
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const navigate = useNavigate();
  const [user, setUser] = useState<AuthenticatedUser | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [roles, setRoles] = useState<AppRole[]>([]);
  const [tenant, setTenant] = useState<Tenant | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [mustChangePassword, setMustChangePassword] = useState(false);
  const [isMfaVerified, setIsMfaVerified] = useState(false);
  // Utilisateur courant, lisible depuis les gestionnaires d'événements.
  const userIdRef = useRef<string | null>(null);
  // Session reprise du résumé hors ligne : à revérifier au retour du réseau.
  const offlineRestoredRef = useRef(false);

  const clearAuth = useCallback(() => {
    clearOfflineSession();
    offlineRestoredRef.current = false;
    setUser(null);
    setProfile(null);
    setRoles([]);
    setTenant(null);
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    // Stale last_tenant_id would otherwise survive logout and get reused as
    // a fallback tenant context for whichever account logs in next.
    localStorage.removeItem("last_tenant_id");
    // Signal React Query to clear all cached data on logout
    window.dispatchEvent(new CustomEvent('auth:clear-cache'));
  }, []);

  const applyProfileData = useCallback((data: any, { fromServer = true }: { fromServer?: boolean } = {}) => {
    userIdRef.current = data.user?.id ? String(data.user.id) : null;
    setUser(data.user ? toAuthenticatedUser(data.user) : null);
    setRoles((data.roles || []) as AppRole[]);
    setTenant((data.tenant || null) as Tenant | null);

    // Read must_change_password from profile or user metadata
    const needsPasswordChange = data.profile?.must_change_password
      || data.user?.must_change_password
      || data.must_change_password
      || false;
    setMustChangePassword(!!needsPasswordChange);

    // SECURITY (national-readiness audit, 2026-09): a full profile is only
    // ever loaded here after signIn()/completeMfaLogin() has obtained a
    // real access token — and the backend now only issues that token once
    // any required second factor has already been verified server-side
    // (see /auth/login/ and /mfa/login/verify/). By the time applyProfileData
    // runs, MFA (if required for this account) has already passed, so this
    // flag is always true; it's kept only for ProtectedRoute's existing
    // TwoFactorChallenge gate, which this flow makes structurally dead code
    // rather than something a caller still needs to satisfy.
    setIsMfaVerified(true);

    if (data.profile && data.user) {
      setProfile({
        id: data.user.id,
        tenant_id: data.tenant?.id,
        email: data.user.email,
        first_name: data.profile.first_name,
        last_name: data.profile.last_name,
        avatar_url: data.profile.avatar_url,
        is_current: true,
        created_at: data.profile.created_at || data.user.created_at || new Date().toISOString(),
        updated_at: data.profile.updated_at || new Date().toISOString(),
      });
    } else {
      setProfile(null);
    }

    if (data.tenant?.id) {
      localStorage.setItem("last_tenant_id", data.tenant.id);
    }
    // Résumé pour ouvrir l'application sans réseau (V15) : seulement à partir
    // d'une réponse du serveur, jamais d'un résumé relu (sa date ne doit pas
    // être prolongée hors ligne).
    if (fromServer) saveOfflineSession(data);
  }, []);

  // Fin de session NON voulue (jeton refusé, prolongation impossible) : les
  // saisies hors ligne non envoyées sont gardées pour leur auteur au lieu
  // d'être effacées en silence (voir offline/purge.ts).
  const endExpiredSession = useCallback(() => {
    const token = localStorage.getItem(TOKEN_STORAGE_KEY) || sessionStorage.getItem(TOKEN_STORAGE_KEY);
    const owner = userIdRef.current ?? tokenSubject(token);
    if (owner) markOfflineWorkKeptFor(owner);
    clearAuth();
    void countUnsyncedOfflineWork()
      .then((kept) => {
        if (kept > 0) {
          toast.warning(
            `Session expirée : ${kept} saisie(s) hors ligne gardée(s) sur cet appareil. Reconnectez-vous avec le même compte pour les envoyer.`,
          );
        }
      })
      .catch(() => {});
  }, [clearAuth]);

  // Reconnexion après une session expirée : les saisies gardées partent si
  // c'est le même compte, sinon elles sont effacées (jamais envoyées sous un
  // autre nom) et l'utilisateur est prévenu.
  const settleKeptWork = useCallback(async (userId: unknown) => {
    if (typeof userId !== "string" && typeof userId !== "number") return;
    try {
      const erased = await settleKeptOfflineWork(String(userId));
      if (erased > 0) {
        toast.warning(`${erased} saisie(s) hors ligne d'un autre compte effacée(s) de cet appareil.`);
      }
    } catch (error) {
      console.error("[Auth] Traitement des saisies hors ligne gardées impossible", error);
    }
  }, []);

  const refreshProfile = useCallback(async () => {
    const token = localStorage.getItem(TOKEN_STORAGE_KEY) || sessionStorage.getItem(TOKEN_STORAGE_KEY);
    if (!token) {
      clearAuth();
      return;
    }

    try {
      const response = await apiClient.get("/users/me/");
      offlineRestoredRef.current = false;
      applyProfileData(response.data);
    } catch (error: any) {
      console.error("Profile refresh failed", error);
      // Only clear auth on explicit 401 (token expired/invalid).
      // For network errors or server errors, keep the token so the user
      // retains their session when connectivity is restored.
      if (error?.response?.status === 401) {
        endExpiredSession();
        return;
      }
      // Serveur injoignable (hors ligne, passerelle en panne) : reprendre le
      // résumé de session de l'appareil s'il appartient au titulaire du jeton
      // (V15). Il sera revérifié au retour du réseau.
      if (isUnreachableError(error) && !userIdRef.current) {
        const snapshot = loadOfflineSession(token);
        if (snapshot) {
          offlineRestoredRef.current = true;
          applyProfileData(snapshot, { fromServer: false });
        }
      }
      // For transient errors (network, 500, etc.), keep existing session
    }
  }, [applyProfileData, clearAuth, endExpiredSession]);

  // Session reprise hors ligne : dès le retour du réseau, le serveur
  // redevient seul juge (un 401 déconnecte, en gardant les saisies).
  useEffect(() => {
    const onOnline = () => {
      if (offlineRestoredRef.current) void refreshProfile();
    };
    window.addEventListener("online", onOnline);
    return () => window.removeEventListener("online", onOnline);
  }, [refreshProfile]);

  useEffect(() => {
    const bootstrap = async () => {
      setIsLoading(true);
      try {
        await refreshProfile();
      } finally {
        setIsLoading(false);
      }
    };
    bootstrap();
  }, [refreshProfile]);

  // Listen for auth:logout events from the API interceptor (outside React tree)
  useEffect(() => {
    const handleAuthLogout = (event: Event) => {
      endExpiredSession();
      // Use the redirect path from the event detail, or default to /auth
      const customEvent = event as CustomEvent<{ redirectPath?: string }>;
      const redirectPath = customEvent.detail?.redirectPath || '/auth';
      navigate(redirectPath, { replace: true });
    };
    window.addEventListener('auth:logout', handleAuthLogout);
    return () => window.removeEventListener('auth:logout', handleAuthLogout);
  }, [endExpiredSession, navigate]);

  const signIn = useCallback(async (email: string, password: string, tenantId?: string | null) => {
    try {
      setIsLoading(true);
      const body = new URLSearchParams();
      body.set("username", email);
      body.set("password", password);

      const headers: Record<string, string> = {
        "Content-Type": "application/x-www-form-urlencoded",
      };

      // Tenant-branded login pages must tell the backend which tenant context
      // to authenticate against. Without this header, duplicate emails across
      // tenants or tenant-scoped admins can be rejected with 401.
      if (tenantId) {
        headers["X-Tenant-ID"] = tenantId;
        localStorage.setItem("last_tenant_id", tenantId);
      }

      const response = await apiClient.post("/auth/login/", body, { headers });

      // SECURITY (national-readiness audit, 2026-09): when the account has
      // MFA enabled, /auth/login/ no longer returns a usable access token
      // directly — it returns a short-lived mfa_token that must be
      // exchanged for the real session via completeMfaLogin() once the
      // caller has verified a TOTP/backup code. Nothing is stored yet.
      if (response.data?.mfa_required) {
        setIsLoading(false);
        return { error: null, mfaRequired: true, mfaToken: response.data.mfa_token };
      }
      // Privileged account without MFA while the platform enforces it: the
      // mfa_setup_token only allows enrolling a TOTP factor (startMfaSetup /
      // completeMfaSetup), which then opens the session.
      if (response.data?.mfa_setup_required) {
        setIsLoading(false);
        return { error: null, mfaSetupRequired: true, mfaSetupToken: response.data.mfa_setup_token };
      }

      const token = response.data?.access_token;
      if (!token) {
        throw new Error("No access token returned by API");
      }
      localStorage.setItem(TOKEN_STORAGE_KEY, token);
      const profileResponse = await apiClient.get("/users/me/", tenantId ? { headers: { "X-Tenant-ID": tenantId } } : undefined);
      await settleKeptWork(profileResponse.data?.user?.id);
      applyProfileData(profileResponse.data);
      return { error: null, profileData: profileResponse.data };
    } catch (error: any) {
      clearAuth();
      // Enrich error with backend detail for better diagnostics
      const detail = error?.response?.data?.detail || error?.response?.data?.message;
      const status = error?.response?.status;
      const url = error?.config?.url;
      const msg = detail
        ? `${detail} (HTTP ${status} on ${url})`
        : (error instanceof Error ? error.message : "Authentication failed");
      return { error: new Error(msg) };
    } finally {
      setIsLoading(false);
    }
  }, [clearAuth, applyProfileData, settleKeptWork]);

  // Exchanges a pre-session token + a code for the real session (shared by
  // the login challenge and the forced enrollment).
  const exchangeCodeForSession = useCallback(async (endpoint: string, payload: Record<string, string>, tenantId?: string | null) => {
    try {
      setIsLoading(true);
      const response = await apiClient.post(endpoint, payload);

      if (response.data?.valid === false) {
        return { error: new Error("Code invalide") };
      }

      const token = response.data?.access_token;
      if (!token) {
        throw new Error("No access token returned by API");
      }
      localStorage.setItem(TOKEN_STORAGE_KEY, token);
      const profileResponse = await apiClient.get("/users/me/", tenantId ? { headers: { "X-Tenant-ID": tenantId } } : undefined);
      await settleKeptWork(profileResponse.data?.user?.id);
      applyProfileData(profileResponse.data);
      return { error: null, profileData: profileResponse.data };
    } catch (error: unknown) {
      const detail = axios.isAxiosError<{ detail?: string; message?: string }>(error)
        ? error.response?.data?.detail || error.response?.data?.message
        : undefined;
      return { error: new Error(detail || "Code invalide ou expiré") };
    } finally {
      setIsLoading(false);
    }
  }, [applyProfileData, settleKeptWork]);

  const completeMfaLogin = useCallback(
    (mfaToken: string, code: string, tenantId?: string | null) =>
      exchangeCodeForSession("/mfa/login/verify/", { mfa_token: mfaToken, code }, tenantId),
    [exchangeCodeForSession],
  );

  const startMfaSetup = useCallback(async (mfaSetupToken: string) => {
    try {
      const response = await apiClient.post<{ secret: string; uri: string }>("/mfa/setup/enroll/", { mfa_token: mfaSetupToken });
      return { error: null, secret: response.data.secret, uri: response.data.uri };
    } catch (error: unknown) {
      const detail = axios.isAxiosError<{ detail?: string }>(error) ? error.response?.data?.detail : undefined;
      return { error: new Error(detail || "Impossible de démarrer l'activation de la MFA") };
    }
  }, []);

  const completeMfaSetup = useCallback(
    (mfaSetupToken: string, code: string, tenantId?: string | null) =>
      exchangeCodeForSession("/mfa/setup/verify/", { mfa_token: mfaSetupToken, code }, tenantId),
    [exchangeCodeForSession],
  );

  const signUp = useCallback(async (email: string, password: string, metadata?: unknown) => {
    try {
      await apiClient.post('/auth/register/', { email, password, ...(metadata && typeof metadata === 'object' ? metadata : {}) });
      return { error: null };
    } catch (error) {
      return { error: error instanceof Error ? error : new Error("Registration failed") };
    }
  }, []);

  // Avant la purge des données hors ligne (auth:clear-cache) : envoyer ce qui
  // peut l'être tant que le jeton est valide, puis prévenir de ce qui sera
  // perdu au lieu de le supprimer en silence.
  const sendOfflineWorkBeforeLogout = useCallback(async (): Promise<number> => {
    try {
      return await flushBeforeLogout(tenant?.id ? String(tenant.id) : null);
    } catch (error) {
      console.error("[Auth] Envoi des saisies hors ligne avant déconnexion impossible", error);
      return 0;
    }
  }, [tenant?.id]);

  const warnLostOfflineWork = (lost: number) => {
    if (lost > 0) {
      toast.warning(
        `${lost} saisie(s) hors ligne non synchronisée(s) supprimée(s) de cet appareil à la déconnexion.`,
      );
    }
  };

  const signOut = useCallback(async () => {
    const lost = await sendOfflineWorkBeforeLogout();
    forgetKeptOfflineWork(); // déconnexion voulue : rien ne survit (purge complète)
    try {
      await apiClient.post("/auth/logout/");
    } catch {
      // Server logout failed, continue with local cleanup
    }
    clearAuth();
    warnLostOfflineWork(lost);
  }, [clearAuth, sendOfflineWorkBeforeLogout]);

  const refreshToken = useCallback(async () => {
    try {
      const token = localStorage.getItem(TOKEN_STORAGE_KEY) || sessionStorage.getItem(TOKEN_STORAGE_KEY);
      if (!token) return false;

      const response = await apiClient.post("/auth/refresh/");
      const newToken = response.data?.access_token;
      if (newToken) {
        localStorage.setItem(TOKEN_STORAGE_KEY, newToken);
        return true;
      }
      return false;
    } catch {
      endExpiredSession();
      return false;
    }
  }, [endExpiredSession]);

  const signOutAllDevices = useCallback(async () => {
    const lost = await sendOfflineWorkBeforeLogout();
    forgetKeptOfflineWork(); // déconnexion voulue : rien ne survit (purge complète)
    try {
      await apiClient.post("/auth/logout-all/");
    } catch {
      // Server call failed, still clear local state
    }
    clearAuth();
    warnLostOfflineWork(lost);
  }, [clearAuth, sendOfflineWorkBeforeLogout]);

  const verifyMfa = useCallback(async (token: string) => {
    try {
      // A wrong or expired code is a 200 with {valid: false}, not an HTTP
      // error: only an explicit valid === true counts as verified.
      const { data } = await apiClient.post<{ valid?: boolean }>('/mfa/otp/verify/', { code: token });
      if (data?.valid !== true) {
        return { success: false, error: 'Code invalide' };
      }
      setIsMfaVerified(true);
      return { success: true };
    } catch {
      return { success: false, error: 'Code invalide' };
    }
  }, []);
  const hasRole = useCallback((role: AppRole) => roles.includes(role), [roles]);
  const isAdmin = useCallback(
    () => roles.some((role) => ["SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR"].includes(role)),
    [roles],
  );
  const isSuperAdmin = useCallback(() => roles.includes("SUPER_ADMIN"), [roles]);

  const value = useMemo(
    () => ({
      user,
      session: null,
      profile,
      roles,
      tenant,
      isLoading,
      mustChangePassword,
      isMfaVerified,
      signIn,
      completeMfaLogin,
      startMfaSetup,
      completeMfaSetup,
      verifyMfa,
      signUp,
      signOut,
      refreshToken,
      signOutAllDevices,
      hasRole,
      isAdmin,
      isSuperAdmin,
      refreshProfile,
    }),
    [
      user,
      profile,
      roles,
      tenant,
      isLoading,
      mustChangePassword,
      isMfaVerified,
      signIn,
      completeMfaLogin,
      startMfaSetup,
      completeMfaSetup,
      verifyMfa,
      signUp,
      signOut,
      refreshToken,
      signOutAllDevices,
      hasRole,
      isAdmin,
      isSuperAdmin,
      refreshProfile,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
}
