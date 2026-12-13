import { lazy } from "react";
import { Route, Navigate } from "react-router-dom";
import { ProtectedRoute } from "@/components/ProtectedRoute";

const Index = lazy(() => import("@/pages/Index"));
const Auth = lazy(() => import("@/pages/Auth"));
const ChangePassword = lazy(() => import("@/pages/ChangePassword"));
const AdmissionForm = lazy(() => import("@/pages/public/AdmissionForm"));
const TenantLanding = lazy(() => import("@/pages/public/TenantLanding"));
const AdmissionInfo = lazy(() => import("@/pages/public/AdmissionInfo"));
const EnrollmentHub = lazy(() => import("@/pages/public/EnrollmentHub"));
const ApplicationStatus = lazy(() => import("@/pages/public/ApplicationStatus"));
const ReEnrollment = lazy(() => import("@/pages/public/ReEnrollment"));
const Programs = lazy(() => import("@/pages/public/Programs"));
const PublicOffer = lazy(() => import("@/pages/public/PublicOffer"));
const PublicCalendar = lazy(() => import("@/pages/public/PublicCalendar"));
const Contact = lazy(() => import("@/pages/public/Contact"));
const Install = lazy(() => import("@/pages/Install"));
const Privacy = lazy(() => import("@/pages/public/Privacy"));
const TermsOfService = lazy(() => import("@/pages/public/Terms"));
const CreateTenant = lazy(() => import("@/pages/admin/CreateTenant"));
const SchoolFlowHomePage = lazy(() => import("@/pages/public/SchoolFlowHomePage"));
const PublicDirectory = lazy(() => import("@/pages/public/PublicDirectory"));
const ConnectionHub = lazy(() => import("@/pages/public/ConnectionHub"));
const Bootstrap = lazy(() => import("@/pages/Bootstrap"));
const ForgotPassword = lazy(() => import("@/pages/ForgotPassword"));
const ResetPassword = lazy(() => import("@/pages/ResetPassword"));
const Pricing = lazy(() => import("@/pages/public/Pricing"));
const Register = lazy(() => import("@/pages/public/Register"));
const KioskScanPage = lazy(() => import("@/pages/public/KioskScanPage"));

export const PublicRoutes = () => {
    return (
        <>
            {/* Academy Guinéenne marketing homepage */}
            <Route path="/" element={<SchoolFlowHomePage />} />

            {/* Connection hub — search school & open branded login */}
            <Route path="/connexion" element={<ConnectionHub />} />

            {/* Institution directory */}
            <Route path="/annuaire" element={<PublicDirectory />} />

            {/* Legacy index (kept for compatibility) */}
            <Route path="/app" element={<Index />} />
            <Route path="/auth" element={<Auth />} />
            {/* Sans cette route, « login » est pris pour l'identifiant d'une école. */}
            <Route path="/login" element={<Navigate to="/auth" replace />} />
            <Route path="/change-password" element={
                <ProtectedRoute>
                    <ChangePassword />
                </ProtectedRoute>
            } />
            <Route path="/ecole/:tenantSlug" element={<TenantLanding />} />
            {/* Annuaires (2026-11-25) : formations et implantations d'un établissement. */}
            <Route path="/ecole/:tenantSlug/offre" element={<PublicOffer />} />
            <Route path="/info/:tenantSlug" element={<AdmissionInfo />} />
            <Route path="/admissions/:tenantSlug" element={<AdmissionForm />} />

            {/* Online enrollment portal (3 paths) */}
            <Route path="/inscription/:tenantSlug" element={<EnrollmentHub />} />
            <Route path="/inscription/:tenantSlug/statut" element={<ApplicationStatus />} />
            <Route path="/inscription/:tenantSlug/reinscription" element={<ReEnrollment />} />

            {/* Demo Routes — "lasource" was a placeholder slug from the
                homepage's old hardcoded SAMPLE_SCHOOLS demo data, which
                never matched any real tenant. Not linked from any UI (only
                reachable by typing the URL), but redirecting to a
                nonexistent tenant is still broken; send to the real
                directory instead. */}
            <Route path="/demo" element={<Navigate to="/annuaire" replace />} />
            <Route path="/demo/admissions" element={<Navigate to="/annuaire" replace />} />

            <Route path="/programmes/:tenantSlug" element={<Programs />} />
            <Route path="/calendrier/:tenantSlug" element={<PublicCalendar />} />
            <Route path="/contact/:tenantSlug" element={<Contact />} />
            <Route path="/kiosk/:tenantSlug" element={<KioskScanPage />} />
            <Route path="/install" element={<Install />} />
            <Route path="/privacy" element={<Privacy />} />
            <Route path="/terms" element={<TermsOfService />} />

            {/* Create Tenant */}
            <Route path="/admin/create-tenant" element={
                <ProtectedRoute>
                    <CreateTenant />
                </ProtectedRoute>
            } />

            {/* Password reset flow */}
            <Route path="/forgot-password" element={<ForgotPassword />} />
            <Route path="/reset-password" element={<ResetPassword />} />

            {/* Pricing page */}
            <Route path="/tarifs" element={<Pricing />} />

            {/* Self-service school registration */}
            <Route path="/inscription" element={<Register />} />

            {/* Bootstrap — initial super admin setup */}
            <Route path="/bootstrap" element={<Bootstrap />} />
        </>
    );
};
