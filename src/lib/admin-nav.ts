import type { LucideIcon } from "lucide-react";
import { activeHref } from "@/lib/nav-active";
import { hasPermission, type AppRole, type Permission } from "@/lib/permissions";

export interface NavAreaItem {
  href: string;
  label: string;
  icon: LucideIcon;
  permission?: Permission;
}

export interface NavAreaGroup {
  id: string;
  /** Section de « Configuration du menu » (réglages de l'école) dont dépend ce groupe. */
  configId: string;
  title: string;
  /** Pages affichées directement en onglets ; sinon réunies dans une liste. */
  asTabs?: boolean;
  items: NavAreaItem[];
}

export interface NavArea {
  id: string;
  title: string;
  icon: LucideIcon;
  /** Section dont le nom choisi par l'école remplace celui de la rubrique. */
  titleConfigId?: string;
  groups: NavAreaGroup[];
}

export type MenuConfig = Record<string, { enabled?: boolean; label?: string } | undefined>;

interface Access {
  roles: AppRole[];
  menuConfig: MenuConfig;
  isPathEnabled: (href: string) => boolean;
}

/** Rubriques et pages visibles pour ce compte, avec les noms et les masquages choisis par l'école. */
export function visibleAreas(areas: NavArea[], { roles, menuConfig, isPathEnabled }: Access): NavArea[] {
  return areas
    .map((area) => ({
      ...area,
      title: (area.titleConfigId && menuConfig[area.titleConfigId]?.label) || area.title,
      groups: area.groups
        .filter((group) => menuConfig[group.configId]?.enabled !== false)
        .map((group) => ({
          ...group,
          title: (!group.asTabs && menuConfig[group.configId]?.label) || group.title,
          items: group.items.filter(
            (item) => isPathEnabled(item.href) && (!item.permission || hasPermission(roles, item.permission)),
          ),
        }))
        .filter((group) => group.items.length > 0),
    }))
    .filter((area) => area.groups.length > 0);
}

export const areaPages = (area: NavArea): NavAreaItem[] => area.groups.flatMap((group) => group.items);

/**
 * Rubrique et page ouvertes. L'accueil est le préfixe de toutes les adresses du portail : il n'est
 * retenu que sur sa propre page, sinon « Mon profil » afficherait les onglets de l'accueil.
 */
export function currentPlace(pathname: string, areas: NavArea[], homeHref: string) {
  const path = pathname.replace(/\/+$/, "");
  const hrefs = areas.flatMap(areaPages).map((item) => item.href).filter((href) => href !== homeHref || path === homeHref);
  const href = activeHref(path, hrefs);
  return { href, area: areas.find((area) => areaPages(area).some((item) => item.href === href)) };
}

/**
 * Page du menu ouverte par son adresse alors que le compte n'a pas la permission qui l'affiche
 * dans le menu : la page est refusée à l'écran au lieu de s'ouvrir vide, pleine de refus du serveur.
 * Les droits ne changent pas : c'est la règle même du menu, appliquée aussi à l'adresse tapée.
 */
export function deniedPage(pathname: string, areas: NavArea[], roles: AppRole[], homeHref: string): NavAreaItem | null {
  const { href } = currentPlace(pathname, areas, homeHref);
  const item = href ? areas.flatMap(areaPages).find((page) => page.href === href) : undefined;
  return item?.permission && !hasPermission(roles, item.permission) ? item : null;
}
