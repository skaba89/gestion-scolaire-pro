import { useState, useMemo } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import {
  Search,
  School,
  MapPin,
  ArrowRight,
  Filter,
  Building2,
  GraduationCap,
  BookOpen,
  Users,
  LogIn,
  ExternalLink,
  Layers,
} from "lucide-react";
import { usePublicDirectoryFacets, usePublicTenants } from "@/hooks/usePublicTenant";
import { resolveUploadUrl } from "@/utils/url";
import { getTenantTypeLabel, getTenantTypeBadgeColor } from "@/lib/tenantTemplateGroup";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

interface PublicTenant {
  id: string;
  name: string;
  slug: string;
  type?: string;
  city?: string | null;
  region?: string | null;
  prefecture?: string | null;
  country?: string;
  description?: string | null;
  logo_url?: string | null;
  is_active?: boolean;
  created_at?: string | null;
  landing?: {
    tagline?: string;
  };
}

// Valeurs alignées sur les vraies valeurs de tenant.type (audit 2026-08-28) :
// "school"|"primary"|"middle"|"high"|"university"|"training" — jamais les
// anciennes formes "high_school"/"primary_school"/"training_center", qui ne
// correspondaient à aucune donnée réelle et cassaient silencieusement à la
// fois les badges/icônes ET les onglets de filtre ci-dessous (voir
// getTenantTypeLabel/getTenantTypeBadgeColor, désormais partagés avec
// ConnectionHub.tsx via src/lib/tenantTemplateGroup.ts).
type FilterTab = "all" | "university" | "high" | "primary" | "training";
type SortOption = "az" | "recent";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function getTenantTypeIcon(type: string | undefined) {
  switch (type) {
    case "university":
      return GraduationCap;
    case "high":
    case "middle":
      return School;
    case "primary":
      return BookOpen;
    case "training":
      return Users;
    default:
      return Building2;
  }
}

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

function InitialsAvatar({ name }: { name: string }) {
  const initials = name
    .split(" ")
    .slice(0, 2)
    .map((w) => w[0])
    .join("")
    .toUpperCase();

  const colors = [
    "bg-blue-500",
    "bg-purple-500",
    "bg-green-500",
    "bg-orange-500",
    "bg-red-500",
    "bg-indigo-500",
    "bg-teal-500",
    "bg-pink-500",
  ];
  const colorIndex = name.charCodeAt(0) % colors.length;

  return (
    <div
      className={`w-16 h-16 ${colors[colorIndex]} rounded-2xl flex items-center justify-center text-white text-xl font-bold flex-shrink-0`}
    >
      {initials}
    </div>
  );
}

function SkeletonCard() {
  return (
    <div className="bg-white rounded-2xl border border-gray-100 p-6 animate-pulse">
      <div className="flex items-start gap-4 mb-4">
        <div className="w-16 h-16 bg-gray-200 rounded-2xl flex-shrink-0" />
        <div className="flex-1">
          <div className="h-5 bg-gray-200 rounded w-3/4 mb-2" />
          <div className="h-4 bg-gray-100 rounded w-1/2 mb-2" />
          <div className="h-5 bg-gray-100 rounded-full w-24" />
        </div>
      </div>
      <div className="space-y-2 mb-5">
        <div className="h-4 bg-gray-100 rounded w-full" />
        <div className="h-4 bg-gray-100 rounded w-5/6" />
      </div>
      <div className="h-4 bg-gray-100 rounded w-36" />
    </div>
  );
}

function ErrorState({ onRetry, retrying }: { onRetry: () => void; retrying: boolean }) {
  const { t } = useTranslation();
  return (
    <div className="col-span-full flex flex-col items-center justify-center py-24 text-center">
      <div className="w-20 h-20 bg-red-50 rounded-2xl flex items-center justify-center mb-6">
        <School className="w-9 h-9 text-red-300" />
      </div>
      <h3 className="text-lg font-semibold text-gray-700 mb-2">
        {t("publicDirectory.loadErrorTitle")}
      </h3>
      <p className="text-gray-400 text-sm max-w-sm mb-5">
        {t("publicDirectory.loadErrorText")}
      </p>
      <button
        onClick={onRetry}
        disabled={retrying}
        className="px-5 py-2.5 bg-[#1e3a5f] text-white text-sm font-semibold rounded-xl hover:bg-[#162d4a] transition-all disabled:opacity-60"
      >
        {retrying ? t("publicDirectory.retrying") : t("publicDirectory.retry")}
      </button>
    </div>
  );
}

