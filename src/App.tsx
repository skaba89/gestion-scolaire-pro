import { EducationModuleFeature } from "@/components/EducationModuleGate";
import { Suspense, lazy, memo, useEffect } from "react";
import { HelmetProvider } from "react-helmet-async";
import { Toaster } from "@/components/ui/toaster";
import { Toaster as Sonner } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { QueryClient } from "@tanstack/react-query";
import { PersistQueryClientProvider } from "@tanstack/react-query-persist-client";
import {
  OFFLINE_CACHE_BUSTER,
  OFFLINE_CACHE_MAX_AGE_MS,
  clearOfflineCache,
  offlinePersister,
  shouldDehydrateQuery,
} from "@/lib/offline-persistence";
import { keptOfflineWorkOwner, purgeAllOfflineData, purgeOfflineReferenceData } from "@/offline/purge";
import { useOfflineQueueSync } from "@/hooks/useOfflineQueueSync";
import { BrowserRouter, Routes, Route } from "react-router-dom";
import { AuthProvider } from "@/contexts/AuthContext";
import { TenantProvider } from "@/contexts/TenantContext";
import { ThemeProvider } from "@/contexts/ThemeContext";
import OfflineIndicator from "@/components/pwa/OfflineIndicator";
import { NotificationPrompt } from "@/components/notifications/NotificationPrompt";
import { SkipLinks } from "@/components/accessibility/SkipLinks";
import { NativeAppProvider } from "@/components/native/NativeAppProvider";
import { AuthSyncProvider } from "@/components/providers/AuthSyncProvider";
import { SettingsProvider } from "@/components/providers/SettingsProvider";
import { DynamicThemeProvider } from "@/components/providers/DynamicThemeProvider";
import { TenantHead } from "@/components/providers/TenantHead";
import { AIChatWidget } from "@/components/ai/AIChatWidget";
import { useOneSignalInit } from "@/hooks/useOneSignalInit";

// Components
import { ProtectedRoute } from "@/components/ProtectedRoute";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { PortalErrorBoundary } from "@/components/common/PortalErrorBoundary";

// Layouts
import { AdminLayout } from "@/components/layouts/AdminLayout";
import { ParentLayout } from "@/components/layouts/ParentLayout";
import { TeacherLayout } from "@/components/layouts/TeacherLayout";
import { StudentLayout } from "@/components/layouts/StudentLayout";
import { AlumniLayout } from "@/components/layouts/AlumniLayout";
import { DepartmentLayout } from "@/components/layouts/DepartmentLayout";
import { TenantRoute } from "@/components/TenantRoute";

// Lazy-loaded pages
const NotFound = lazy(() => import("./pages/NotFound"));
const TenantLanding = lazy(() => import("./pages/public/TenantLanding"));
const PublicPageView = lazy(() => import("./pages/public/PublicPageView"));
const SuperAdminDashboard = lazy(() => import("./pages/superadmin/SuperAdminDashboard"));
const SuperAdminProfile = lazy(() => import("./pages/admin/ProfileSettings"));
const CreateTenantWithAdmin = lazy(() => import("./pages/superadmin/CreateTenantWithAdmin"));
const SaaSDashboard = lazy(() => import("./pages/superadmin/SaaSDashboard"));
const TenantCapacity = lazy(() => import("./pages/superadmin/TenantCapacity"));
const SubscriptionRequests = lazy(() => import("./pages/superadmin/SubscriptionRequests"));
const TenantAuth = lazy(() => import("./pages/TenantAuth"));
const TenantSettings = lazy(() => import("./pages/superadmin/TenantSettings"));
const ChangePassword = lazy(() => import("./pages/ChangePassword"));

const PageLoader = () => (
    <div className="flex items-center justify-center min-h-screen">
        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-primary"></div>
    </div>
);

// Route modules
import { PublicRoutes } from "./routes/PublicRoutes";
import { AdminRoutes } from "./routes/AdminRoutes";
import { TeacherRoutes } from "./routes/TeacherRoutes";
import { ParentRoutes } from "./routes/ParentRoutes";
import { StudentRoutes } from "./routes/StudentRoutes";
import { AlumniRoutes } from "./routes/AlumniRoutes";
import { DepartmentRoutes } from "./routes/DepartmentRoutes";

