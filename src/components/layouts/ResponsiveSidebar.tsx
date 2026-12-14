import { useEducationModules } from "@/hooks/useEducationModules";
import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { motion, AnimatePresence } from "framer-motion";
import { Menu, X, LogOut, ChevronDown, ChevronRight, LucideIcon, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { activeHref } from "@/lib/nav-active";
import { useAuth } from "@/contexts/AuthContext";
import { LanguageSwitcher } from "@/components/LanguageSwitcher";
import { ThemeSwitcher } from "@/components/ThemeSwitcher";
import { TenantBranding } from "@/components/TenantBranding";
import { TenantSwitcher } from "./TenantSwitcher";
import { NotificationBell } from "@/components/notifications/NotificationBell";
import { SidebarLink } from "./SidebarLink";
import { StaggerContainer, StaggerItem } from "./PageTransition";
import { sidebarWidthClass, useSidebarCollapsed } from "@/hooks/useSidebarCollapsed";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";

interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
}

interface NavGroup {
  label: string;
  icon: LucideIcon;
  items: NavItem[];
}

interface ResponsiveSidebarProps {
  portalName: string;
  navItems?: NavItem[];
  navGroups?: NavGroup[];
  sidebarOpen: boolean;
  setSidebarOpen: (open: boolean) => void;
}

