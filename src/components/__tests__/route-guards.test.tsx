import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { ProtectedRoute, getRedirectPathForRoles } from "@/components/ProtectedRoute";
import { ownTenantPath } from "@/lib/tenant-path";
import { TenantRoute } from "@/components/TenantRoute";

const mockNavigate = vi.fn();
const mockUseAuth = vi.fn();
const mockUseTenant = vi.fn();
const mockUsePublicTenant = vi.fn();
const mockSetCurrentTenant = vi.fn();

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual<typeof import("react-router-dom")>("react-router-dom");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

vi.mock("@/contexts/AuthContext", () => ({
  useAuth: () => mockUseAuth(),
}));

vi.mock("@/contexts/TenantContext", () => ({
  useTenant: () => mockUseTenant(),
}));

vi.mock("@/hooks/usePublicTenant", () => ({
  usePublicTenant: (slug: string | undefined) => mockUsePublicTenant(slug),
}));

vi.mock("@/components/auth/TwoFactorChallenge", () => ({
  TwoFactorChallenge: ({ onSuccess }: { onSuccess: () => void }) => (
    <button onClick={onSuccess}>2FA Challenge</button>
  ),
}));

// Contrôle d'abonnement testé à part (SubscriptionGate.test.tsx) : ici, seule
// la résolution de l'établissement par TenantRoute est en jeu.
vi.mock("@/components/SubscriptionGate", () => ({
  SubscriptionGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock("@/components/ui/skeleton", () => ({
  Skeleton: ({ className }: { className?: string }) => <div data-testid="skeleton" className={className} />,
}));

describe("getRedirectPathForRoles", () => {
  it("returns tenant-aware admin path for admin roles", () => {
    expect(getRedirectPathForRoles(["TENANT_ADMIN"], "lasource")).toBe("/lasource/admin");
  });

  it("returns teacher path for teacher roles", () => {
    expect(getRedirectPathForRoles(["TEACHER"], "isc-paris")).toBe("/isc-paris/teacher");
  });

  // R4 (recette E2E des portails) : ALUMNI et SECRETARY étaient ignorés et
  // renvoyés vers la page publique « / ».
  it.each([
    ["ALUMNI", "/lasource/alumni"],
    ["SECRETARY", "/lasource/admin"],
    ["ACCOUNTANT", "/lasource/admin"],
    ["DEPARTMENT_HEAD", "/lasource/department"],
    ["STUDENT", "/lasource/student"],
    ["PARENT", "/lasource/parent"],
  ])("sends %s to its own portal", (role, path) => {
    expect(getRedirectPathForRoles([role as never], "lasource")).toBe(path);
  });

  it("falls back to root when no business role is found", () => {
    expect(getRedirectPathForRoles([])).toBe("/");
  });
});

describe("ProtectedRoute", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUseTenant.mockReturnValue({
      tenant: { id: "tenant-1", slug: "lasource" },
      setCurrentTenant: mockSetCurrentTenant,
      isLoading: false,
    });
  });

  it("renders children for an allowed role", () => {
    mockUseAuth.mockReturnValue({
      user: { id: "user-1" },
      isLoading: false,
      roles: ["TEACHER"],
      hasRole: (role: string) => role === "TEACHER",
      mustChangePassword: false,
      tenant: { id: "tenant-1", slug: "lasource" },
      isMfaVerified: true,
    });

    render(
      <MemoryRouter initialEntries={["/lasource/teacher"]}>
        <Routes>
          <Route
            path="/:tenantSlug/teacher"
            element={
              <ProtectedRoute allowedRoles={["TEACHER"]}>
                <div>Teacher dashboard</div>
              </ProtectedRoute>
            }
          />
        </Routes>
      </MemoryRouter>,
    );

    expect(screen.getByText("Teacher dashboard")).toBeInTheDocument();
    expect(mockNavigate).not.toHaveBeenCalled();
  });

  it("redirects unauthenticated users to the tenant auth route", async () => {
    mockUseAuth.mockReturnValue({
      user: null,
      isLoading: false,
      roles: [],
      hasRole: () => false,
      mustChangePassword: false,
      tenant: null,
      isMfaVerified: true,
    });

    render(
      <MemoryRouter initialEntries={["/lasource/admin?tab=overview"]}>
        <Routes>
          <Route
            path="/:tenantSlug/admin"
            element={
              <ProtectedRoute allowedRoles={["TENANT_ADMIN"]}>
                <div>Admin dashboard</div>
              </ProtectedRoute>
            }
          />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith("/lasource/auth", {
        state: { from: "/lasource/admin?tab=overview" },
        replace: true,
      });
    });
  });

  it("replaces the history entry when a signed-in user has no role", async () => {
    // L'option replace était passée en 3e argument de navigate() et ignorée :
    // « Retour » ramenait sur la page qui redirige aussitôt.
    mockUseAuth.mockReturnValue({
      user: { id: "user-1" },
      isLoading: false,
      roles: [],
      hasRole: () => false,
      mustChangePassword: false,
      tenant: { id: "tenant-1", slug: "lasource" },
      isMfaVerified: true,
    });

    render(
      <MemoryRouter initialEntries={["/lasource/admin"]}>
        <Routes>
          <Route
            path="/:tenantSlug/admin"
            element={
              <ProtectedRoute allowedRoles={["TENANT_ADMIN"]}>
                <div>Admin dashboard</div>
              </ProtectedRoute>
            }
          />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith("/lasource/auth", {
        state: { from: "/lasource/admin" },
        replace: true,
      });
    });
  });

  it("renders the MFA challenge when verification is missing", () => {
    mockUseAuth.mockReturnValue({
      user: { id: "user-1" },
      isLoading: false,
      roles: ["TEACHER"],
      hasRole: (role: string) => role === "TEACHER",
      mustChangePassword: false,
      tenant: { id: "tenant-1", slug: "lasource" },
      isMfaVerified: false,
    });

    render(
      <MemoryRouter initialEntries={["/lasource/teacher"]}>
        <Routes>
          <Route
            path="/:tenantSlug/teacher"
            element={
              <ProtectedRoute allowedRoles={["TEACHER"]}>
                <div>Teacher dashboard</div>
              </ProtectedRoute>
            }
          />
        </Routes>
      </MemoryRouter>,
    );

    expect(screen.getByText("2FA Challenge")).toBeInTheDocument();
  });
});