function EmptyState({ query, tab }: { query: string; tab: FilterTab }) {
  const { t } = useTranslation();
  return (
    <div className="col-span-full flex flex-col items-center justify-center py-24 text-center">
      <div className="w-20 h-20 bg-blue-50 rounded-2xl flex items-center justify-center mb-6">
        <School className="w-9 h-9 text-blue-300" />
      </div>
      <h3 className="text-lg font-semibold text-gray-700 mb-2">{t("publicDirectory.emptyTitle")}</h3>
      <p className="text-gray-400 text-sm max-w-sm">
        {query
          ? t("publicDirectory.emptyForQuery", { query })
          : t("publicDirectory.emptyCategory")}
      </p>
    </div>
  );
}

function InstitutionCard({ tenant }: { tenant: PublicTenant }) {
  const navigate = useNavigate();
  const { t } = useTranslation();
  const TypeIcon = getTenantTypeIcon(tenant.type);
  const badgeColor = getTenantTypeBadgeColor(tenant.type);

  return (
    <div className="bg-white rounded-2xl border border-gray-100 shadow-sm hover:shadow-lg hover:border-blue-100 transition-all duration-300 p-6 flex flex-col gap-4 group">
      {/* Header */}
      <div className="flex items-start gap-4">
        {tenant.logo_url ? (
          <img
            src={resolveUploadUrl(tenant.logo_url)}
            alt={tenant.name}
            className="w-16 h-16 rounded-2xl object-cover flex-shrink-0 ring-1 ring-gray-100"
          />
        ) : (
          <InitialsAvatar name={tenant.name} />
        )}
        <div className="flex-1 min-w-0">
          <h3 className="font-bold text-gray-900 text-base leading-snug line-clamp-2 mb-1">
            {tenant.name}
          </h3>
          {/* Location */}
          {(tenant.city || tenant.prefecture || tenant.region || tenant.country) && (
            <p className="flex items-center gap-1 text-gray-400 text-xs mb-2">
              <MapPin className="w-3 h-3 flex-shrink-0" />
              {Array.from(new Set([tenant.city, tenant.prefecture, tenant.region, tenant.country].filter(Boolean))).join(", ")}
            </p>
          )}
          {/* Type badge */}
          <span
            className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold ${badgeColor}`}
          >
            <TypeIcon className="w-3 h-3" />
            {t(`publicDirectory.types.${tenant.type ?? "school"}`, { defaultValue: getTenantTypeLabel(tenant.type) })}
          </span>
        </div>
      </div>

      {/* Description */}
      {(tenant.description || tenant.landing?.tagline) && (
        <p className="text-gray-500 text-sm line-clamp-3 leading-relaxed flex-1">
          {tenant.description ?? tenant.landing?.tagline}
        </p>
      )}

      {/* Action buttons */}
      <div className="flex gap-2 mt-auto pt-1">
        <button
          onClick={(e) => {
            e.stopPropagation();
            window.open(`${window.location.origin}/${tenant.slug}/login`, "_blank", "noopener,noreferrer");
          }}
          className="flex-1 flex items-center justify-center gap-2 px-4 py-2.5 bg-[#1e3a5f] text-white text-sm font-semibold rounded-xl hover:bg-[#162d4a] transition-all shadow-sm hover:shadow-md"
        >
          <LogIn className="w-4 h-4" />
          {t("publicDirectory.signIn")}
        </button>
        <button
          onClick={(e) => {
            e.stopPropagation();
            window.open(`/${tenant.slug}`, "_blank", "noopener,noreferrer");
          }}
          className="flex items-center justify-center gap-2 px-4 py-2.5 bg-gray-100 text-gray-700 text-sm font-medium rounded-xl hover:bg-gray-200 transition-all"
        >
          <ExternalLink className="w-4 h-4" />
          <span className="hidden sm:inline">{t("publicDirectory.publicPage")}</span>
        </button>
        {/* Annuaires : offre de formation et implantations de l'établissement. */}
        <Link
          to={`/ecole/${tenant.slug}/offre`}
          className="flex items-center justify-center gap-2 px-4 py-2.5 bg-gray-100 text-gray-700 text-sm font-medium rounded-xl hover:bg-gray-200 transition-all"
          aria-label={t("publicOffer.linkAria", { name: tenant.name })}
        >
          <Layers className="w-4 h-4" />
          <span className="hidden sm:inline">{t("publicOffer.link")}</span>
        </Link>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

const FILTER_TABS: { key: FilterTab; label: string; icon: React.FC<{ className?: string }> }[] = [
  { key: "all", label: "publicDirectory.tabs.all", icon: Building2 },
  { key: "university", label: "publicDirectory.tabs.university", icon: GraduationCap },
  { key: "high", label: "publicDirectory.tabs.high", icon: School },
  { key: "primary", label: "publicDirectory.tabs.primary", icon: BookOpen },
  { key: "training", label: "publicDirectory.tabs.training", icon: Users },
];

export default function PublicDirectory() {
  const { t } = useTranslation();
  const [search, setSearch] = useState("");
  const [activeTab, setActiveTab] = useState<FilterTab>("all");
  // Annuaires : filtres par région et préfecture appliqués par le serveur.
  const [region, setRegion] = useState("");
  const [prefecture, setPrefecture] = useState("");
  const { data: facets } = usePublicDirectoryFacets();
  const [sort, setSort] = useState<SortOption>("az");

  // Load tenants from the sovereign API
  const { data: apiTenants, isLoading, isError, refetch, isFetching } = usePublicTenants({ region, prefecture });

  // Jamais d'établissements fictifs (lot durcissement du site public, 2026-11-25) : un annuaire
  // vide affiche l'état vide existant, une erreur affiche l'état d'erreur avec « Réessayer ».
  // Auparavant, zéro établissement affichait 4 écoles inventées (Lyon, Bordeaux…) aux slugs morts.
  const displayTenants = useMemo(() => (isError ? [] : apiTenants ?? []), [apiTenants, isError]);

  // Filter and sort
  const filtered = useMemo(() => {
    let result = [...displayTenants];

    // Tab filter
    if (activeTab !== "all") {
      result = result.filter((t) => t.type === activeTab);
    }

    // Search filter
    if (search.trim()) {
      const q = search.toLowerCase().trim();
      result = result.filter(
        (t) =>
          t.name.toLowerCase().includes(q) ||
          (t.city ?? "").toLowerCase().includes(q) ||
          (t.description ?? "").toLowerCase().includes(q)
      );
    }

    // Sort
    if (sort === "az") {
      result.sort((a, b) => (a.name || "").localeCompare(b.name || "", "fr"));
    } else {
      result.sort(
        (a, b) =>
          new Date(b.created_at ?? 0).getTime() - new Date(a.created_at ?? 0).getTime()
      );
    }

    return result;
  }, [displayTenants, activeTab, search, sort]);

  return (
    <div className="min-h-screen bg-gray-50">
      {/* ================================================================ */}
      {/* HEADER                                                           */}
      {/* ================================================================ */}
      <div className="bg-[#1e3a5f] pt-16 pb-20 px-4 sm:px-6 lg:px-8 relative overflow-hidden">
        {/* Decorative */}
        <div className="absolute inset-0 pointer-events-none">
          <div className="absolute top-0 right-0 w-96 h-96 bg-blue-400 rounded-full opacity-10 blur-3xl translate-x-1/2 -translate-y-1/2" />
          <div className="absolute bottom-0 left-0 w-64 h-64 bg-indigo-400 rounded-full opacity-10 blur-3xl -translate-x-1/2 translate-y-1/2" />
        </div>

        <div className="max-w-4xl mx-auto text-center relative z-10">
          <span className="inline-block bg-blue-400/20 text-blue-200 text-xs font-semibold px-3 py-1.5 rounded-full mb-4 uppercase tracking-widest">
            {t("publicDirectory.eyebrow")}
          </span>
          <h1 className="text-3xl sm:text-4xl lg:text-5xl font-extrabold text-white mb-4 leading-tight">
            {t("publicDirectory.title")}
          </h1>
          <p className="text-blue-200 text-lg max-w-2xl mx-auto">
            {t("publicDirectory.intro")}
          </p>
        </div>
      </div>

      {/* ================================================================ */}
      {/* SEARCH + FILTERS                                                 */}
      {/* ================================================================ */}
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 -mt-8 relative z-10">
        <div className="bg-white rounded-2xl shadow-lg border border-gray-100 p-4 sm:p-6">
          {/* Search bar */}
          <div className="relative mb-5">
            <Search className="absolute left-4 top-1/2 -translate-y-1/2 w-5 h-5 text-gray-400 pointer-events-none" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t("publicDirectory.searchPlaceholder")}
              className="w-full pl-11 pr-4 py-3 bg-gray-50 border border-gray-200 rounded-xl text-gray-800 placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-all text-sm"
            />
            {search && (
              <button
                onClick={() => setSearch("")}
                className="absolute right-4 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600 transition-colors text-lg leading-none"
                aria-label={t("publicDirectory.clearSearch")}
              >
                &times;
              </button>
            )}
          </div>

          {/* Région / préfecture (listes issues de l'annuaire réel) */}
          {(facets?.regions?.length || facets?.prefectures?.length) ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mb-5">
              <label className="flex flex-col gap-1 text-xs font-medium text-gray-600">
                {t("publicDirectory.region")}
                <select
                  value={region}
                  onChange={(e) => setRegion(e.target.value)}
                  className="px-3 py-2.5 bg-gray-50 border border-gray-200 rounded-xl text-sm text-gray-800 focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  <option value="">{t("publicDirectory.allRegions")}</option>
                  {(facets?.regions ?? []).map((f) => (
                    <option key={f.value} value={f.value}>{`${f.value} (${f.count})`}</option>
                  ))}
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs font-medium text-gray-600">
                {t("publicDirectory.prefecture")}
                <select
                  value={prefecture}
                  onChange={(e) => setPrefecture(e.target.value)}
                  className="px-3 py-2.5 bg-gray-50 border border-gray-200 rounded-xl text-sm text-gray-800 focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  <option value="">{t("publicDirectory.allPrefectures")}</option>
                  {(facets?.prefectures ?? []).map((f) => (
                    <option key={f.value} value={f.value}>{`${f.value} (${f.count})`}</option>
                  ))}
                </select>
              </label>
            </div>
          ) : null}

          {/* Filter tabs + sort */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            {/* Tabs */}
            <div className="flex flex-wrap gap-2">
              {FILTER_TABS.map((tab) => {
                const Icon = tab.icon;
                return (
                  <button
                    key={tab.key}
                    onClick={() => setActiveTab(tab.key)}
                    className={`flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-sm font-medium transition-all ${
                      activeTab === tab.key
                        ? "bg-[#1e3a5f] text-white shadow-sm"
                        : "bg-gray-100 text-gray-600 hover:bg-gray-200"
                    }`}
                  >
                    <Icon className="w-3.5 h-3.5" />
                    {t(tab.label)}
                  </button>
                );
              })}
            </div>

            {/* Sort */}
            <div className="flex items-center gap-2 flex-shrink-0">
              <Filter className="w-4 h-4 text-gray-400" />
              <select
                value={sort}
                onChange={(e) => setSort(e.target.value as SortOption)}
                className="text-sm text-gray-700 bg-gray-100 border border-gray-200 rounded-lg px-3 py-1.5 focus:outline-none focus:ring-2 focus:ring-blue-500 cursor-pointer"
              >
                <option value="az">A - Z</option>
                <option value="recent">{t("publicDirectory.sortRecent")}</option>
              </select>
            </div>
          </div>
        </div>
      </div>

      {/* ================================================================ */}
      {/* RESULTS COUNT                                                    */}
      {/* ================================================================ */}
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 mt-8 mb-4">
        {!isLoading && !isError && (
          <p className="text-gray-500 text-sm">
            {filtered.length === 0 ? (
              t("publicDirectory.noResult")
            ) : (
              <>
                <span className="font-semibold text-gray-800">{filtered.length}</span>{" "}
                {t("publicDirectory.found", { count: filtered.length })}
                {search && (
                  <>
                    {" "}{t("publicDirectory.forQuery")}{" "}
                    <span className="font-medium text-[#1e3a5f]">&ldquo;{search}&rdquo;</span>
                  </>
                )}
              </>
            )}
          </p>
        )}
      </div>

      {/* ================================================================ */}
      {/* GRID                                                             */}
      {/* ================================================================ */}
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pb-24">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
          {isLoading ? (
            Array.from({ length: 6 }).map((_, i) => <SkeletonCard key={i} />)
          ) : isError ? (
            <ErrorState onRetry={() => refetch()} retrying={isFetching} />
          ) : filtered.length === 0 ? (
            <EmptyState query={search} tab={activeTab} />
          ) : (
            filtered.map((tenant) => <InstitutionCard key={tenant.id} tenant={tenant} />)
          )}
        </div>
      </div>

      {/* ================================================================ */}
      {/* CTA FOOTER                                                       */}
      {/* ================================================================ */}
      <div className="bg-white border-t border-gray-100 py-12 px-4 sm:px-6 lg:px-8">
        <div className="max-w-2xl mx-auto text-center flex flex-col items-center gap-5">
          <div className="w-14 h-14 bg-blue-50 rounded-2xl flex items-center justify-center">
            <School className="w-7 h-7 text-blue-600" />
          </div>
          <h2 className="text-xl font-bold text-[#1e3a5f]">
            {t("publicDirectory.ctaTitle")}
          </h2>
          <p className="text-gray-500 text-sm">
            {t("publicDirectory.ctaText")}
          </p>
          <a
            href="/admin/create-tenant"
            className="px-6 py-3 bg-[#1e3a5f] text-white font-semibold rounded-xl hover:bg-[#162d4a] transition-all shadow-md text-sm"
          >
            {t("publicDirectory.ctaAction")}
          </a>
        </div>
      </div>
    </div>
  );
}
