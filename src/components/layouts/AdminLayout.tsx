import { EducationModuleGate } from "@/components/EducationModuleGate";
import { useEducationModules } from "@/hooks/useEducationModules";
import { Link, Outlet, useLocation, useNavigate, useParams } from "react-router-dom";
import { useTenant } from "@/contexts/TenantContext";
import { useRealtimeMessages } from "@/hooks/useRealtimeMessages";
import { useTranslation } from "react-i18next";
import { motion, AnimatePresence } from "framer-motion";
import { ScrollProgress } from "@/components/ui/scroll-progress";
import {
  GraduationCap,
  Users,
  BookOpen,
  CreditCard,
  BarChart3,
  Home,
  Settings,
  LogOut,
  Menu,
  X,
  Calendar,
  CalendarDays,
  Layers,
  Clock,
  School,
  FileText,
  UsersRound,
  Activity,
  QrCode,
  MessageSquare,
  UserCheck,
  Building2,
  Landmark,
  Award,
  Library,
  CalendarCheck,
  Monitor,
  Download,
  Brain,
  PartyPopper,
  UsersIcon,
  Briefcase,
  Receipt,
  ChevronDown,
  ChevronRight,
  LayoutDashboard,
  UserCog,
  Wallet,
  ClipboardList,
  Megaphone,
  Cog,
  Shield,
  TestTube2,
  ShoppingCart,
  Package,
  Target,
  ScanLine,
  Search,
  Globe,
  Upload,
  Inbox,
  PanelLeftClose,
  PanelLeftOpen
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { activeHref } from "@/lib/nav-active";
import { useAuth } from "@/contexts/AuthContext";
import { useState, useMemo, useEffect, useRef, useCallback } from "react";
import { NotificationBell } from "@/components/notifications/NotificationBell";
// ChatBot removed (rendered globally in App.tsx)
import { LanguageSwitcher } from "@/components/LanguageSwitcher";
import { ThemeSwitcher } from "@/components/ThemeSwitcher";
import { TenantBranding } from "@/components/TenantBranding";
import { TenantSwitcher } from "@/components/layouts/TenantSwitcher";
import { MobileBottomNav } from "@/components/layouts/MobileBottomNav";
import { PageTransition } from "@/components/layouts/PageTransition";
import { useStudentLabel } from "@/hooks/useStudentLabel";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import { useSettings } from "@/hooks/useSettings";
import { useTenantUrl } from "@/hooks/useTenantUrl";
import { Permission, hasPermission } from "@/lib/permissions";
import { useTerminology } from "@/hooks/useTerminology";
import { sidebarWidthClass, useSidebarCollapsed } from "@/hooks/useSidebarCollapsed";
import { GlobalSearch } from "@/components/search/GlobalSearch";
import { OfflineBanner, OfflineStatusDot } from "@/components/offline/OfflineBanner";
// AIChatWidget rendered globally in App.tsx

interface NavItem {
  href: string;
  label: string;
  icon: any;
  permission?: Permission; // Added Permission check
}

interface NavSection {
  id: string;
  title: string;
  icon: any;
  items: NavItem[];
  defaultOpen?: boolean;
}

export const AdminLayout = () => {
  const { isPathEnabled } = useEducationModules();
  const location = useLocation();
  const navigate = useNavigate();
  const { tenantSlug } = useParams<{ tenantSlug: string }>(); // Hook for tenant-aware routing
  const { signOut, profile, hasRole, roles } = useAuth();
  const { studentsLabel, StudentsLabel } = useStudentLabel();
  const { termLabel, termsLabel, levelLabel, classroomLabel, subjectLabel, subjectsLabel, isUniversity } = useTerminology();
  const { settings } = useSettings();
  const { getTenantUrl } = useTenantUrl();
  const { tenant, isLoading: isTenantLoading } = useTenant(); // Add useTenant hook

  useRealtimeMessages();

  const [sidebarOpen, setSidebarOpen] = useState(false);
  const { t } = useTranslation();
  const { collapsed, rail, toggle: toggleCollapsed } = useSidebarCollapsed();

  const isLeft = settings?.sidebar_position !== "right";
  const isCompact = settings?.sidebar_layout === "compact";
  const menuConfig = settings?.menu_config || {};

  const isSuperAdmin = hasRole("SUPER_ADMIN");

  // Global Search State
  const [searchOpen, setSearchOpen] = useState(false);

  // Keyboard Shortcut for Search
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (e.key === "k" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        setSearchOpen((open) => !open);
      }
    };
    document.addEventListener("keydown", down);
    return () => document.removeEventListener("keydown", down);
  }, []);

  // Stable refs for functions that shouldn't trigger re-renders
  const hasRoleRef = useRef(hasRole);
  hasRoleRef.current = hasRole;
  const getTenantUrlRef = useRef(getTenantUrl);
  getTenantUrlRef.current = getTenantUrl;

  // Redirection Logic for Onboarding — using stable deps only
  const onboardingCompleted = tenant?.settings?.onboarding_completed;
  const tenantId = tenant?.id;
  useEffect(() => {
    // Wait for the tenant fetch to actually resolve — right after a fresh
    // login `tenant` is briefly undefined, which made onboardingCompleted
    // falsy and bounced already-onboarded admins back into the wizard
    // (audit P1: onboarding loop on re-login).
    if (isTenantLoading || !tenantId || onboardingCompleted) return;
    if (!hasRoleRef.current("TENANT_ADMIN") && !hasRoleRef.current("DIRECTOR")) return;

    const url = `/${tenantSlug}/admin/onboarding`;
    if (location.pathname !== url) {
      navigate(url, { replace: true });
    }
  }, [isTenantLoading, tenantId, onboardingCompleted, tenantSlug, location.pathname, navigate]);

  // Define all sections with permissions (memoized to prevent infinite re-renders)
  const allNavSections: NavSection[] = useMemo(() => [
    {
      id: "overview",
      title: t("nav.overview"),
      icon: LayoutDashboard,
      defaultOpen: true,
      items: [
        { href: getTenantUrl("/admin"), label: t("nav.dashboard"), icon: Home, permission: "dashboard:admin" },
        { href: getTenantUrl("/admin/analytics"), label: t("nav.analytics"), icon: BarChart3, permission: "dashboard:admin" },
        { href: getTenantUrl("/admin/ai-insights"), label: t("nav.aiInsights"), icon: Brain, permission: "ai:read" },
        { href: getTenantUrl("/admin/decision-support"), label: isUniversity ? t("nav.strategicAnalysis") : t("nav.decisionBoard"), icon: Target, permission: "dashboard:admin" },
        { href: getTenantUrl("/admin/ministry-reporting"), label: isUniversity ? t("nav.higherEdReporting") : t("nav.institutionalReporting"), icon: Shield, permission: "dashboard:admin" },
        ...(isSuperAdmin ? [{ href: getTenantUrl("/admin/tenants"), label: t("nav.tenants"), icon: Building2 }] : []),
      ],
    },
    {
      id: "guides",
      title: t("nav.guides"),
      icon: BookOpen,
      items: [
        { href: getTenantUrl("/admin/testing-guide"), label: t("nav.testingGuide"), icon: TestTube2, permission: "guides:read" },
        { href: getTenantUrl("/admin/university-guide"), label: isUniversity ? t("nav.universityGuide") : t("nav.schoolGuide"), icon: BookOpen, permission: "guides:read" },
        { href: getTenantUrl("/admin/documentation"), label: t("nav.documentation"), icon: BookOpen, permission: "guides:read" },
      ],
    },
    {
      id: "academicManagement",
      title: t("nav.academicManagement"),
      icon: GraduationCap,
      items: [
        { href: getTenantUrl("/admin/admissions"), label: t("nav.admissions"), icon: BookOpen, permission: "admissions:read" },
        { href: getTenantUrl("/admin/students"), label: StudentsLabel, icon: Users, permission: "students:read" },
        { href: getTenantUrl("/admin/class-lists"), label: isUniversity ? t("nav.enrollmentLists") : t("nav.classLists"), icon: ClipboardList, permission: "enrollments:read" },
        { href: getTenantUrl("/admin/enrollments"), label: t("nav.enrollments"), icon: UserCheck, permission: "enrollments:read" },
        { href: getTenantUrl("/admin/teachers"), label: t("nav.teachers"), icon: GraduationCap, permission: "teachers:read" },
        { href: getTenantUrl("/admin/grades"), label: t("nav.grades"), icon: BarChart3, permission: "grades:read" },
        { href: getTenantUrl("/admin/report-cards"), label: t("nav.reportCards"), icon: FileText, permission: "report_cards:read" },
        { href: getTenantUrl("/admin/certificates"), label: t("nav.certificates"), icon: Award, permission: "certificates:read" },
        { href: getTenantUrl("/admin/scan"), label: t("nav.attendanceScan"), icon: ScanLine, permission: "attendance:read" },
        { href: getTenantUrl("/admin/kiosk-devices"), label: t("nav.kioskDevices"), icon: ScanLine, permission: "settings:read" },
      ],
    },
    {
      id: "structure",
      title: t("nav.structure"),
      icon: Building2,
      items: [
        { href: getTenantUrl("/admin/academic-years"), label: t("nav.academicYears"), icon: Calendar, permission: "academic_years:manage" },
        { href: getTenantUrl("/admin/terms"), label: isUniversity ? t("nav.evaluationPeriods") : termsLabel, icon: CalendarDays, permission: "terms:manage" },
        { href: getTenantUrl("/admin/semesters"), label: t("nav.semesters"), icon: CalendarDays, permission: "terms:manage" },
        { href: getTenantUrl("/admin/teaching-units"), label: t("nav.teachingUnits"), icon: BookOpen, permission: "subjects:manage" },
        { href: getTenantUrl("/admin/levels"), label: levelLabel, icon: Layers, permission: "levels:manage" },
        { href: getTenantUrl("/admin/classrooms"), label: classroomLabel, icon: School, permission: "classrooms:manage" },
        { href: getTenantUrl("/admin/subjects"), label: subjectsLabel, icon: FileText, permission: "subjects:manage" },
        { href: getTenantUrl("/admin/academic-rules"), label: t("nav.academicRules"), icon: ClipboardList, permission: "settings:manage" },
        { href: getTenantUrl("/admin/campuses"), label: t("nav.campuses"), icon: Home, permission: "settings:manage" },
        { href: getTenantUrl("/admin/faculties"), label: t("nav.faculties"), icon: Landmark, permission: "faculties:manage" },
        { href: getTenantUrl("/admin/departments"), label: t("nav.departments"), icon: Building2, permission: "departments:read" },
        { href: getTenantUrl("/admin/programs"), label: t("nav.programs"), icon: GraduationCap, permission: "classrooms:manage" },
      ],
    },
    {
      id: "planning",
      title: t("nav.planning"),
      icon: Calendar,
      items: [
        { href: getTenantUrl("/admin/schedule"), label: t("nav.schedule"), icon: Clock, permission: "schedule:read" },
        { href: getTenantUrl("/admin/calendar"), label: t("nav.calendar"), icon: CalendarDays, permission: "settings:read" }, // Calendar often global
        { href: getTenantUrl("/admin/bookings"), label: t("nav.bookings"), icon: CalendarCheck, permission: "rooms:read" },
        { href: getTenantUrl("/admin/events"), label: t("nav.events"), icon: PartyPopper, permission: "events:read" },
      ],
    },
    {
      id: "attendance",
      title: t("nav.attendance"),
      icon: Activity,
      items: [
        { href: getTenantUrl("/admin/badges"), label: t("nav.badges"), icon: QrCode, permission: "attendance:manage" },
        { href: getTenantUrl("/admin/live-attendance"), label: t("nav.liveAttendance"), icon: Activity, permission: "attendance:read" },
        { href: getTenantUrl("/admin/teacher-hours"), label: t("nav.teacherHours"), icon: Clock, permission: "teacher_progress:read" },
      ],
    },
    {
      id: "financesSection",
      title: t("nav.financesSection"),
      icon: Wallet,
      items: [
        { href: getTenantUrl("/admin/finances"), label: t("nav.finances"), icon: CreditCard, permission: "fees:read" },
        { href: getTenantUrl("/admin/inventory"), label: t("nav.inventory"), icon: Package, permission: "invoices:read" },
        { href: getTenantUrl("/admin/orders"), label: t("nav.orderReception"), icon: ShoppingCart, permission: "invoices:read" },
        { href: getTenantUrl("/admin/accounting-exports"), label: t("nav.accountingExports"), icon: Receipt, permission: "fees:manage" },
      ],
    },
    {
      id: "learning",
      title: t("nav.learning"),
      icon: Monitor,
      items: [
        { href: getTenantUrl("/admin/elearning"), label: t("nav.elearning"), icon: Monitor, permission: "homework:read" },
        { href: getTenantUrl("/admin/library"), label: t("nav.library"), icon: Library, permission: "homework:read" }, // Loose permission mapping
        { href: getTenantUrl("/admin/gamification"), label: t("nav.gamification"), icon: Award, permission: "school_life:read" },
      ],
    },
    {
      id: "studentLife",
      title: t("nav.studentLife"),
      icon: UsersIcon,
      items: [
        { href: getTenantUrl("/admin/clubs"), label: t("nav.clubs"), icon: UsersIcon, permission: "events:read" },
        { href: getTenantUrl("/admin/careers"), label: t("nav.careers"), icon: GraduationCap, permission: "users:read" },
        { href: getTenantUrl("/admin/alumni-mentors"), label: t("nav.alumniMentors"), icon: Users, permission: "users:read" },
        { href: getTenantUrl("/admin/alumni-requests"), label: t("nav.alumniRequests"), icon: FileText, permission: "users:read" },
        // Sensitive nominative alerts: visible only to roles accepted by the API,
        // never to teachers, students or parents with broad read permissions.
        ...(roles.some(role => ["TENANT_ADMIN", "DIRECTOR", "SUPER_ADMIN"].includes(role))
          ? [{ href: getTenantUrl("/admin/early-warnings"), label: t("nav.earlyWarnings"), icon: Brain, permission: "students:read" as Permission }]
          : []),
      ],
    },
    {
      id: "communication",
      title: t("nav.communication"),
      icon: Megaphone,
      items: [
        { href: getTenantUrl("/admin/messages"), label: t("nav.messages"), icon: MessageSquare, permission: "messages:read" },
        { href: getTenantUrl("/admin/announcements"), label: t("nav.announcements"), icon: Megaphone, permission: "messages:admin" },
        { href: getTenantUrl("/admin/surveys"), label: t("nav.surveys"), icon: ClipboardList, permission: "tenant:manage" },
        { href: getTenantUrl("/admin/forums"), label: t("nav.forums"), icon: MessageSquare, permission: "tenant:manage" },
      ],
    },
    {
      id: "administration",
      title: t("nav.administration"),
      icon: Cog,
      items: [
        { href: getTenantUrl("/admin/users"), label: t("nav.users"), icon: UsersRound, permission: "users:read" },
        { href: getTenantUrl("/admin/hr"), label: t("nav.hr"), icon: Briefcase, permission: "hr_directory:read" }, // onglets filtrés par hr_leave / hr_contracts / hr_payroll
        { href: getTenantUrl("/admin/security"), label: t("nav.security"), icon: Shield, permission: "tenant:manage" },
        { href: getTenantUrl("/admin/exports"), label: t("nav.exports"), icon: Download, permission: "students:export" },
        { href: getTenantUrl("/admin/data-import"), label: t("nav.dataImport"), icon: Upload, permission: "students:import" },
        { href: getTenantUrl("/admin/audit-logs"), label: t("nav.auditLogs"), icon: Activity, permission: "tenant:manage" },
        { href: getTenantUrl("/admin/incidents"), label: t("nav.incidents"), icon: Shield, permission: "tenant:manage" },
        { href: getTenantUrl("/admin/data-quality"), label: t("nav.dataQuality"), icon: Activity, permission: "settings:manage" },
        { href: getTenantUrl("/admin/public-pages"), label: t("nav.publicPages"), icon: Globe, permission: "settings:manage" },
        { href: getTenantUrl("/admin/public-pages/messages"), label: t("nav.receivedMessages"), icon: Inbox, permission: "settings:manage" },
        { href: getTenantUrl("/admin/settings"), label: t("nav.settings"), icon: Settings, permission: "settings:read" },
      ],
    },
  ], [t, getTenantUrl, isSuperAdmin, roles, StudentsLabel, termsLabel, levelLabel, classroomLabel, subjectsLabel, isUniversity]);

  // Filter sections and items based on permissions
  const navSections = useMemo(() => {
    return allNavSections
      .map(section => {
        // Filter items based on permission
        const filteredItems = section.items.filter(item => {
          if (!isPathEnabled(item.href)) return false;
          if (!item.permission) return true; // Show if no permission required (public/basic)
          return hasPermission(roles, item.permission);
        });

        return {
          ...section,
          items: filteredItems,
          title: menuConfig[section.id]?.label || section.title
        };
      })
      .filter(section => {
        // Only show section if it has items and is enabled in config
        return section.items.length > 0 && menuConfig[section.id]?.enabled !== false;
      });
  }, [allNavSections, roles, menuConfig, isPathEnabled]); // Recalculate when roles change

  // Mobile bottom nav items - most used actions (memoized to prevent infinite re-renders)
  const mobileNavItems = useMemo(() => [
    { href: getTenantUrl("/admin"), label: t("nav.home"), icon: Home },
    { href: getTenantUrl("/admin/students"), label: StudentsLabel, icon: Users },
    { href: getTenantUrl("/admin/scan"), label: t("nav.scan"), icon: ScanLine },
    { href: getTenantUrl("/admin/finances"), label: t("nav.finances"), icon: CreditCard },
    { href: getTenantUrl("/admin/messages"), label: t("nav.messages"), icon: MessageSquare },
    { href: getTenantUrl("/admin/settings"), label: t("nav.settings"), icon: Settings },
  ].filter(item => {
    // Basic filter for mobile nav items using same permission logic manually mapped
    if (item.href.includes("students")) return hasPermission(roles, "students:read");
    if (item.href.includes("finances")) return hasPermission(roles, "fees:read");
    if (item.href.includes("messages")) return hasPermission(roles, "messages:read");
    if (item.href.includes("settings")) return hasPermission(roles, "settings:read");
    return true; // Dashboard always visible usually
  }), [t, getTenantUrl, StudentsLabel, roles]);

  const currentHref = activeHref(location.pathname, navSections.flatMap(section => section.items.map(item => item.href)));
  const isItemActive = (href: string) => href === currentHref;

  const isSectionActive = (section: NavSection) => {
    return section.items.some(item => isItemActive(item.href));
  };

  return (
    <div className="min-h-screen bg-muted/30">
      <ScrollProgress />
      <OfflineBanner />
      {/* Mobile Header */}
      <header className="lg:hidden fixed top-0 left-0 right-0 h-14 bg-card/95 backdrop-blur-xl border-b border-border flex items-center justify-between px-3 z-50 safe-top">
        <TenantBranding size="sm" showName={true} />
        <div className="flex items-center gap-1">
          <ThemeSwitcher />
          <LanguageSwitcher />
          <NotificationBell />
          <Button
            variant="ghost"
            size="icon"
            onClick={() => setSidebarOpen(!sidebarOpen)}
            className="touch-target"
            aria-label={sidebarOpen ? t("nav.closeMenu") : t("nav.openMenu")}
          >
            {sidebarOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </Button>
        </div>
      </header>

      <div className={cn("flex", !isLeft && "flex-row-reverse")}>
        {/* Sidebar */}
        {/* Desktop: sticky, full viewport height, scrolls on its own — the
            page height is the content's, not the (long) menu's. */}
        <aside className={cn(
          "fixed inset-y-0 left-0 z-50 bg-card border-r border-border transform transition-[transform,width] duration-200 ease-in-out",
          "lg:translate-x-0 lg:sticky lg:top-0 lg:h-screen lg:shrink-0",
          sidebarWidthClass(collapsed),
          sidebarOpen ? "translate-x-0" : "-translate-x-full"
        )}>
          <div className="flex flex-col h-full">
            {/* Logo + collapse toggle (desktop) */}
            <div className={cn("border-b border-border hidden lg:flex items-center gap-2", rail ? "flex-col p-2" : "p-4")}>
              <div className="flex-1 min-w-0">
                <TenantBranding subtitle={rail ? undefined : t("portal.adminSpace")} showName={!rail} size={rail ? "sm" : "md"} />
              </div>
              <Button
                variant="ghost"
                size="icon"
                onClick={toggleCollapsed}
                title={rail ? t("nav.expandSidebar") : t("nav.collapseSidebar")}
                aria-label={rail ? t("nav.expandSidebar") : t("nav.collapseSidebar")}
              >
                {rail ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
              </Button>
            </div>

            {!rail && (
              <div className="mt-4">
                <TenantSwitcher />
              </div>
            )}

            {/* Mobile close button */}
            <div className="p-3 border-b border-border lg:hidden flex items-center justify-between mt-14">
              <TenantBranding size="sm" showName={true} />
              <Button variant="ghost" size="icon" onClick={() => setSidebarOpen(false)} aria-label={t("nav.closeMenu")}>
                <X className="h-5 w-5" />
              </Button>
            </div>

            {/* Navigation */}
            <nav className="flex-1 p-2 overflow-y-auto no-scrollbar">
              {rail
                ? navSections.map((section, index) => (
                  <RailSection
                    key={index}
                    section={section}
                    isItemActive={isItemActive}
                    divider={index > 0}
                  />
                ))
                : navSections.map((section, index) => (
                  <NavSectionComponent
                    key={index}
                    section={section}
                    isActive={isSectionActive(section)}
                    isItemActive={isItemActive}
                    onItemClick={() => setSidebarOpen(false)}
                    isCompact={isCompact}
                  />
                ))}
            </nav>

            {/* User Section */}
            {rail ? (
              <div className="p-2 border-t border-border bg-muted/30 flex flex-col items-center gap-1">
                <Link
                  to={getTenantUrl("/admin/profile")}
                  title={t("nav.profile")}
                  aria-label={t("nav.profile")}
                  className="w-10 h-10 rounded-xl bg-gradient-primary flex items-center justify-center text-white font-semibold shadow-colored"
                >
                  {profile?.first_name?.[0]}{profile?.last_name?.[0]}
                </Link>
                <NotificationBell />
                <Button variant="ghost" size="icon" onClick={signOut} title={t("auth.logout")} aria-label={t("auth.logout")}>
                  <LogOut className="w-4 h-4" />
                </Button>
              </div>
            ) : (
            <div className="p-3 border-t border-border bg-muted/30">
              <div className="flex items-center gap-3 mb-2">
                <div className="w-10 h-10 shrink-0 rounded-xl bg-gradient-primary flex items-center justify-center text-white font-semibold shadow-colored">
                  {profile?.first_name?.[0]}{profile?.last_name?.[0]}
                </div>
                <div className="flex-1 min-w-0">
                  <p className="text-sm font-medium text-foreground truncate">
                    {profile?.first_name} {profile?.last_name}
                  </p>
                  <p className="text-xs text-muted-foreground truncate">{profile?.email}</p>
                </div>
              </div>
              <div className="hidden lg:flex items-center justify-between mb-2">
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={() => setSearchOpen(true)}
                    title={t("nav.searchShortcut")}
                    aria-label={t("nav.searchApp")}
                  >
                    <Search className="h-4 w-4" />
                  </Button>
                  <ThemeSwitcher />
                  <LanguageSwitcher />
                  <NotificationBell />
                  <div className="px-1">
                    <OfflineStatusDot />
                  </div>
              </div>
              <Link to={getTenantUrl("/admin/profile")} onClick={() => setSidebarOpen(false)}>
                <Button
                  variant="ghost"
                  className="w-full justify-start gap-2 rounded-xl h-11 mb-2 text-muted-foreground hover:text-foreground hover:bg-muted"
                >
                  <UserCog className="w-4 h-4" />
                  {t("nav.profile")}
                </Button>
              </Link>
              <Button
                variant="outline"
                className="w-full justify-start gap-2 rounded-xl h-11"
                onClick={signOut}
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
              className="fixed inset-0 bg-background/80 backdrop-blur-sm z-40 lg:hidden"
              onClick={() => setSidebarOpen(false)}
            />
          )}
        </AnimatePresence>

        {/* Main Content */}
        <main className="flex-1 min-w-0 pt-14 lg:pt-0 pb-20 lg:pb-0 min-h-screen w-full overflow-x-hidden">
          <AnimatePresence mode="wait">
            <PageTransition key={location.pathname}>
              <div className="page-container">
                <EducationModuleGate><Outlet /></EducationModuleGate>
              </div>
            </PageTransition>
          </AnimatePresence>
        </main>
      </div>

      {/* Mobile Bottom Nav */}
      <MobileBottomNav items={mobileNavItems} />

      {/* AI Support Chat Widget is rendered globally in App.tsx */}

      {/* Global Search */}
      <GlobalSearch open={searchOpen} onOpenChange={setSearchOpen} />
    </div>
  );
};

interface NavSectionComponentProps {
  section: NavSection;
  isActive: boolean;
  isItemActive: (href: string) => boolean;
  onItemClick: () => void;
  isCompact?: boolean;
}

const NavSectionComponent = ({ section, isActive, isItemActive, onItemClick, isCompact }: NavSectionComponentProps) => {
  const [isOpen, setIsOpen] = useState(section.defaultOpen || isActive);

  useEffect(() => {
    if (isActive) setIsOpen(true);
  }, [isActive]);

  return (
    <Collapsible open={isOpen} onOpenChange={setIsOpen} className="mb-1">
      <CollapsibleTrigger asChild>
        <button
          className={cn(
            "w-full flex items-center justify-between px-3 py-2 rounded-lg text-sm font-medium transition-colors",
            isActive
              ? "bg-primary/10 text-primary"
              : "text-muted-foreground hover:bg-muted hover:text-foreground",
            isCompact && "py-1.5"
          )}
        >
          <div className="flex items-center gap-2">
            <section.icon className="w-4 h-4" />
            <span>{section.title}</span>
          </div>
          {isOpen ? (
            <ChevronDown className="w-4 h-4" />
          ) : (
            <ChevronRight className="w-4 h-4" />
          )}
        </button>
      </CollapsibleTrigger>
      <CollapsibleContent className="pl-4 mt-1 space-y-0.5">
        {section.items.map((item) => {
          const active = isItemActive(item.href);
          return (
            <Link
              key={item.href}
              to={item.href}
              onClick={onItemClick}
              className={cn(
                "flex items-center gap-2 px-3 py-2 rounded-lg text-sm transition-all duration-200 group relative",
                active
                  ? "bg-primary text-primary-foreground shadow-md shadow-primary/20 font-medium"
                  : "text-muted-foreground hover:bg-primary/10 hover:text-primary",
                isCompact && "py-1"
              )}
            >
              <item.icon className={cn(
                "w-4 h-4 transition-transform group-hover:scale-110",
                active ? "text-primary-foreground" : "text-muted-foreground group-hover:text-primary"
              )} />
              <span className="truncate">{item.label}</span>
              {active && (
                <motion.div
                  layoutId="active-nav"
                  className="absolute left-0 w-1 h-4 bg-primary-foreground rounded-r-full"
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                />
              )}
            </Link>
          );
        })}
      </CollapsibleContent>
    </Collapsible>
  );
};

interface RailSectionProps {
  section: NavSection;
  isItemActive: (href: string) => boolean;
  divider: boolean;
}

/** Collapsed desktop sidebar: one icon per page, label as tooltip. */
const RailSection = ({ section, isItemActive, divider }: RailSectionProps) => (
  <div className={cn("flex flex-col items-center gap-1", divider && "mt-2 pt-2 border-t border-border")}>
    {section.items.map((item) => {
      const active = isItemActive(item.href);
      return (
        <Link
          key={item.href}
          to={item.href}
          title={item.label}
          aria-label={item.label}
          className={cn(
            "flex items-center justify-center w-10 h-10 rounded-lg transition-colors",
            active
              ? "bg-primary text-primary-foreground shadow-md shadow-primary/20"
              : "text-muted-foreground hover:bg-primary/10 hover:text-primary"
          )}
        >
          <item.icon className="w-5 h-5" />
        </Link>
      );
    })}
  </div>
);
