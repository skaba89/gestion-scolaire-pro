import { EducationModuleGate } from "@/components/EducationModuleGate";
import { useEducationModules } from "@/hooks/useEducationModules";
import { Link, Outlet, useLocation, useNavigate, useParams } from "react-router-dom";
import { useTenant } from "@/contexts/TenantContext";
import { useRealtimeMessages } from "@/hooks/useRealtimeMessages";
import { useTranslation } from "react-i18next";
import { motion, AnimatePresence } from "framer-motion";
import { ScrollProgress } from "@/components/ui/scroll-progress";
import {
  ChevronDown,
  ShieldOff,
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
  PanelLeftOpen,
  ClipboardCheck,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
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
import { useSettings } from "@/hooks/useSettings";
import { useTenantUrl } from "@/hooks/useTenantUrl";
import { Permission, hasPermission } from "@/lib/permissions";
import { areaPages, currentPlace, deniedPage, visibleAreas, type MenuConfig, type NavArea } from "@/lib/admin-nav";
import { SectionTabs } from "@/components/layouts/SectionTabs";
import { SidebarLink } from "@/components/layouts/SidebarLink";
import { useTerminology } from "@/hooks/useTerminology";
import { sidebarWidthClass, useSidebarCollapsed } from "@/hooks/useSidebarCollapsed";
import { GlobalSearch } from "@/components/search/GlobalSearch";
import { OfflineBanner, OfflineStatusDot } from "@/components/offline/OfflineBanner";
// AIChatWidget rendered globally in App.tsx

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

  // Sept rubriques ; leurs pages s'affichent en onglets (SectionTabs). `configId` garde les réglages
  // « Configuration du menu » déjà enregistrés par les écoles.
  const allNavAreas: NavArea[] = useMemo(() => [
    {
      id: "home", title: t("nav.home"), icon: Home, titleConfigId: "overview",
      groups: [
        {
          id: "overview", configId: "overview", title: t("nav.overview"), asTabs: true,
          items: [
            { href: getTenantUrl("/admin"), label: t("nav.dashboard"), icon: Home, permission: "dashboard:admin" },
            { href: getTenantUrl("/admin/analytics"), label: t("nav.analytics"), icon: BarChart3, permission: "dashboard:admin" },
            { href: getTenantUrl("/admin/decision-support"), label: isUniversity ? t("nav.strategicAnalysis") : t("nav.decisionBoard"), icon: Target, permission: "dashboard:admin" },
            { href: getTenantUrl("/admin/ministry-reporting"), label: isUniversity ? t("nav.higherEdReporting") : t("nav.institutionalReporting"), icon: Shield, permission: "dashboard:admin" },
            { href: getTenantUrl("/admin/ai-insights"), label: t("nav.aiInsights"), icon: Brain, permission: "ai:read" },
            ...(isSuperAdmin ? [{ href: getTenantUrl("/admin/tenants"), label: t("nav.tenants"), icon: Building2 }] : []),
          ],
        },
      ],
    },
    {
      id: "students", title: StudentsLabel, icon: Users,
      groups: [
        {
          id: "studentRecords", configId: "academicManagement", title: t("nav.academicManagement"), asTabs: true,
          items: [
            { href: getTenantUrl("/admin/students"), label: StudentsLabel, icon: Users, permission: "students:read" },
            { href: getTenantUrl("/admin/admissions"), label: t("nav.admissions"), icon: BookOpen, permission: "admissions:read" },
            { href: getTenantUrl("/admin/enrollments"), label: t("nav.enrollments"), icon: UserCheck, permission: "enrollments:read" },
            { href: getTenantUrl("/admin/class-lists"), label: isUniversity ? t("nav.enrollmentLists") : t("nav.classLists"), icon: ClipboardList, permission: "enrollments:read" },
            { href: getTenantUrl("/admin/certificates"), label: t("nav.certificates"), icon: Award, permission: "certificates:read" },
          ],
        },
        {
          id: "studentLife", configId: "studentLife", title: t("nav.studentLife"),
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
      ],
    },
    {
      id: "teaching", title: t("nav.teaching"), icon: BookOpen,
      groups: [
        {
          id: "teachingRecords", configId: "academicManagement", title: t("nav.academicManagement"), asTabs: true,
          items: [
            { href: getTenantUrl("/admin/teachers"), label: t("nav.teachers"), icon: GraduationCap, permission: "teachers:read" },
            { href: getTenantUrl("/admin/grades"), label: t("nav.grades"), icon: BarChart3, permission: "grades:read" },
            { href: getTenantUrl("/admin/report-cards"), label: t("nav.reportCards"), icon: FileText, permission: "report_cards:read" },
          ],
        },
        {
          id: "planning", configId: "planning", title: t("nav.planning"),
          items: [
            { href: getTenantUrl("/admin/schedule"), label: t("nav.schedule"), icon: Clock, permission: "schedule:read" },
            { href: getTenantUrl("/admin/calendar"), label: t("nav.calendar"), icon: CalendarDays, permission: "settings:read" }, // Calendar often global
            { href: getTenantUrl("/admin/bookings"), label: t("nav.bookings"), icon: CalendarCheck, permission: "rooms:read" },
            { href: getTenantUrl("/admin/events"), label: t("nav.events"), icon: PartyPopper, permission: "events:read" },
          ],
        },
        {
          id: "structure", configId: "structure", title: t("nav.structure"),
          items: [
            { href: getTenantUrl("/admin/classrooms"), label: classroomLabel, icon: School, permission: "classrooms:manage" },
            { href: getTenantUrl("/admin/subjects"), label: subjectsLabel, icon: FileText, permission: "subjects:manage" },
            { href: getTenantUrl("/admin/levels"), label: levelLabel, icon: Layers, permission: "levels:manage" },
            { href: getTenantUrl("/admin/programs"), label: t("nav.programs"), icon: GraduationCap, permission: "classrooms:manage" },
            { href: getTenantUrl("/admin/departments"), label: t("nav.departments"), icon: Building2, permission: "departments:read" },
            { href: getTenantUrl("/admin/faculties"), label: t("nav.faculties"), icon: Landmark, permission: "faculties:manage" },
            { href: getTenantUrl("/admin/campuses"), label: t("nav.campuses"), icon: Home, permission: "settings:manage" },
            { href: getTenantUrl("/admin/academic-years"), label: t("nav.academicYears"), icon: Calendar, permission: "academic_years:manage" },
            { href: getTenantUrl("/admin/terms"), label: isUniversity ? t("nav.evaluationPeriods") : termsLabel, icon: CalendarDays, permission: "terms:manage" },
            { href: getTenantUrl("/admin/semesters"), label: t("nav.semesters"), icon: CalendarDays, permission: "terms:manage" },
            { href: getTenantUrl("/admin/teaching-units"), label: t("nav.teachingUnits"), icon: BookOpen, permission: "subjects:manage" },
            { href: getTenantUrl("/admin/academic-rules"), label: t("nav.academicRules"), icon: ClipboardList, permission: "settings:manage" },
          ],
        },
        {
          id: "learning", configId: "learning", title: t("nav.learning"),
          items: [
            { href: getTenantUrl("/admin/elearning"), label: t("nav.elearning"), icon: Monitor, permission: "homework:read" },
            { href: getTenantUrl("/admin/library"), label: t("nav.library"), icon: Library, permission: "homework:read" }, // Loose permission mapping
            { href: getTenantUrl("/admin/gamification"), label: t("nav.gamification"), icon: Award, permission: "school_life:read" },
          ],
        },
      ],
    },
    {
      id: "attendance", title: t("nav.attendance"), icon: ClipboardCheck, titleConfigId: "attendance",
      groups: [
        {
          id: "attendance", configId: "attendance", title: t("nav.attendance"), asTabs: true,
          items: [
            { href: getTenantUrl("/admin/live-attendance"), label: t("nav.liveAttendance"), icon: Activity, permission: "attendance:read" },
            { href: getTenantUrl("/admin/badges"), label: t("nav.badges"), icon: QrCode, permission: "attendance:manage" },
            { href: getTenantUrl("/admin/teacher-hours"), label: t("nav.teacherHours"), icon: Clock, permission: "teacher_progress:read" },
          ],
        },
        {
          id: "attendanceDevices", configId: "academicManagement", title: t("nav.attendance"), asTabs: true,
          items: [
            { href: getTenantUrl("/admin/scan"), label: t("nav.attendanceScan"), icon: ScanLine, permission: "attendance:read" },
            { href: getTenantUrl("/admin/kiosk-devices"), label: t("nav.kioskDevices"), icon: ScanLine, permission: "settings:read" },
          ],
        },
      ],
    },
    {
      id: "finances", title: t("nav.financesSection"), icon: Wallet, titleConfigId: "financesSection",
      groups: [
        {
          id: "financesSection", configId: "financesSection", title: t("nav.financesSection"), asTabs: true,
          items: [
            { href: getTenantUrl("/admin/finances"), label: t("nav.finances"), icon: CreditCard, permission: "fees:read" },
            { href: getTenantUrl("/admin/inventory"), label: t("nav.inventory"), icon: Package, permission: "invoices:read" },
            { href: getTenantUrl("/admin/orders"), label: t("nav.orderReception"), icon: ShoppingCart, permission: "invoices:read" },
            { href: getTenantUrl("/admin/accounting-exports"), label: t("nav.accountingExports"), icon: Receipt, permission: "fees:manage" },
          ],
        },
      ],
    },
    {
      id: "communication", title: t("nav.communication"), icon: MessageSquare, titleConfigId: "communication",
      groups: [
        {
          id: "communication", configId: "communication", title: t("nav.communication"), asTabs: true,
          items: [
            { href: getTenantUrl("/admin/messages"), label: t("nav.messages"), icon: MessageSquare, permission: "messages:read" },
            { href: getTenantUrl("/admin/announcements"), label: t("nav.announcements"), icon: Megaphone, permission: "messages:admin" },
            { href: getTenantUrl("/admin/surveys"), label: t("nav.surveys"), icon: ClipboardList, permission: "tenant:manage" },
            { href: getTenantUrl("/admin/forums"), label: t("nav.forums"), icon: MessageSquare, permission: "tenant:manage" },
          ],
        },
      ],
    },
    {
      id: "administration", title: t("nav.administration"), icon: Cog, titleConfigId: "administration",
      groups: [
        {
          id: "administration", configId: "administration", title: t("nav.administration"), asTabs: true,
          items: [
            { href: getTenantUrl("/admin/users"), label: t("nav.users"), icon: UsersRound, permission: "users:read" },
            { href: getTenantUrl("/admin/hr"), label: t("nav.hr"), icon: Briefcase, permission: "hr_directory:read" }, // onglets filtrés par hr_leave / hr_contracts / hr_payroll
            { href: getTenantUrl("/admin/settings"), label: t("nav.settings"), icon: Settings, permission: "settings:read" },
            { href: getTenantUrl("/admin/public-pages"), label: t("nav.publicPages"), icon: Globe, permission: "settings:manage" },
            { href: getTenantUrl("/admin/public-pages/messages"), label: t("nav.receivedMessages"), icon: Inbox, permission: "settings:manage" },
          ],
        },
        {
          id: "dataTracking", configId: "administration", title: t("nav.dataTracking"),
          items: [
            { href: getTenantUrl("/admin/security"), label: t("nav.security"), icon: Shield, permission: "tenant:manage" },
            { href: getTenantUrl("/admin/audit-logs"), label: t("nav.auditLogs"), icon: Activity, permission: "tenant:manage" },
            { href: getTenantUrl("/admin/incidents"), label: t("nav.incidents"), icon: Shield, permission: "tenant:manage" },
            { href: getTenantUrl("/admin/data-quality"), label: t("nav.dataQuality"), icon: Activity, permission: "settings:manage" },
            { href: getTenantUrl("/admin/data-import"), label: t("nav.dataImport"), icon: Upload, permission: "students:import" },
            { href: getTenantUrl("/admin/exports"), label: t("nav.exports"), icon: Download, permission: "students:export" },
          ],
        },
        {
          id: "guides", configId: "guides", title: t("nav.guides"),
          items: [
            { href: getTenantUrl("/admin/documentation"), label: t("nav.documentation"), icon: BookOpen, permission: "guides:read" },
            { href: getTenantUrl("/admin/university-guide"), label: isUniversity ? t("nav.universityGuide") : t("nav.schoolGuide"), icon: BookOpen, permission: "guides:read" },
            { href: getTenantUrl("/admin/testing-guide"), label: t("nav.testingGuide"), icon: TestTube2, permission: "guides:read" },
          ],
        },
      ],
    },
  ], [t, getTenantUrl, isSuperAdmin, roles, StudentsLabel, termsLabel, levelLabel, classroomLabel, subjectsLabel, isUniversity]);

  const menuConfig = settings?.menu_config as MenuConfig | undefined;
  const navAreas = useMemo(
    () => visibleAreas(allNavAreas, { roles, menuConfig: menuConfig ?? {}, isPathEnabled }),
    [allNavAreas, roles, menuConfig, isPathEnabled],
  );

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

  const { href: currentHref, area: currentArea } = currentPlace(location.pathname, navAreas, getTenantUrl("/admin"));
  const denied = deniedPage(location.pathname, allNavAreas, roles, getTenantUrl("/admin"));

  // Menu déplié comme en production : chaque rubrique montre toutes ses pages ; celle de la page
  // courante s'ouvre d'elle-même, les autres se déplient au clic.
  const [openAreas, setOpenAreas] = useState<string[]>([]);
  const currentAreaId = currentArea?.id;
  useEffect(() => {
    if (currentAreaId) setOpenAreas((open) => (open.includes(currentAreaId) ? open : [...open, currentAreaId]));
  }, [currentAreaId]);
  const toggleArea = (id: string) =>
    setOpenAreas((open) => (open.includes(id) ? open.filter((x) => x !== id) : [...open, id]));

  return (
    <div className="min-h-screen bg-background">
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
          "sidebar-surface fixed inset-y-0 left-0 z-50 transform transition-[transform,width] duration-200 ease-in-out",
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
            <nav aria-label={t("nav.mainMenu")} className={cn("flex-1 space-y-1 overflow-y-auto no-scrollbar", rail ? "p-2" : "p-3")}>
              {navAreas.map((area) => {
                const pages = areaPages(area);
                // Menu réduit aux icônes, ou rubrique d'une seule page : un lien direct.
                if (rail || pages.length === 1) {
                  return (
                    <SidebarLink
                      key={area.id}
                      to={pages[0].href}
                      label={area.title}
                      icon={area.icon}
                      active={area === currentArea}
                      rail={rail}
                      compact={isCompact}
                      onClick={() => setSidebarOpen(false)}
                    />
                  );
                }
                const open = openAreas.includes(area.id);
                const panelId = `nav-area-${area.id}`;
                const AreaIcon = area.icon;
                return (
                  <div key={area.id}>
                    <button
                      type="button"
                      onClick={() => toggleArea(area.id)}
                      aria-expanded={open}
                      aria-controls={panelId}
                      className={cn(
                        "flex w-full items-center gap-3 rounded-lg px-3.5 text-sm transition-colors",
                        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                        isCompact ? "h-9" : "h-11",
                        area === currentArea
                          ? "font-semibold text-primary"
                          : "font-medium text-muted-foreground hover:bg-muted hover:text-foreground",
                      )}
                    >
                      <AreaIcon className="h-5 w-5 shrink-0" aria-hidden="true" />
                      <span className="flex-1 truncate text-start">{area.title}</span>
                      <ChevronDown className={cn("h-4 w-4 shrink-0 transition-transform", open && "rotate-180")} aria-hidden="true" />
                    </button>
                    {open && (
                      <div id={panelId} className="mb-1 ms-[1.4rem] mt-0.5 space-y-0.5 border-s border-border ps-2.5">
                        {area.groups.map((group) => (
                          <div key={group.id}>
                            {area.groups.length > 1 && (
                              <p className="px-3 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                                {group.title}
                              </p>
                            )}
                            {group.items.map((item) => (
                              <SidebarLink
                                key={item.href}
                                to={item.href}
                                label={item.label}
                                icon={item.icon}
                                active={item.href === currentHref}
                                compact
                                onClick={() => setSidebarOpen(false)}
                              />
                            ))}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </nav>

            {/* User Section */}
            {rail ? (
              <div className="p-2 border-t border-border flex flex-col items-center gap-1">
                <Link
                  to={getTenantUrl("/admin/profile")}
                  title={t("nav.profile")}
                  aria-label={t("nav.profile")}
                  className="sidebar-avatar"
                >
                  {profile?.first_name?.[0]}{profile?.last_name?.[0]}
                </Link>
                <NotificationBell />
                <Button variant="ghost" size="icon" onClick={signOut} title={t("auth.logout")} aria-label={t("auth.logout")}>
                  <LogOut className="w-4 h-4" />
                </Button>
              </div>
            ) : (
            <div className="p-3 border-t border-border">
              <Link
                to={getTenantUrl("/admin/profile")}
                onClick={() => setSidebarOpen(false)}
                aria-label={t("nav.profile")}
                className="mb-2 flex items-center gap-3 rounded-lg p-1.5 transition-colors hover:bg-muted"
              >
                <span className="sidebar-avatar">{profile?.first_name?.[0]}{profile?.last_name?.[0]}</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-semibold text-foreground">
                    {profile?.first_name} {profile?.last_name}
                  </span>
                  <span className="block truncate text-xs text-muted-foreground">{t("nav.profile")}</span>
                </span>
              </Link>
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
              <Button
                variant="ghost"
                className="h-11 w-full justify-start gap-2 text-muted-foreground"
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
          {currentArea && <SectionTabs area={currentArea} currentHref={currentHref} />}
          <AnimatePresence mode="wait">
            <PageTransition key={location.pathname}>
              <div className="page-container">
                {denied ? (
                  <div role="alert" className="mx-auto mt-10 max-w-lg rounded-xl border border-border bg-card p-8 text-center shadow-sm">
                    <ShieldOff className="mx-auto h-10 w-10 text-muted-foreground" aria-hidden="true" />
                    <h1 className="mt-4 font-display text-xl font-bold">{t("nav.pageDeniedTitle")}</h1>
                    <p className="mt-2 text-sm text-muted-foreground">{t("nav.pageDeniedBody", { page: denied.label })}</p>
                    <Button asChild className="mt-6">
                      <Link to={getTenantUrl("/admin")}>{t("nav.pageDeniedBack")}</Link>
                    </Button>
                  </div>
                ) : (
                  <EducationModuleGate><Outlet /></EducationModuleGate>
                )}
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