// Layouts
import { SuperAdminLayout } from "@/components/layouts/SuperAdminLayout";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30 * 1000,
      gcTime: 5 * 60 * 1000,
      retry: (failureCount, error: any) => {
        // Do not retry on 4xx errors (client mistakes)
        const status = error?.response?.status;
        if (status && status >= 400 && status < 500) return false;
        return failureCount < 2;
      },
      retryDelay: (attemptIndex) => Math.min(1000 * 2 ** attemptIndex, 30000),
      refetchOnWindowFocus: false,
    },
    mutations: {
      onError: (error: any) => {
        // Swallow errors silently at global level — each mutation handles its own toast
        if (import.meta.env.DEV) {
          console.error('[QueryClient] Mutation error:', error);
        }
      },
    },
  },
});

const AppContent = memo(() => {
  // Clear React Query cache on auth logout/clear events
  useEffect(() => {
    const handleClearCache = () => {
      queryClient.clear();
      // Purge aussi le cache offline persisté et la file de brouillons
      // (règle : rien ne survit au logout ni au changement d'utilisateur).
      clearOfflineCache();
      // Toutes les bases IndexedDB hors ligne : file d'envoi, brouillons et
      // élèves mis en cache (noms de mineurs), pas seulement la file.
      // Exception (V15) : session expirée sans déconnexion voulue → les
      // saisies non envoyées sont gardées pour leur auteur, seules les
      // données de référence sont effacées (voir offline/purge.ts).
      void (keptOfflineWorkOwner() ? purgeOfflineReferenceData() : purgeAllOfflineData());
    };
    window.addEventListener('auth:clear-cache', handleClearCache);
    return () => window.removeEventListener('auth:clear-cache', handleClearCache);
  }, []);

  // Initialize OneSignal Web Push for PWA/browser users
  // (Native Capacitor push is handled separately in useNativePushNotifications)
  useOneSignalInit();

  // Rejoue les brouillons offline (présences) au démarrage et au retour réseau
  useOfflineQueueSync();

  return (
    <>
      <Toaster />
      <Sonner position="top-right" closeButton richColors />
      <OfflineIndicator />
      <SkipLinks />
      <NotificationPrompt />
      <EducationModuleFeature module="ai"><AIChatWidget /></EducationModuleFeature>
      <main id="main-content">
        <ErrorBoundary>
          <Suspense fallback={<PageLoader />}>
            <Routes>
              {/* 0. Super Admin Routes (no tenant required) */}
              <Route
                path="/super-admin"
                element={
                  <ProtectedRoute allowedRoles={["SUPER_ADMIN"]}>
                    <SuperAdminLayout />
                  </ProtectedRoute>
                }
              >
                <Route index element={<SuperAdminDashboard />} />
                <Route path="saas-dashboard" element={<SaaSDashboard />} />
                <Route path="subscription-requests" element={<SubscriptionRequests />} />
                <Route path="tenants" element={<SuperAdminDashboard />} />
                <Route path="tenants/:tenantId/settings" element={<TenantSettings />} />
                <Route path="tenants/:tenantId/capacity" element={<TenantCapacity />} />
                <Route path="create-tenant" element={<CreateTenantWithAdmin />} />
                <Route path="profile" element={<SuperAdminProfile />} />
              </Route>

              {/* 1. Dashboard Routes (High Priority) */}
              <Route
                path="/:tenantSlug/admin"
                element={
                  <TenantRoute>
                    <ProtectedRoute allowedRoles={["SUPER_ADMIN", "TENANT_ADMIN", "DIRECTOR", "STAFF", "ACCOUNTANT", "SECRETARY"]}>
                      <PortalErrorBoundary>
                        <AdminLayout />
                      </PortalErrorBoundary>
                    </ProtectedRoute>
                  </TenantRoute>
                }
              >
                {AdminRoutes()}
              </Route>

              <Route
                path="/:tenantSlug/parent"
                element={
                  <TenantRoute>
                    <ProtectedRoute allowedRoles={["PARENT"]}>
                      <PortalErrorBoundary>
                        <ParentLayout />
                      </PortalErrorBoundary>
                    </ProtectedRoute>
                  </TenantRoute>
                }
              >
                {ParentRoutes()}
              </Route>

              <Route
                path="/:tenantSlug/teacher"
                element={
                  <TenantRoute>
                    <ProtectedRoute allowedRoles={["TEACHER"]}>
                      <PortalErrorBoundary>
                        <TeacherLayout />
                      </PortalErrorBoundary>
                    </ProtectedRoute>
                  </TenantRoute>
                }
              >
                {TeacherRoutes()}
              </Route>

              <Route
                path="/:tenantSlug/student"
                element={
                  <TenantRoute>
                    <ProtectedRoute allowedRoles={["STUDENT"]}>
                      <PortalErrorBoundary>
                        <StudentLayout />
                      </PortalErrorBoundary>
                    </ProtectedRoute>
                  </TenantRoute>
                }
              >
                {StudentRoutes()}
              </Route>
              
              <Route
                path="/:tenantSlug/alumni"
                element={
                  <TenantRoute>
                    <ProtectedRoute allowedRoles={["ALUMNI", "STUDENT"]}>
                      <PortalErrorBoundary>
                        <AlumniLayout />
                      </PortalErrorBoundary>
                    </ProtectedRoute>
                  </TenantRoute>
                }
              >
                {AlumniRoutes()}
              </Route>

              <Route
                path="/:tenantSlug/department"
                element={
                  <TenantRoute>
                    <ProtectedRoute allowedRoles={["DEPARTMENT_HEAD"]}>
                      <PortalErrorBoundary>
                        <DepartmentLayout />
                      </PortalErrorBoundary>
                    </ProtectedRoute>
                  </TenantRoute>
                }
              >
                {DepartmentRoutes()}
              </Route>

              {/* 2. Specific Public Routes */}
              {PublicRoutes()}

              {/* 2b. Public pages (must be before the catch-all) */}
              <Route path="/:tenantSlug/pages/:pageSlug" element={<PublicPageView />} />

              {/* 2c. Tenant-branded login page */}
              <Route path="/:tenantSlug/auth" element={<TenantAuth />} />
              <Route path="/:tenantSlug/login" element={<TenantAuth />} />

              {/* 2d. Tenant-scoped change-password (must be before catch-all) */}
              <Route path="/:tenantSlug/change-password" element={
                <TenantRoute>
                  <ProtectedRoute>
                    <ChangePassword />
                  </ProtectedRoute>
                </TenantRoute>
              } />

              {/* 3. ROOT Tenant Slug Fallback (Matches /isc-paris, /lasource, etc.) */}
              <Route path="/:tenantSlug" element={<TenantLanding />} />

              {/* 4. Global 404 */}
              <Route path="*" element={<NotFound />} />
            </Routes>
          </Suspense>
        </ErrorBoundary>
      </main>
    </>
  );
});

