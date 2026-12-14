import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useQuery } from "@tanstack/react-query";
import {
  useDepartments,
  useCreateDepartment,
  useUpdateDepartment,
  useDeleteDepartment,
  useBulkDeleteDepartments,
  Department
} from "@/queries/departments";
import { useTenant } from "@/contexts/TenantContext";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle
} from "@/components/ui/alert-dialog";
import { toast } from "sonner";
import { userQueries } from "@/queries/users";
import { usePrograms } from "@/queries/programs";

// New Modular Components
import { DepartmentHeader } from "@/components/departments/DepartmentHeader";
import { DepartmentTable } from "@/components/departments/DepartmentTable";
import { DepartmentFormDialog } from "@/components/departments/DepartmentFormDialog";

const Departments = () => {
  const { t } = useTranslation();
  const { tenant } = useTenant();
  const [isDialogOpen, setIsDialogOpen] = useState(false);
  const [editingDepartment, setEditingDepartment] = useState<Department | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [showBulkDeleteConfirm, setShowBulkDeleteConfirm] = useState(false);

  // Pagination state
  const [currentPage, setCurrentPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  // Queries
  const { data: departments = [], isLoading } = useDepartments(tenant?.id);
  const { data: programs = [] } = usePrograms(tenant?.id);

  const { data: headAccounts } = useQuery({
    ...userQueries.all(tenant?.id || "", { page: 1, pageSize: 100, role: "DEPARTMENT_HEAD" }),
    enabled: !!tenant?.id && isDialogOpen,
  });
  const heads = (headAccounts?.users ?? []).map((u) => ({
    id: u.id,
    name: [u.first_name, u.last_name].filter(Boolean).join(" ") || u.email,
  }));

  // Mutations
  const createMutation = useCreateDepartment();
  const updateMutation = useUpdateDepartment();
  const deleteMutation = useDeleteDepartment();
  const bulkDeleteMutation = useBulkDeleteDepartments();

  const isPending = createMutation.isPending || updateMutation.isPending;

  // --- Handlers ---
  const handleToggleSelectAll = () => {
    if (selectedIds.length === filteredDepartments.length) {
      setSelectedIds([]);
    } else {
      setSelectedIds(filteredDepartments.map((d) => d.id));
    }
  };

  const handleToggleSelectOne = (id: string) => {
    if (selectedIds.includes(id)) {
      setSelectedIds(selectedIds.filter((sid) => sid !== id));
    } else {
      setSelectedIds([...selectedIds, id]);
    }
  };

  const handleBulkDelete = async () => {
    if (!tenant?.id) return;
    try {
      await bulkDeleteMutation.mutateAsync({ ids: selectedIds, tenantId: tenant.id });
      toast.success(t("departments.bulkDeleteSuccess", { count: selectedIds.length }));
      setSelectedIds([]);
      setShowBulkDeleteConfirm(false);
    } catch (error) {
      // Error handled by mutation
    }
  };

  const handleSubmit = async (formData: any) => {
    if (!tenant?.id) return;

    const payload = {
      tenant_id: tenant.id,
      name: formData.name,
      code: formData.code ? formData.code.toUpperCase() : null,
      description: formData.description || null,
    };

    try {
      if (editingDepartment) {
        await updateMutation.mutateAsync({
          id: editingDepartment.id,
          // Envoyé seulement s'il change : une simple correction de nom ne touche pas au chef.
          updates: formData.head_id === editingDepartment.head_id
            ? payload
            : { ...payload, head_id: formData.head_id },
        });
        toast.success(t("departments.updateSuccess"));
      } else {
        await createMutation.mutateAsync({ ...payload, head_id: formData.head_id });
        toast.success(t("departments.createSuccess"));
      }
      setIsDialogOpen(false);
      setEditingDepartment(null);
    } catch (error) {
      // Error handled by mutation
    }
  };

  const handleDelete = async (id: string) => {
    if (!tenant?.id) return;
    if (confirm(t("departments.deleteConfirm"))) {
      deleteMutation.mutate({ id, tenantId: tenant.id });
    }
  };

  const handleEdit = (dept: Department) => {
    setEditingDepartment(dept);
    setIsDialogOpen(true);
  };

  const handleAddClick = () => {
    setEditingDepartment(null);
    setIsDialogOpen(true);
  };

  // --- Filtering ---
  const filteredDepartments = departments.filter(dept =>
    dept.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
    (dept.code || "").toLowerCase().includes(searchQuery.toLowerCase())
  );

  return (
    <div className="space-y-6">
      <DepartmentHeader
        selectedCount={selectedIds.length}
        onBulkDelete={() => setShowBulkDeleteConfirm(true)}
        onAddClick={handleAddClick}
      />

      <DepartmentTable
        departments={filteredDepartments}
        programs={programs}
        isLoading={isLoading}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        selectedIds={selectedIds}
        onToggleSelectAll={handleToggleSelectAll}
        onToggleSelectOne={handleToggleSelectOne}
        onEdit={handleEdit}
        onDelete={handleDelete}
        currentPage={currentPage}
        onPageChange={setCurrentPage}
        pageSize={pageSize}
        onPageSizeChange={setPageSize}
      />

      <DepartmentFormDialog
        open={isDialogOpen}
        onOpenChange={(open) => { setIsDialogOpen(open); if (!open) setEditingDepartment(null); }}
        editingDepartment={editingDepartment}
        onSubmit={handleSubmit}
        isPending={isPending}
        heads={heads}
      />

      <AlertDialog open={showBulkDeleteConfirm} onOpenChange={setShowBulkDeleteConfirm}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("departments.bulkDeleteTitle")}</AlertDialogTitle>
            <AlertDialogDescription>
              {t("departments.bulkDeleteDesc", { count: selectedIds.length })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("common.cancel")}</AlertDialogCancel>
            <AlertDialogAction onClick={handleBulkDelete} className="bg-destructive text-destructive-foreground hover:bg-destructive/90">
              {t("common.delete")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};

export default Departments;
