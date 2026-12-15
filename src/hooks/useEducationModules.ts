import { useCallback, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/api/client";
import { useAuth } from "@/contexts/AuthContext";
import { useTenant } from "@/contexts/TenantContext";
import { CORE_EDUCATION_MODULES, isPathInCycleScope, moduleForPage, type CycleScope, type EducationCatalog, type EducationConfiguration } from "@/lib/education-modules";

export function useEducationCatalog() {
  const { user } = useAuth();
  return useQuery<EducationCatalog>({
    queryKey: ["education-catalog"],
    queryFn: () => apiClient.get("/education/catalog/").then(r => r.data),
    enabled: !!user,
    staleTime: 60 * 60 * 1000,
  });
}

export function useEducationModules() {
  const { tenant } = useTenant();
  const { user } = useAuth();
  const query = useQuery<EducationConfiguration>({
    queryKey: ["education-configuration", tenant?.id, user?.id],
    queryFn: () => apiClient.get("/education/configuration/").then(r => r.data),
    enabled: !!tenant?.id && !!user,
    // Presentation cache only; every API request checks the current DB policy.
    staleTime: 30_000,
    retry: 1,
    refetchOnWindowFocus: true,
  });
  // Lot B3 : périmètre par cycle du compte (présentation seulement ; le serveur décide).
  const scope = useQuery<CycleScope>({
    queryKey: ["education-my-scope", tenant?.id, user?.id],
    queryFn: () => apiClient.get("/education/my-scope/").then(r => r.data),
    enabled: !!tenant?.id && !!user,
    staleTime: 30_000,
    retry: 1,
  });
  const enabled = useMemo(() => new Set(query.data?.enabled_modules ?? CORE_EDUCATION_MODULES), [query.data]);
  const isModuleEnabled = useCallback((id: string) => enabled.has(id), [enabled]);
  const isPathInScope = useCallback((path: string) => isPathInCycleScope(path, scope.data), [scope.data]);
  // Tant que /education/configuration/ n'a pas encore répondu (query.isPending : pas de
  // donnée, même en cache), ne pas filtrer selon le CORE_EDUCATION_MODULES restreint : la
  // plupart des rubriques du menu (Étudiants, Vie étudiante, ...) dépendent d'un module hors
  // du socle, donc ce filtre les ferait disparaître un instant puis réapparaître une fois la
  // configuration chargée. AdminLayout réduit alors la rubrique à son unique page restante et
  // la rend comme un lien direct (<a data-nav-area>) au lieu du bouton dépliable habituel ; un
  // clic qui tombe dans cette fenêtre vise un nœud que React remplace juste après, et reste à
  // attendre indéfiniment un sélecteur qui ne réapparaîtra plus (cf. #801 : le menu « Étudiants »
  // de 08-early-warnings.spec.ts, qui expire même avec un délai de test allongé). Une fois la
  // réponse arrivée (succès ou échec), le filtrage réel s'applique normalement.
  const isPathEnabled = useCallback((path: string) => {
    const id = moduleForPage(path);
    return (!id || query.isPending || enabled.has(id)) && isPathInScope(path);
  }, [enabled, isPathInScope, query.isPending]);
  return { ...query, isModuleEnabled, isPathEnabled, isPathInScope, cycleScope: scope.data };
}
