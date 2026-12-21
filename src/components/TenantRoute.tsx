import { useEffect, useState } from "react";
import { useParams, Navigate, useLocation } from "react-router-dom";
import { ownTenantPath } from "@/lib/tenant-path";
import { useAuth } from "@/contexts/AuthContext";
import { useTenant } from "@/contexts/TenantContext";
import { usePublicTenant } from "@/hooks/usePublicTenant";
import { Skeleton } from "@/components/ui/skeleton";
import { SubscriptionGate } from "@/components/SubscriptionGate";
import type { Tenant } from "@/lib/types";

function TenantSkeleton() {
    return (
        <div className="flex items-center justify-center min-h-screen bg-background">
            <div className="space-y-4 w-full max-w-md p-8">
                <Skeleton className="h-8 w-3/4 mx-auto" />
                <Skeleton className="h-4 w-full" />
                <Skeleton className="h-4 w-5/6" />
                <Skeleton className="h-32 w-full" />
            </div>
        </div>
    );
}

/**
 * Met dans le contexte l'établissement de l'adresse, et ne rend les écrans qu'une fois le contexte
 * aligné sur elle (TENANT-CONTEXT-01) :
 * - l'établissement du compte connecté : sa fiche complète (réglages compris), jamais la fiche publique ;
 * - tout autre établissement : sa fiche publique.
 * L'alignement est vérifié à chaque rendu : un changement d'adresse ne laisse jamais un écran
 * recevoir l'établissement précédent.
 */
export function TenantRoute({ children }: { children: React.ReactNode }) {
    const { tenantSlug } = useParams<{ tenantSlug: string }>();
    const { user, isLoading: authLoading, tenant: authTenant, isSuperAdmin } = useAuth();
    const location = useLocation();
    const { tenant, isLoading: tenantCtxLoading, setCurrentTenant } = useTenant();
    const { data: publicTenant, isLoading: publicLoading } = usePublicTenant(tenantSlug);

    // Do not wait for an unauthorised school public profile before redirecting.
    // ProtectedRoute lives below this tenant gate and may never mount while
    // publicLoading keeps the outer skeleton active.
    const foreignTenantRedirect = !authLoading && user
        ? ownTenantPath(location.pathname, tenantSlug, authTenant?.slug, isSuperAdmin())
        : null;

    const isOwn = Boolean(authTenant && authTenant.slug === tenantSlug);
    // Sans fiche publique, un contexte déjà posé sur cette adresse reste valable (comportement conservé).
    const target: Tenant | null = isOwn
        ? authTenant
        : ((publicTenant as Tenant | undefined) ?? (tenant?.slug === tenantSlug ? tenant : null));

    // Son établissement n'est prêt qu'avec ses réglages : la fiche publique n'en a pas.
    const missingSettings = isOwn && Boolean(authTenant?.settings) && !tenant?.settings;

    // Super Admin (sans établissement) : le serveur ne connaît l'établissement visé que par
    // l'en-tête X-Tenant-ID, que le client lit dans `last_tenant_id` (P0-01 FINAL99 V2 : sans
    // lui, « Tenant introuvable » sur toutes les API ; avec l'ancien, l'établissement précédent).
    // Aucun droit nouveau : le serveur n'accepte cet en-tête que d'un SUPER_ADMIN.
    const platformAdmin = Boolean(user && !authTenant && isSuperAdmin?.());
    const [, setHeaderSynced] = useState(0);
    const headerTarget = platformAdmin && !foreignTenantRedirect ? target?.id ?? null : null;
    const headerReady = !headerTarget || localStorage.getItem("last_tenant_id") === headerTarget;
    const aligned = Boolean(tenant && target && tenant.slug === target.slug && !missingSettings && headerReady);

    useEffect(() => {
        // A foreign-school URL must NEVER install that school into the
        // authenticated user tenant context, even for a single render.
        if (foreignTenantRedirect) return;
        if (headerTarget && localStorage.getItem("last_tenant_id") !== headerTarget) {
            localStorage.setItem("last_tenant_id", headerTarget);
            setHeaderSynced((n) => n + 1);
        }
        if (target && tenant?.slug !== target.slug) setCurrentTenant(target);
        else if (target && missingSettings) setCurrentTenant(target);
    }, [target, tenant?.slug, missingSettings, headerTarget, foreignTenantRedirect, setCurrentTenant]);

    if (foreignTenantRedirect) {
        return <Navigate to={`${foreignTenantRedirect}${location.search}${location.hash}`} replace />;
    }

    if (tenantCtxLoading || (!isOwn && publicLoading)) return <TenantSkeleton />;

    if (!target) {
        return <Navigate to={tenantSlug ? `/${tenantSlug}/auth` : "/"} replace />;
    }

    if (!aligned) return <TenantSkeleton />;

    return <SubscriptionGate>{children}</SubscriptionGate>;
}
