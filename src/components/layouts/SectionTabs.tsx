import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { ChevronDown } from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";
import type { NavArea, NavAreaGroup } from "@/lib/admin-nav";

interface SectionTabsProps {
  area: NavArea;
  currentHref?: string;
}

const tabClass = (active: boolean) =>
  cn(
    "flex h-11 shrink-0 items-center gap-1.5 whitespace-nowrap border-b-2 px-1 text-sm transition-colors",
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
    active
      ? "border-primary font-semibold text-foreground"
      : "border-transparent text-muted-foreground hover:border-border hover:text-foreground",
  );

/** Pages d'une rubrique du menu : les principales en onglets, les autres réunies dans des listes. */
export const SectionTabs = ({ area, currentHref }: SectionTabsProps) => {
  const { t } = useTranslation();
  const pages = area.groups.flatMap((group) => group.items);
  if (pages.length < 2) return null;

  const renderList = (group: NavAreaGroup) => {
    const current = group.items.find((item) => item.href === currentHref);
    return (
      <DropdownMenu key={group.id} modal={false}>
        <DropdownMenuTrigger className={tabClass(!!current)}>
          <span>{group.title}</span>
          {current && <span className="max-w-48 truncate font-normal text-muted-foreground">{current.label}</span>}
          <ChevronDown className="h-4 w-4" aria-hidden="true" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="max-h-[70vh] min-w-56 overflow-y-auto">
          {group.items.map((item) => (
            <DropdownMenuItem key={item.href} asChild>
              <Link
                to={item.href}
                aria-current={item === current ? "page" : undefined}
                className={cn("min-h-10 cursor-pointer gap-2", item === current && "font-semibold")}
              >
                <item.icon className="h-4 w-4" aria-hidden="true" />
                {item.label}
              </Link>
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    );
  };

  return (
    <nav
      aria-label={t("nav.sectionPages", { section: area.title })}
      className="no-scrollbar flex gap-5 overflow-x-auto border-b border-border bg-card px-3 sm:px-4 lg:px-6"
    >
      {area.groups.map((group) =>
        // Une liste d'une seule page n'apporte rien : l'afficher en onglet.
        group.asTabs || group.items.length === 1
          ? group.items.map((item) => {
              const active = item.href === currentHref;
              return (
                <Link
                  key={item.href}
                  to={item.href}
                  aria-current={active ? "page" : undefined}
                  className={tabClass(active)}
                >
                  {item.label}
                </Link>
              );
            })
          : renderList(group),
      )}
    </nav>
  );
};
