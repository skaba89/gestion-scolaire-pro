import { useState, useMemo, useEffect } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { useTenant } from "@/contexts/TenantContext";
import { useAuth } from "@/contexts/AuthContext";
import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Badge } from "@/components/ui/badge";
import { Settings2 } from "lucide-react";

import { AdminMessageComposer } from "@/components/messages/AdminMessageComposer";
import { UserImport } from "@/components/users/UserImport";
import { PendingUsersList } from "@/components/users/PendingUsersList";
import { useStudentLabel } from "@/hooks/useStudentLabel";
import {
  userQueries,
  useUpdateUserStatus,
  useDeleteUserAccount,
  AppRole,
  UserWithRoles
} from "@/queries/users";

// Modular Components
import { UserStats } from "@/components/admin/users/UserStats";
import { UserFilters } from "@/components/admin/users/UserFilters";
import { UserTable } from "@/components/admin/users/UserTable";
import { UserSecuritySettings } from "@/components/admin/users/UserSecuritySettings";
import { UserRoles } from "@/components/admin/users/UserRoles";
import { UserCreateDialog } from "@/components/admin/users/UserCreateDialog";
import { UserManagementDialogs } from "@/components/admin/users/UserManagementDialogs";
import { AppRole as AppRoleType } from "@/lib/types";
import { hasPermission } from "@/lib/permissions";
import { useTenantUrl } from "@/hooks/useTenantUrl";
import { toast } from "sonner";
import { toList } from "@/lib/api-list";

