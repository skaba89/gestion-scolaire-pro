import { useEffect, useMemo } from "react";
import { Helmet } from "react-helmet-async";
import { useTranslation } from "react-i18next";
import { useLocation } from "react-router-dom";
import { useTenant } from "@/contexts/TenantContext";
import { useSettings } from "@/hooks/useSettings";
import { usePublicTenant } from "@/hooks/usePublicTenant";
import { isPrivatePath, titledRoute } from "@/lib/pageHead";
import { resolveUploadUrl } from "@/utils/url";

const PLATFORM_TITLE = "Academy Guinée";
const DEFAULT_FAVICON = "/favicon.ico";

/** Routes that are NOT tenant-scoped (platform-level pages) */
const PLATFORM_PREFIXES = ["/super-admin", "/auth", "/"];

// Identiques à index.html : valeurs de repli quand une page ne déclare pas les siennes.
const PLATFORM_OG_TITLE = "Academy Guinée — Gestion Scolaire Intelligente";
const PLATFORM_DESCRIPTION =
  "Plateforme SaaS multi-tenant de gestion scolaire complète. Gérez admissions, élèves, notes, finances et communications.";
const PLATFORM_OG_IMAGE = "https://academyguinee.com/og-image.png";

/** Titre d'une page publique qui n'en déclare pas, avec le nom de l'établissement s'il y en a un. */
function TitledPageHead({ label, slug }: { label: string; slug?: string }) {
  const { t } = useTranslation();
  const { data: school } = usePublicTenant(slug);
  const title = `${t(`pageHead.${label}`)} — ${(slug && school?.name) || PLATFORM_TITLE}`;
  const description = `${title}.`;
  return (
    <Helmet>
      <title>{title}</title>
      <meta name="description" content={description} />
      <meta property="og:title" content={title} />
      <meta property="og:description" content={description} />
    </Helmet>
  );
}

function setHeadTag(selector: string, tag: "link" | "meta", attributes: Record<string, string>) {
  const existing = document.head.querySelector(selector);
  const element = existing ?? document.createElement(tag);
  Object.entries(attributes).forEach(([name, value]) => element.setAttribute(name, value));
  if (!existing) document.head.appendChild(element);
}

/**
 * Dynamically sets the page <title> and favicon based on context:
 * - Platform pages (/super-admin, /, /auth): "Academy Guinée" + default favicon
 * - Inside a tenant (/:slug/admin, /:slug/teacher, etc.): school name as title + tenant logo
 */
export function TenantHead() {
  const { tenant } = useTenant();
  const { settings } = useSettings();
  const location = useLocation();

  // Determine if we are inside a tenant-scoped route based on the URL path
  const isInTenantRoute = useMemo(() => {
    const path = location.pathname;
    // Platform-level routes are NOT tenant-scoped
    if (path === "/" || path === "") return false;
    if (path.startsWith("/super-admin")) return false;
    if (path === "/auth" || path === "/login") return false;
    // Tenant routes follow the pattern /:slug/something
    // A slug segment followed by /admin, /teacher, /student, /parent, /auth, etc.
    const segments = path.split("/").filter(Boolean);
    return segments.length >= 2;
  }, [location.pathname]);

  // Une page qui déclare son titre (accueil d'école, page libre) l'emporte sur celui-ci.
  const isPrivate = isPrivatePath(location.pathname);
  const title = isPrivate && isInTenantRoute ? tenant?.name || tenant?.slug || PLATFORM_TITLE : PLATFORM_TITLE;
  const titled = titledRoute(location.pathname);

  // Adresse propre à chaque page, sans paramètres ni ancre (jetons, suivi).
  useEffect(() => {
    const url = window.location.origin + (location.pathname.replace(/\/+$/, "") || "/");
    setHeadTag('link[rel="canonical"]', "link", { rel: "canonical", href: url });
    setHeadTag('meta[property="og:url"]', "meta", { property: "og:url", content: url });
  }, [location.pathname]);

  // Update favicon with tenant logo (only on tenant routes)
  useEffect(() => {
    const updateFavicons = (url: string) => {
      const existingLinks = document.querySelectorAll<HTMLLinkElement>(
        'link[rel="icon"], link[rel="apple-touch-icon"]'
      );
      if (existingLinks.length > 0) {
        existingLinks.forEach((link) => {
          link.href = url;
        });
      } else {
        const link = document.createElement("link");
        link.rel = "icon";
        link.href = url;
        document.head.appendChild(link);
      }
    };

    if (isInTenantRoute) {
      const rawUrl = settings?.favicon_url || settings?.logo_url || tenant?.logo_url;
      const faviconUrl = rawUrl ? resolveUploadUrl(rawUrl) : DEFAULT_FAVICON;
      updateFavicons(faviconUrl);
    } else {
      updateFavicons(DEFAULT_FAVICON);
    }

    return () => {
      updateFavicons(DEFAULT_FAVICON);
    };
  }, [settings?.favicon_url, settings?.logo_url, tenant?.logo_url, isInTenantRoute]);

  return (
    <>
      <Helmet>
        <title>{title}</title>
        <meta name="description" content={PLATFORM_DESCRIPTION} />
        <meta property="og:title" content={PLATFORM_OG_TITLE} />
        <meta property="og:description" content={PLATFORM_DESCRIPTION} />
        <meta property="og:image" content={PLATFORM_OG_IMAGE} />
        <meta name="twitter:card" content="summary_large_image" />
        {isPrivate && <meta name="robots" content="noindex" />}
      </Helmet>
      {titled && <TitledPageHead key={location.pathname} label={titled.key} slug={titled.slug} />}
    </>
  );
}
