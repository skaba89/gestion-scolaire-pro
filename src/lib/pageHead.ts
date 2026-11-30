/** Titre et indexation des pages selon leur adresse (SEO-2). */
import { matchPath } from "react-router-dom";

// Pages publiques sans titre propre. Les accueils d'école et les pages libres ont déjà le leur.
const TITLED_ROUTES: ReadonlyArray<readonly [pattern: string, key: string]> = [
  ["/ecole/:slug/offre", "offer"],
  ["/info/:slug", "admissionInfo"],
  ["/admissions/:slug", "admissionForm"],
  ["/inscription/:slug", "enrollment"],
  ["/inscription/:slug/statut", "applicationStatus"],
  ["/inscription/:slug/reinscription", "reEnrollment"],
  ["/programmes/:slug", "programs"],
  ["/calendrier/:slug", "calendar"],
  ["/contact/:slug", "contact"],
  ["/annuaire", "directory"],
  ["/connexion", "connection"],
  ["/tarifs", "pricing"],
  ["/inscription", "register"],
  ["/privacy", "privacy"],
  ["/terms", "terms"],
];

// Espaces connectés, authentification et dossiers personnels : jamais dans un moteur de recherche.
const PRIVATE =
  /^\/(super-admin|auth|app|change-password|forgot-password|reset-password|bootstrap|kiosk)(\/|$)|^\/[^/]+\/(admin|parent|teacher|student|alumni|department|auth|login|change-password)(\/|$)|^\/inscription\/[^/]+\/(statut|reinscription)(\/|$)/;

export function titledRoute(pathname: string): { key: string; slug?: string } | null {
  for (const [pattern, key] of TITLED_ROUTES) {
    const match = matchPath(pattern, pathname);
    if (match) return { key, slug: match.params.slug };
  }
  return null;
}

export const isPrivatePath = (pathname: string) => PRIVATE.test(pathname);