describe("TenantRoute", () => {
  beforeEach(() => {
    mockUseAuth.mockReturnValue({
      user: null,
      isLoading: false,
      tenant: null,
      isSuperAdmin: () => false,
    });
    mockNavigate.mockReset();
    mockUsePublicTenant.mockReset();
    mockUsePublicTenant.mockReturnValue({ data: undefined, isLoading: false });
    mockSetCurrentTenant.mockReset();
  });

  it("resolves the public tenant by slug and syncs the tenant context", async () => {
    const publicTenant = { id: "tenant-2", slug: "isc-paris" };
    mockUseTenant.mockReturnValue({
      tenant: null,
      setCurrentTenant: mockSetCurrentTenant,
      isLoading: false,
    });
    mockUsePublicTenant.mockReturnValue({ data: publicTenant, isLoading: false });

    render(
      <MemoryRouter initialEntries={["/isc-paris/admin"]}>
        <Routes>
          <Route
            path="/:tenantSlug/admin"
            element={
              <TenantRoute>
                <div>Tenant content</div>
              </TenantRoute>
            }
          />
        </Routes>
      </MemoryRouter>,
    );

    expect(mockUsePublicTenant).toHaveBeenCalledWith("isc-paris");
    await waitFor(() => {
      expect(mockSetCurrentTenant).toHaveBeenCalledWith(publicTenant);
    });
  });

  it("renders children when the tenant slug matches", async () => {
    mockUseTenant.mockReturnValue({
      tenant: { id: "tenant-2", slug: "isc-paris" },
      setCurrentTenant: mockSetCurrentTenant,
      isLoading: false,
    });

    render(
      <MemoryRouter initialEntries={["/isc-paris/admin"]}>
        <Routes>
          <Route
            path="/:tenantSlug/admin"
            element={
              <TenantRoute>
                <div>Tenant content</div>
              </TenantRoute>
            }
          />
        </Routes>
      </MemoryRouter>,
    );

    expect(await screen.findByText("Tenant content")).toBeInTheDocument();
  });
});

describe("ownTenantPath", () => {
  it("rewrites a foreign tenant URL onto the user's own slug, same path", () => {
    expect(ownTenantPath("/temoin/admin/students", "temoin", "lasource", false)).toBe("/lasource/admin/students");
  });

  it("does nothing on the user's own tenant, for SUPER_ADMIN, or without slugs", () => {
    expect(ownTenantPath("/lasource/admin", "lasource", "lasource", false)).toBeNull();
    expect(ownTenantPath("/temoin/admin", "temoin", "lasource", true)).toBeNull();
    expect(ownTenantPath("/temoin/admin", "temoin", null, false)).toBeNull();
    expect(ownTenantPath("/super-admin", undefined, "lasource", false)).toBeNull();
  });
});

describe("ProtectedRoute — URL d'un autre établissement", () => {
  const renderAdmin = (path: string) =>
    render(
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route
            path="/:tenantSlug/admin/*"
            element={
              <ProtectedRoute allowedRoles={["TENANT_ADMIN", "SUPER_ADMIN"]}>
                <div>Admin dashboard</div>
              </ProtectedRoute>
            }
          />
        </Routes>
      </MemoryRouter>,
    );

  const asUser = (roles: string[]) =>
    mockUseAuth.mockReturnValue({
      user: { id: "user-1" },
      isLoading: false,
      roles,
      hasRole: (role: string) => roles.includes(role),
      mustChangePassword: false,
      tenant: { id: "tenant-1", slug: "lasource" },
      isMfaVerified: true,
    });

  beforeEach(() => {
    mockNavigate.mockReset();
    mockUseTenant.mockReturnValue({
      tenant: { id: "tenant-2", slug: "temoin" },
      setCurrentTenant: mockSetCurrentTenant,
      isLoading: false,
    });
  });

  it("renvoie un admin vers son établissement, sans rien afficher de l'autre", async () => {
    asUser(["TENANT_ADMIN"]);
    renderAdmin("/temoin/admin/students?tab=list");

    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith("/lasource/admin/students?tab=list", { replace: true });
    });
    expect(screen.queryByText("Admin dashboard")).not.toBeInTheDocument();
  });

  it("laisse le SUPER_ADMIN consulter un autre établissement", () => {
    asUser(["SUPER_ADMIN"]);
    renderAdmin("/temoin/admin/students");

    expect(screen.getByText("Admin dashboard")).toBeInTheDocument();
    expect(mockNavigate).not.toHaveBeenCalled();
  });

  it("ne redirige pas sur son propre établissement", () => {
    asUser(["TENANT_ADMIN"]);
    renderAdmin("/lasource/admin/students");

    expect(screen.getByText("Admin dashboard")).toBeInTheDocument();
    expect(mockNavigate).not.toHaveBeenCalled();
  });
});
