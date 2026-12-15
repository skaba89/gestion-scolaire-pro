import type { LucideIcon } from "lucide-react";
import { Link } from "react-router-dom";
import { cn } from "@/lib/utils";

interface SidebarLinkProps {
  to: string;
  label: string;
  icon: LucideIcon;
  active: boolean;
  /** Menu réduit aux icônes : le libellé devient une infobulle. */
  rail?: boolean;
  compact?: boolean;
  tour?: string;
  /** Rubrique du menu que ce lien représente à lui seul (repère pour les parcours de test). */
  area?: string;
  onClick?: () => void;
}

/** Entrée du menu latéral, commune à tous les portails. À placer dans un `.sidebar-surface`. */
export const SidebarLink = ({ to, label, icon: Icon, active, rail, compact, tour, area, onClick }: SidebarLinkProps) => (
  <Link
    to={to}
    onClick={onClick}
    data-tour={tour}
    data-nav-area={area}
    aria-current={active ? "page" : undefined}
    title={rail ? label : undefined}
    aria-label={rail ? label : undefined}
    className={cn(
      "flex items-center rounded-lg text-sm transition-colors",
      "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
      rail ? "mx-auto h-11 w-11 justify-center" : cn("gap-3 px-3.5", compact ? "h-9" : "h-11"),
      active
        ? "bg-primary font-semibold text-primary-foreground shadow-colored"
        : "font-medium text-muted-foreground hover:bg-muted hover:text-foreground",
    )}
  >
    <Icon className="h-5 w-5 shrink-0" aria-hidden="true" />
    {!rail && <span className="truncate">{label}</span>}
  </Link>
);