export const ResponsiveSidebar = ({
  portalName,
  navItems,
  navGroups,
  sidebarOpen,
  setSidebarOpen,
}: ResponsiveSidebarProps) => {
  const { isPathEnabled } = useEducationModules();
  navItems = navItems?.filter(item => isPathEnabled(item.href));
  navGroups = navGroups?.map(group => ({ ...group, items: group.items.filter(item => isPathEnabled(item.href)) })).filter(group => group.items.length > 0);
  const location = useLocation();
  const { signOut, profile } = useAuth();
  const { t } = useTranslation();
  const [openGroups, setOpenGroups] = useState<string[]>([]);
  const { collapsed, rail, toggle: toggleCollapsed } = useSidebarCollapsed();

  const toggleGroup = (label: string) => {
    setOpenGroups(prev =>
      prev.includes(label)
        ? prev.filter(g => g !== label)
        : [...prev, label]
    );
  };

  const currentHref = activeHref(location.pathname, [
    ...(navItems ?? []), ...(navGroups ?? []).flatMap(group => group.items),
  ].map(item => item.href));
  const isItemActive = (href: string) => href === currentHref;

  /** Derive a data-tour attribute from the nav item href for onboarding tour targeting. */
  const getTourAttr = (href: string): string | undefined => {
    if (/\/admin(\/dashboard)?\/?$/.test(href)) return "dashboard";
    if (href.includes("/admin/students")) return "students";
    if (href.includes("/admin/messages") || href.includes("/admin/messaging")) return "messages";
    if (href.includes("/admin/settings")) return "settings";
    return undefined;
  };

  const renderNavItem = (item: NavItem) => (
    <SidebarLink
      key={item.href}
      to={item.href}
      label={item.label}
      icon={item.icon}
      active={isItemActive(item.href)}
      rail={rail}
      tour={getTourAttr(item.href)}
      onClick={() => setSidebarOpen(false)}
    />
  );

  const renderNavGroup = (group: NavGroup) => {
    const isOpen = openGroups.includes(group.label);
    const hasActiveItem = group.items.some(item => isItemActive(item.href));

    return (
      <Collapsible
        key={group.label}
        open={isOpen || hasActiveItem}
        onOpenChange={() => toggleGroup(group.label)}
      >
        <CollapsibleTrigger className="w-full">
          <div
            className={cn(
              "flex items-center justify-between gap-3 px-3.5 py-3 rounded-lg text-sm font-medium transition-colors cursor-pointer",
              hasActiveItem
                ? "text-foreground"
                : "text-muted-foreground hover:bg-muted hover:text-foreground"
            )}
          >
            <div className="flex items-center gap-3">
              <group.icon className="w-5 h-5 flex-shrink-0" />
              <span className="truncate">{group.label}</span>
            </div>
            {isOpen || hasActiveItem ? (
              <ChevronDown className="w-4 h-4 flex-shrink-0 transition-transform" />
            ) : (
              <ChevronRight className="w-4 h-4 flex-shrink-0 transition-transform" />
            )}
          </div>
        </CollapsibleTrigger>
        <CollapsibleContent>
          <div className="ml-4 mt-1 space-y-1 border-l border-border pl-3">
            {group.items.map(item => renderNavItem(item))}
          </div>
        </CollapsibleContent>
      </Collapsible>
    );
  };

  return (
    <>
      {/* Mobile Header */}
      <header className="lg:hidden fixed top-0 left-0 right-0 h-16 bg-card/95 backdrop-blur-xl border-b border-border flex items-center justify-between px-4 z-50 safe-top">
        <TenantBranding size="sm" showName={true} />
        <div className="flex items-center gap-1">
          <ThemeSwitcher />
          <LanguageSwitcher />
          <span data-tour="notifications">
            <NotificationBell />
          </span>
          <Button
            variant="ghost"
            size="icon"
            onClick={() => setSidebarOpen(!sidebarOpen)}
            className="touch-target"
            aria-label={sidebarOpen ? t("nav.closeMenu") : t("nav.openMenu")}
          >
            {sidebarOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
          </Button>
        </div>
      </header>

      {/* Sidebar */}
      <aside
        data-tour="sidebar"
        className={cn(
          "sidebar-surface fixed top-0 left-0 h-full z-40 transition-[transform,width] duration-300 ease-out",
          sidebarWidthClass(collapsed),
          "lg:translate-x-0 overflow-hidden",
          sidebarOpen ? "translate-x-0" : "-translate-x-full"
        )}
      >
        <div className="flex flex-col h-full">
          {/* Logo + collapse toggle - Desktop only */}
          <div className={cn("border-b border-border hidden lg:flex items-center gap-2", rail ? "flex-col p-2" : "p-4")}>
            <div className="flex-1 min-w-0">
              <TenantBranding subtitle={rail ? undefined : portalName} showName={!rail} size={rail ? "sm" : "md"} />
            </div>
            <Button
              variant="ghost"
              size="icon"
              onClick={toggleCollapsed}
              title={rail ? t("nav.expandSidebar") : t("nav.collapseSidebar")}
              aria-label={rail ? t("nav.expandSidebar") : t("nav.collapseSidebar")}
            >
              {rail ? <PanelLeftOpen className="w-4 h-4" /> : <PanelLeftClose className="w-4 h-4" />}
            </Button>
          </div>

          {!rail && (
            <div className="mt-4 lg:mt-2">
              <TenantSwitcher />
            </div>
          )}

          {/* Navigation */}
          <nav aria-label={t("nav.mainMenu")} className={cn("flex-1 space-y-1 overflow-y-auto no-scrollbar mt-16 lg:mt-0", rail ? "p-2" : "p-3")}>
            {rail ? (
              <div className="flex flex-col gap-1">
                {navItems?.map(renderNavItem)}
                {navGroups?.map(group => (
                  <div key={group.label} className="flex flex-col gap-1 mt-1 pt-1 border-t border-border">
                    {group.items.map(renderNavItem)}
                  </div>
                ))}
              </div>
            ) : (
            <StaggerContainer>
              {navItems?.map(item => (
                <StaggerItem key={item.href}>
                  {renderNavItem(item)}
                </StaggerItem>
              ))}
              {navGroups?.map(group => (
                <StaggerItem key={group.label}>
                  {renderNavGroup(group)}
                </StaggerItem>
              ))}
            </StaggerContainer>
            )}
          </nav>

          {/* User Section */}
          {rail ? (
            <div className="p-2 border-t border-border flex flex-col items-center gap-1">
              <div className="sidebar-avatar">
                {profile?.first_name?.[0]}{profile?.last_name?.[0]}
              </div>
              <NotificationBell />
              <Button variant="ghost" size="icon" onClick={() => signOut()} title={t("auth.logout")} aria-label={t("auth.logout")}>
                <LogOut className="w-4 h-4" />
              </Button>
            </div>
          ) : (
          <div className="p-3 border-t border-border">
            <div className="flex items-center gap-3 mb-2 p-1.5">
              <div className="sidebar-avatar">
                {profile?.first_name?.[0]}{profile?.last_name?.[0]}
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-sm font-semibold text-foreground truncate">
                  {profile?.first_name} {profile?.last_name}
                </p>
                <p className="text-xs text-muted-foreground truncate">{profile?.email}</p>
              </div>
            </div>
            <div className="mb-2 hidden items-center gap-1 lg:flex">
              <ThemeSwitcher />
              <LanguageSwitcher />
              <NotificationBell />
            </div>
            <Button
              variant="ghost"
              className="h-11 w-full justify-start gap-2 text-muted-foreground"
              onClick={() => signOut()}
            >
              <LogOut className="w-4 h-4" />
              {t("auth.logout")}
            </Button>
          </div>
          )}
        </div>
      </aside>

      {/* Overlay for mobile */}
      <AnimatePresence>
        {sidebarOpen && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            className="fixed inset-0 bg-background/80 backdrop-blur-sm z-30 lg:hidden"
            onClick={() => setSidebarOpen(false)}
          />
        )}
      </AnimatePresence>
    </>
  );
};