const UsersPage = () => {
  const { t } = useTranslation();
  const { tenant } = useTenant();
  const { hasRole, user: currentUser, roles } = useAuth(); // Destructure roles
  const { studentLabel, studentsLabel } = useStudentLabel();
  const navigate = useNavigate();
  const { getTenantUrl } = useTenantUrl();

  // State
  const [searchQuery, setSearchQuery] = useState("");
  const [roleFilter, setRoleFilter] = useState<string>("all");
  const [currentPage, setCurrentPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  // Reset to page 1 when filters change
  useEffect(() => {
    setCurrentPage(1);
  }, [searchQuery, roleFilter]);

  // Dialog Control States (passed to UserManagementDialogs)
  const [selectedUser, setSelectedUser] = useState<UserWithRoles | null>(null);
  const [isAddRoleOpen, setIsAddRoleOpen] = useState(false);
  const [isEditUserOpen, setIsEditUserOpen] = useState(false);
  const [isResetPasswordOpen, setIsResetPasswordOpen] = useState(false);
  const [resetPasswordUser, setResetPasswordUser] = useState<UserWithRoles | null>(null);

  // Queries & Mutations
  const { data, isLoading } = useQuery(userQueries.all(tenant?.id || "", {
    page: currentPage,
    pageSize,
    role: roleFilter,
    search: searchQuery
  }));

  const users = data?.users || [];
  const totalCount = data?.totalCount || 0;

  const updateStatusMutation = useUpdateUserStatus(tenant?.id || "");
  const deleteAccountMutation = useDeleteUserAccount(tenant?.id || "");

  // Computed & Filtered Data - Still used for SuperAdmin filtering which is complex for server
  const finalUsers = useMemo(() => {
    // A platform SUPER_ADMIN (tenant_id=NULL, not a member of any
    // establishment) must never appear in an establishment's user
    // management screen — not even to another SUPER_ADMIN browsing that
    // establishment. There is no legitimate reason to manage the platform
    // account from inside a tenant's admin panel, and showing it here
    // previously (conditioned on the viewer's own role) invited confusion
    // about who actually belongs to this establishment.
    return users.filter((user) => !user.roles.includes("SUPER_ADMIN"));
  }, [users]);

  const isAdmin = hasRole("TENANT_ADMIN") || hasRole("SUPER_ADMIN");

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4">
        <div>
          <h1 className="text-2xl font-display font-bold text-foreground">
            {t("users.pageTitle")}
          </h1>
          <p className="text-muted-foreground">
            {t("users.pageSubtitle", { label: studentsLabel })}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <AdminMessageComposer />
          <UserImport onImportComplete={() => { }} />
          <UserCreateDialog />
          {isAdmin && (
            <Button
              variant="outline"
              onClick={() => {
                const tabsTrigger = document.querySelector('[value="security"]') as HTMLElement;
                tabsTrigger?.click();
              }}
              className="gap-2"
            >
              <Settings2 className="w-4 h-4" />
              {t("users.configuration")}
            </Button>
          )}
        </div>
      </div>

      <UserStats
        roleCounts={data?.roleCounts}
        roleFilter={roleFilter}
        setRoleFilter={setRoleFilter}
      />

      <Tabs defaultValue="users" className="w-full">
        <TabsList className="bg-muted/50 p-1 mb-8">
          <TabsTrigger value="users">{t("users.tabActive")}</TabsTrigger>
          <TabsTrigger value="pending" className="relative">
            {t("users.tabPending")}
            <Badge className="ml-2 bg-primary text-[10px] h-4 px-1">{t("users.badgeNew")}</Badge>
          </TabsTrigger>
          <TabsTrigger value="roles">{t("users.tabRoles")}</TabsTrigger>
          {hasPermission(roles, "users:assign_roles") && <TabsTrigger value="security">{t("users.tabSecurity")}</TabsTrigger>}
        </TabsList>

        <TabsContent value="users" className="space-y-4">
          <UserFilters
            userCount={totalCount}
            searchQuery={searchQuery}
            setSearchQuery={setSearchQuery}
            roleFilter={roleFilter}
            setRoleFilter={setRoleFilter}
          />

          <UserTable
            users={finalUsers}
            isLoading={isLoading}
            totalCount={totalCount}
            currentPage={currentPage}
            pageSize={pageSize}
            onPageChange={setCurrentPage}
            onPageSizeChange={setPageSize}
            onEdit={async (user) => {
              if (user.roles.includes("STUDENT")) {
                const response = await apiClient.get("/students/", {
                  params: { user_id: user.id }
                });
                // The endpoint returns { items, total }: reading `.results`
                // left an object here and `.find` threw a TypeError.
                const students = toList<{ id: string; user_id?: string | null }>(response.data);
                const studentMatch = students.find((s) => s.user_id === user.id);

                if (studentMatch) {
                  navigate(getTenantUrl(`/admin/students/${studentMatch.id}`));
                  return;
                }
              }

              if (user.roles.includes("TEACHER")) {
                // Teachers are in the profiles table, and the Teachers page shows all users with TEACHER role.
                navigate(getTenantUrl(`/admin/teachers`));
                toast.info(t("users.teacherEditInfo"));
                return;
              }

              setSelectedUser(user);
              setIsEditUserOpen(true);
            }}
            onDelete={(user) => {
              if (confirm(t("users.deleteConfirm"))) {
                deleteAccountMutation.mutate(user.id);
              }
            }}
            onToggleStatus={(user) => {
              updateStatusMutation.mutate({ userId: user.id, isActive: !user.is_active });
            }}
            onManageRoles={(user) => {
              setSelectedUser(user);
              setIsAddRoleOpen(true);
            }}
            onResetPassword={(user) => {
              setResetPasswordUser(user);
              setIsResetPasswordOpen(true);
            }}
            currentUserId={currentUser?.id}
            isSuperAdmin={hasRole("SUPER_ADMIN")}
          />
        </TabsContent>

        <TabsContent value="pending">
          <PendingUsersList />
        </TabsContent>

        <TabsContent value="roles">
          <UserRoles />
        </TabsContent>

        {isAdmin && (
          <TabsContent value="security">
            <UserSecuritySettings tenantId={tenant?.id} />
          </TabsContent>
        )}
      </Tabs>

      {/* Extracted Dialogs */}
      <UserManagementDialogs
        selectedUser={selectedUser}
        isAddRoleOpen={isAddRoleOpen}
        setIsAddRoleOpen={setIsAddRoleOpen}
        isResetPasswordOpen={isResetPasswordOpen}
        setIsResetPasswordOpen={setIsResetPasswordOpen}
        resetPasswordUser={resetPasswordUser}
        setResetPasswordUser={setResetPasswordUser}
        isEditUserOpen={isEditUserOpen}
        setIsEditUserOpen={setIsEditUserOpen}
      />
    </div>
  );
};

export default UsersPage;