const App = memo(() => (
  <ErrorBoundary fallback={
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-slate-50 to-slate-100 dark:from-slate-900 dark:to-slate-800 p-4">
      <div className="max-w-md w-full bg-white dark:bg-slate-800 rounded-lg shadow-lg p-8 text-center">
        <div className="flex justify-center mb-6">
          <div className="p-4 bg-red-100 dark:bg-red-900/30 rounded-full">
            <svg xmlns="http://www.w3.org/2000/svg" className="w-8 h-8 text-red-600 dark:text-red-400" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-2.5L13.732 4c-.77-.833-1.964-.833-2.732 0L4.082 16.5c-.77.833.192 2.5 1.732 2.5z" />
            </svg>
          </div>
        </div>
        <h2 className="text-2xl font-bold text-slate-900 dark:text-white mb-2">
          Une erreur est survenue
        </h2>
        <p className="text-slate-600 dark:text-slate-300 mb-6">
          Une erreur inattendue s'est produite lors du chargement de l'application.
        </p>
        <button
          onClick={() => window.location.reload()}
          className="w-full bg-blue-600 hover:bg-blue-700 text-white px-4 py-2 rounded-md font-medium transition-colors"
        >
          Recharger la page
        </button>
      </div>
    </div>
  }>
    <HelmetProvider>
      <PersistQueryClientProvider
        client={queryClient}
        persistOptions={{
          persister: offlinePersister,
          maxAge: OFFLINE_CACHE_MAX_AGE_MS,
          buster: OFFLINE_CACHE_BUSTER,
          dehydrateOptions: { shouldDehydrateQuery },
        }}
      >
        <ThemeProvider defaultTheme="system">
          <TooltipProvider>
            <BrowserRouter>
              <AuthProvider>
                <TenantProvider>
                  <SettingsProvider>
                    <AuthSyncProvider>
                      <DynamicThemeProvider>
                        <TenantHead />
                        <NativeAppProvider>
                          <AppContent />
                        </NativeAppProvider>
                      </DynamicThemeProvider>
                    </AuthSyncProvider>
                  </SettingsProvider>
                </TenantProvider>
              </AuthProvider>
            </BrowserRouter>
          </TooltipProvider>
        </ThemeProvider>
      </PersistQueryClientProvider>
    </HelmetProvider>
  </ErrorBoundary>
));

export default App;
