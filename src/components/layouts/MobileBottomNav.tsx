import { useEducationModules } from "@/hooks/useEducationModules";
import { Link, useLocation } from "react-router-dom";
import { cn } from "@/lib/utils";
import { activeHref } from "@/lib/nav-active";
import { useTenant } from "@/contexts/TenantContext";

interface NavItemProps {
  href: string;
  label: string;
  icon: any;
  isActive: boolean;
}

const NavItem = ({ href, label, icon: Icon, isActive }: NavItemProps) => (
  <Link
    to={href}
    aria-current={isActive ? "page" : undefined}
    className={cn(
      "flex flex-col items-center justify-center flex-1 min-w-0 h-full gap-1 transition-colors relative",
      "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
      isActive ? "text-primary" : "text-muted-foreground hover:text-foreground"
    )}
  >
    <Icon aria-hidden="true" className={cn("h-5 w-5", isActive && "animate-in zoom-in-75 duration-300")} />
    <span className="text-[10px] font-medium leading-none max-w-full truncate px-0.5">{label}</span>
    {isActive && (
      <span aria-hidden="true" className="absolute top-1 w-1 h-1 bg-primary rounded-full" />
    )}
  </Link>
);

interface MobileBottomNavProps {
  items: {
    href: string;
    label: string;
    icon: any;
  }[];
}

export const MobileBottomNav = ({ items }: MobileBottomNavProps) => {
  const { isPathEnabled } = useEducationModules();
  const location = useLocation();
  const { tenant } = useTenant();

  if (!tenant) return null;

  const visibleItems = items.filter(item => isPathEnabled(item.href));
  if (visibleItems.length === 0) return null;

  const currentHref = activeHref(location.pathname, visibleItems.map(item => item.href));

  return (
    <nav className="fixed bottom-0 left-0 right-0 h-16 bg-background/80 backdrop-blur-lg border-t z-50 flex items-center justify-around px-2 lg:hidden safe-area-bottom shadow-[0_-2px_10px_rgba(0,0,0,0.05)]">
      {visibleItems.map((item) => {
        const isActive = item.href === currentHref;
        return (
          <NavItem
            key={item.href}
            {...item}
            isActive={isActive}
          />
        );
      })}
    </nav>
  );
};
