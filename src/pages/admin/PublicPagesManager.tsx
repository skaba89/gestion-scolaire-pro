import { useState, useMemo, useRef } from "react";
import { useTranslation } from "react-i18next";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/api/client";
import { useTenant } from "@/contexts/TenantContext";
import { SectionsBuilder } from "@/components/public-pages/SectionsBuilder";
import { EditorialWorkflowSetting } from "@/components/public-pages/EditorialWorkflowSetting";
import { PublicPageHistory, PublicPagePreview } from "@/components/public-pages/PublicPageHistory";
import type { PublicPageSection } from "@/hooks/usePublicPages";
import { getTenantTemplateGroup } from "@/lib/tenantTemplateGroup";
import { getPageTemplatesFor, type PageTemplate } from "@/lib/publicPageTemplates";
import { toast } from "sonner";
import {
  DndContext,
  closestCenter,
  PointerSensor,
  KeyboardSensor,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  verticalListSortingStrategy,
  useSortable,
  arrayMove,
  sortableKeyboardCoordinates,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import {
  Plus,
  Search,
  FileText,
  MoreHorizontal,
  Pencil,
  Eye,
  ArchiveRestore,
  Copy,
  History,
  Trash2,
  ChevronUp,
  ChevronDown,
  GripVertical,
  Loader2,
  Globe,
  FilePlus,
  Palette,
  LayoutGrid,
  LayoutTemplate,
  Check,
} from "lucide-react";

// shadcn/ui components
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Switch } from "@/components/ui/switch";
import { Checkbox } from "@/components/ui/checkbox";
import { Textarea } from "@/components/ui/textarea";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

// ─── Types ───────────────────────────────────────────────────────────────────

interface PublicPage {
  id: string;
  title: string;
  slug: string;
  page_type: string;
  template: string;
  content: PublicPageSection[];
  is_published: boolean;
  show_in_nav: boolean;
  nav_label: string | null;
  meta_title: string | null;
  meta_description: string | null;
  primary_color: string | null;
  secondary_color: string | null;
  sort_order: number;
  tenant_id: string;
  created_at: string;
  updated_at: string;
  archived_at?: string | null;
}

// La liste (PublicPageListItem) ne contient ni sections, ni SEO, ni couleurs :
// toute modification ou copie part de la page complète (PAGES-WIPE-01).
type PublicPageItem = Omit<
  PublicPage,
  "content" | "meta_title" | "meta_description" | "primary_color" | "secondary_color" | "tenant_id"
>;

// Contenu d'une page, en ligne ou en brouillon (SNAPSHOT_FIELDS côté API).
type PageSnapshot = Pick<
  PublicPage,
  "title" | "slug" | "page_type" | "template" | "content" | "show_in_nav" | "nav_label" |
  "meta_title" | "meta_description" | "primary_color" | "secondary_color"
>;

interface PageDraft {
  snapshot: PageSnapshot;
  revision: string;
}

interface PageFormData {
  title: string;
  slug: string;
  page_type: string;
  template: string;
  is_published: boolean;
  show_in_nav: boolean;
  nav_label: string;
  meta_title: string;
  meta_description: string;
  primary_color: string;
  secondary_color: string;
  sort_order: number;
}

// ─── Constants ───────────────────────────────────────────────────────────────

const PAGE_TYPE_COLORS: Record<string, string> = {
  HOME: "bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200",
  ABOUT: "bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-200",
  ADMISSION: "bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200",
  PROGRAMS: "bg-orange-100 text-orange-800 dark:bg-orange-900 dark:text-orange-200",
  RESEARCH: "bg-indigo-100 text-indigo-800 dark:bg-indigo-900 dark:text-indigo-200",
  CAMPUS: "bg-teal-100 text-teal-800 dark:bg-teal-900 dark:text-teal-200",
  CONTACT: "bg-pink-100 text-pink-800 dark:bg-pink-900 dark:text-pink-200",
  CUSTOM: "bg-gray-100 text-gray-800 dark:bg-gray-900 dark:text-gray-200",
};

const EMPTY_FORM: PageFormData = {
  title: "",
  slug: "",
  page_type: "CUSTOM",
  template: "default",
  is_published: false,
  show_in_nav: false,
  nav_label: "",
  meta_title: "",
  meta_description: "",
  primary_color: "#3b82f6",
  secondary_color: "#1e293b",
  sort_order: 0,
};

// ─── Helpers ─────────────────────────────────────────────────────────────────

async function fetchFullPage(id: string): Promise<PublicPage> {
  const { data } = await apiClient.get<PublicPage>(`/public-pages/${id}/`);
  return data;
}

// Page archivée, ou relecture activée : l'API refuse une modification directe.
const isRefused = (error: unknown) => (error as { response?: { status?: number } })?.response?.status === 409;

function slugify(text: string): string {
  return text
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/(^-|-$)+/g, "");
}

// ─── Component ───────────────────────────────────────────────────────────────

export default function PublicPagesManager() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { tenant } = useTenant();

  const PAGE_TYPES = useMemo<Record<string, string>>(() => ({
    HOME: t("publicPages.typeHome"),
    ABOUT: t("publicPages.typeAbout"),
    ADMISSION: t("publicPages.typeAdmission"),
    PROGRAMS: t("publicPages.typePrograms"),
    RESEARCH: t("publicPages.typeResearch"),
    CAMPUS: t("publicPages.typeCampus"),
    CONTACT: t("publicPages.typeContact"),
    CUSTOM: t("publicPages.typeCustom"),
  }), [t]);

  const TEMPLATES = useMemo<Record<string, string>>(() => ({
    default: t("publicPages.templateDefault"),
    modern: t("publicPages.templateModern"),
    classic: t("publicPages.templateClassic"),
    minimal: t("publicPages.templateMinimal"),
  }), [t]);

  // Filter state
  const [searchQuery, setSearchQuery] = useState("");
  const [filterType, setFilterType] = useState<string>("all");
  const [filterStatus, setFilterStatus] = useState<string>("all");

  // Dialog state
  const [isFormOpen, setIsFormOpen] = useState(false);
  const [editingPage, setEditingPage] = useState<PublicPage | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  // Dernière ouverture demandée : une lecture lente ne remplace jamais un formulaire ouvert après elle.
  const openRequest = useRef(0);

  // Template picker state
  const [isTemplatePickerOpen, setIsTemplatePickerOpen] = useState(false);
  const [selectedTemplateSlugs, setSelectedTemplateSlugs] = useState<Set<string>>(new Set());
  const [isCreatingFromTemplates, setIsCreatingFromTemplates] = useState(false);

  // Delete state
  const [deleteTarget, setDeleteTarget] = useState<PublicPageItem | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);

  // Aperçu privé et historique (CMS-1c)
  const [previewTarget, setPreviewTarget] = useState<PublicPageItem | null>(null);
  // Brouillon existant de la page ouverte, et brouillon repris dans le formulaire
  const [availableDraft, setAvailableDraft] = useState<PageDraft | null>(null);
  const [resumedDraft, setResumedDraft] = useState<PageDraft | null>(null);
  const [historyTarget, setHistoryTarget] = useState<PublicPageItem | null>(null);

  // Form state
  const [form, setForm] = useState<PageFormData>(EMPTY_FORM);
  const [sections, setSections] = useState<PublicPageSection[]>([]);

  // ─── Fetch pages ───────────────────────────────────────────────────────

  const { data: pages = [], isLoading } = useQuery({
    queryKey: ["public-pages", filterType, filterStatus],
    queryFn: async () => {
      const params: Record<string, string> = {};
      if (filterType !== "all") params.page_type = filterType;
      if (filterStatus === "published") params.is_published = "true";
      if (filterStatus === "draft") params.is_published = "false";
      if (filterStatus === "archived") params.archived = "true";
      const response = await apiClient.get<PublicPageItem[]>("/public-pages/", { params });
      return response.data;
    },
    staleTime: 60 * 1000,
  });

  const invalidatePages = () =>
    queryClient.invalidateQueries({ queryKey: ["public-pages"] });

  // ─── Stats ─────────────────────────────────────────────────────────────

  const stats = {
    total: pages.length,
    published: pages.filter((p) => p.is_published).length,
    draft: pages.filter((p) => !p.is_published).length,
  };

  // ─── Filtered pages ────────────────────────────────────────────────────

  const filteredPages = pages
    .filter(
      (p) =>
        p.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
        p.slug.toLowerCase().includes(searchQuery.toLowerCase())
    )
    .sort((a, b) => a.sort_order - b.sort_order);

  // ─── Form helpers ──────────────────────────────────────────────────────

  const updateField = <K extends keyof PageFormData>(
    key: K,
    value: PageFormData[K]
  ) => {
    setForm((prev) => {
      const updated = { ...prev, [key]: value };
      // Auto-generate slug from title
      if (key === "title") {
        // L'adresse d'une page existante ne change que si on modifie le champ Slug.
        if (!editingPage) updated.slug = slugify(value as string);
        // Auto-fill nav_label from title
        if (!prev.nav_label || prev.nav_label === prev.title) {
          updated.nav_label = value as string;
        }
      }
      return updated;
    });
  };

  const openCreateDialog = () => {
    openRequest.current += 1;
    setEditingPage(null);
    setAvailableDraft(null);
    setResumedDraft(null);
    setForm(EMPTY_FORM);
    setSections([]);
    setIsFormOpen(true);
  };

  // ─── Starter templates by establishment type ────────────────────────────
  // Same tenant.type → group classification the actual landing page uses
  // (getTenantTemplateGroup), so what's offered here matches what the
  // homepage will actually render.

  const templateGroup = getTenantTemplateGroup(tenant?.type);
  const existingSlugs = new Set(pages.map((p) => p.slug));
  const availableTemplates = getPageTemplatesFor(templateGroup).filter(
    (tpl) => !existingSlugs.has(tpl.slug)
  );

  const openTemplatePicker = () => {
    setSelectedTemplateSlugs(new Set(availableTemplates.map((t) => t.slug)));
    setIsTemplatePickerOpen(true);
  };

  const toggleTemplateSlug = (slug: string) => {
    setSelectedTemplateSlugs((prev) => {
      const next = new Set(prev);
      if (next.has(slug)) next.delete(slug);
      else next.add(slug);
      return next;
    });
  };

  const handleCreateFromTemplates = async () => {
    const toCreate = availableTemplates.filter((t) => selectedTemplateSlugs.has(t.slug));
    if (toCreate.length === 0) {
      setIsTemplatePickerOpen(false);
      return;
    }
    setIsCreatingFromTemplates(true);
    try {
      // Sequential rather than Promise.all: sort_order needs to reflect
      // the bundle's own ordering, and slug collisions (if the admin
      // creates the same bundle twice) should fail one page at a time
      // with a clear error, not abort the whole batch.
      for (let i = 0; i < toCreate.length; i++) {
        const tpl = toCreate[i];
        await apiClient.post("/public-pages/", {
          title: tpl.title,
          slug: tpl.slug,
          page_type: tpl.page_type,
          content: tpl.content,
          is_published: false,
          show_in_nav: true,
          nav_label: tpl.nav_label,
          sort_order: pages.length + i,
        });
      }
      toast.success(
        toCreate.length === 1
          ? "1 page créée (brouillon)"
          : `${toCreate.length} pages créées (brouillons)`
      );
      setIsTemplatePickerOpen(false);
      invalidatePages();
    } catch {
      toast.error("Une erreur est survenue pendant la création des pages");
    } finally {
      setIsCreatingFromTemplates(false);
    }
  };

  const openEditDialog = async (item: PublicPageItem) => {
    const request = ++openRequest.current;
    let page: PublicPage;
    try {
      page = await fetchFullPage(item.id);
    } catch {
      if (request === openRequest.current) toast.error(t("publicPages.loadError"));
      return;
    }
    if (request !== openRequest.current) return;
    setEditingPage(page);
    setAvailableDraft(null);
    setResumedDraft(null);
    fillForm(page, page);
    setIsFormOpen(true);
    try {
      const { data } = await apiClient.get<PageDraft>(`/public-pages/${item.id}/draft/`);
      if (request === openRequest.current && data?.revision) setAvailableDraft(data);
    } catch {
      // Pas de brouillon (404) ou lecture impossible : sans révision lue, l'API refuse (409)
      // d'écraser un brouillon existant.
    }
  };

  const fillForm = (source: PageSnapshot, page: Pick<PublicPage, "is_published" | "sort_order">) => {
    setForm({
      title: source.title,
      slug: source.slug,
      page_type: source.page_type,
      template: source.template,
      is_published: page.is_published,
      show_in_nav: source.show_in_nav,
      nav_label: source.nav_label || "",
      meta_title: source.meta_title || "",
      meta_description: source.meta_description || "",
      primary_color: source.primary_color || EMPTY_FORM.primary_color,
      secondary_color: source.secondary_color || EMPTY_FORM.secondary_color,
      sort_order: page.sort_order,
    });
    setSections(Array.isArray(source.content) ? source.content : []);
  };

  const resumeDraft = () => {
    if (!editingPage || !availableDraft) return;
    setResumedDraft(availableDraft);
    setAvailableDraft(null);
    fillForm(availableDraft.snapshot, editingPage);
  };

  const closeForm = () => {
    openRequest.current += 1;
    setIsFormOpen(false);
    setEditingPage(null);
    setAvailableDraft(null);
    setResumedDraft(null);
    setSections([]);
  };

  // ─── CRUD operations ───────────────────────────────────────────────────

  const handleSave = async () => {
    if (!form.title.trim()) {
      toast.error(t("publicPages.titleRequired"));
      return;
    }

    setIsSaving(true);
    // Sans couleur propre, la page suit celles de l'établissement : la valeur
    // par défaut du sélecteur ne doit pas être enregistrée à sa place.
    const colorOf = (key: "primary_color" | "secondary_color") =>
      editingPage && !editingPage[key] && form[key] === EMPTY_FORM[key] ? null : form[key] || null;
    try {
      const payload = {
        title: form.title,
        slug: form.slug || slugify(form.title),
        page_type: form.page_type,
        template: form.template,
        content: sections,
        is_published: form.is_published,
        show_in_nav: form.show_in_nav,
        nav_label: form.nav_label || null,
        meta_title: form.meta_title || null,
        meta_description: form.meta_description || null,
        primary_color: colorOf("primary_color"),
        secondary_color: colorOf("secondary_color"),
        sort_order: form.sort_order,
      };

      if (editingPage) {
        await apiClient.put(`/public-pages/${editingPage.id}/`, payload);
        toast.success(t("publicPages.updated"));
      } else {
        await apiClient.post("/public-pages/", payload);
        toast.success(t("publicPages.created"));
      }

      closeForm();
      invalidatePages();
    } catch (error) {
      toast.error(
        isRefused(error)
          ? t("publicPages.directChangeRefused")
          : editingPage
          ? t("publicPages.updateError")
          : t("publicPages.createError")
      );
    } finally {
      setIsSaving(false);
    }
  };

  // Enregistre seulement ce qui a changé : une modification en ligne faite entre-temps sur un autre
  // champ n'est pas reprise à son ancienne valeur dans le brouillon.
  const handleSaveDraft = async () => {
    if (!editingPage) return;
    if (!form.title.trim()) {
      toast.error(t("publicPages.titleRequired"));
      return;
    }
    const source: PageSnapshot = resumedDraft?.snapshot ?? editingPage;
    const colorOf = (key: "primary_color" | "secondary_color") =>
      !source[key] && form[key] === EMPTY_FORM[key] ? null : form[key] || null;
    const values: PageSnapshot = {
      title: form.title,
      slug: form.slug || slugify(form.title),
      page_type: form.page_type,
      template: form.template,
      content: sections,
      show_in_nav: form.show_in_nav,
      nav_label: form.nav_label || null,
      meta_title: form.meta_title || null,
      meta_description: form.meta_description || null,
      primary_color: colorOf("primary_color"),
      secondary_color: colorOf("secondary_color"),
    };
    const original: Record<string, unknown> = { ...source, content: Array.isArray(source.content) ? source.content : [] };
    const comparable = (value: unknown) => JSON.stringify(value === "" ? null : value ?? null);
    const changes = Object.fromEntries(
      Object.entries(values).filter(([key, value]) => comparable(value) !== comparable(original[key]))
    );

    setIsSaving(true);
    try {
      await apiClient.put(`/public-pages/${editingPage.id}/draft/`, { ...changes, revision: resumedDraft?.revision ?? null });
      toast.success(t("publicPages.draftSaved"));
      closeForm();
      queryClient.invalidateQueries({ queryKey: ["public-page-versions"] });
    } catch (error) {
      const status = (error as { response?: { status?: number } })?.response?.status;
      toast.error(t(status === 409 ? "publicPages.draftConflict" : "publicPages.draftSaveError"));
    } finally {
      setIsSaving(false);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setIsDeleting(true);
    try {
      await apiClient.delete(`/public-pages/${deleteTarget.id}/`);
      toast.success(t("publicPages.deleted"));
      setDeleteTarget(null);
      invalidatePages();
    } catch {
      toast.error(t("publicPages.deleteError"));
    } finally {
      setIsDeleting(false);
    }
  };

  const handleUnarchive = async (page: PublicPageItem) => {
    try {
      await apiClient.post(`/public-pages/${page.id}/unarchive/`);
      toast.success(t("publicPages.unarchived"));
      invalidatePages();
    } catch (error) {
      const status = (error as { response?: { status?: number } })?.response?.status;
      toast.error(t(status === 409 ? "publicPages.unarchiveConflict" : "publicPages.unarchiveError"));
    }
  };

  const handleDuplicate = async (item: PublicPageItem) => {
    try {
      const page = await fetchFullPage(item.id);
      const payload = {
        title: `${page.title} ${t("publicPages.copyLabel")}`,
        slug: `${page.slug}-${t("publicPages.copySlug")}`,
        page_type: page.page_type,
        template: page.template,
        content: page.content,
        is_published: false,
        show_in_nav: false,
        nav_label: null,
        meta_title: page.meta_title,
        meta_description: page.meta_description,
        primary_color: page.primary_color,
        secondary_color: page.secondary_color,
        sort_order: page.sort_order + 1,
      };
      await apiClient.post("/public-pages/", payload);
      toast.success(t("publicPages.duplicated"));
      invalidatePages();
    } catch {
      toast.error(t("publicPages.duplicateError"));
    }
  };

  const handlePreview = (page: PublicPageItem) => {
    // Was `/p/${page.slug}` — that route has never existed anywhere in the
    // router (grep confirms zero matches), so every single "Aperçu" click
    // 404'd. The real public page route is /:tenantSlug/pages/:pageSlug
    // (see PublicPageView.tsx / routes/PublicRoutes.tsx).
    if (!tenant?.slug) return;
    // Page non publiée : aucune adresse publique, aperçu privé (PAGES-PREVIEW-01).
    if (!page.is_published) {
      setPreviewTarget(page);
      return;
    }
    window.open(`/${tenant.slug}/pages/${page.slug}`, "_blank");
  };

  const handleMoveUp = async (page: PublicPageItem) => {
    const sorted = [...pages].sort((a, b) => a.sort_order - b.sort_order);
    const idx = sorted.findIndex((p) => p.id === page.id);
    if (idx <= 0) return;
    const prevPage = sorted[idx - 1];
    try {
      // BUG FIX: the backend's PageReorderRequest schema expects a `pages`
      // key (see PageReorderRequest in app/schemas/public_pages.py) — this
      // sent `items` instead, which Pydantic rejects with a 422 "pages:
      // Field required" on every single call. The ▲▼ buttons have never
      // actually reordered anything; the request silently failed and only
      // a generic toast ever showed. Found while wiring up drag-and-drop
      // (same endpoint, same bug would have hit that too).
      await apiClient.post("/public-pages/reorder/", {
        pages: [
          { page_id: page.id, sort_order: prevPage.sort_order },
          { page_id: prevPage.id, sort_order: page.sort_order },
        ],
      });
      invalidatePages();
    } catch {
      toast.error(t("publicPages.reorderError"));
    }
  };

  const handleMoveDown = async (page: PublicPageItem) => {
    const sorted = [...pages].sort((a, b) => a.sort_order - b.sort_order);
    const idx = sorted.findIndex((p) => p.id === page.id);
    if (idx < 0 || idx >= sorted.length - 1) return;
    const nextPage = sorted[idx + 1];
    try {
      // See handleMoveUp — same `items` → `pages` payload bug fixed here.
      await apiClient.post("/public-pages/reorder/", {
        pages: [
          { page_id: page.id, sort_order: nextPage.sort_order },
          { page_id: nextPage.id, sort_order: page.sort_order },
        ],
      });
      invalidatePages();
    } catch {
      toast.error(t("publicPages.reorderError"));
    }
  };

  const handleDragEnd = async (event: DragEndEvent) => {
    const { active, over } = event;
    if (!over || active.id === over.id) return;

    const sorted = [...pages].sort((a, b) => a.sort_order - b.sort_order);
    const oldIndex = sorted.findIndex((p) => p.id === active.id);
    const newIndex = sorted.findIndex((p) => p.id === over.id);
    if (oldIndex === -1 || newIndex === -1) return;

    const reordered = arrayMove(sorted, oldIndex, newIndex);
    // Re-assign sort_order = position for every page whose position
    // actually changed — a drag can move an item across many rows at
    // once, not just swap two neighbours like the ▲▼ buttons do.
    const items = reordered.map((p, i) => ({ page_id: p.id, sort_order: i }));
    try {
      await apiClient.post("/public-pages/reorder/", { pages: items });
      invalidatePages();
    } catch {
      toast.error(t("publicPages.reorderError"));
    }
  };

  const [togglingPublishId, setTogglingPublishId] = useState<string | null>(null);

  const handleTogglePublish = async (page: PublicPageItem) => {
    setTogglingPublishId(page.id);
    try {
      await apiClient.put(`/public-pages/${page.id}/`, { is_published: !page.is_published });
      invalidatePages();
    } catch (error) {
      toast.error(isRefused(error) ? t("publicPages.directChangeRefused") : "Impossible de modifier le statut de la page");
    } finally {
      setTogglingPublishId(null);
    }
  };

  // Drag-and-drop reordering (in addition to the ▲▼ buttons, which stay as
  // the accessible/keyboard-only fallback — dragging alone would exclude
  // anyone not using a mouse/touch pointer).
  const dndSensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates })
  );

  // ─── Render ────────────────────────────────────────────────────────────

  return (
    <div className="space-y-6">
      {/* ── Header ──────────────────────────────────────────────────────── */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight flex items-center gap-2">
            <Globe className="h-6 w-6 text-primary" />
            {t("publicPages.pageTitle")}
          </h1>
          <p className="text-muted-foreground mt-1">
            {t("publicPages.pageSubtitle")}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <EditorialWorkflowSetting />
          {availableTemplates.length > 0 && (
            <Button variant="outline" onClick={openTemplatePicker} className="gap-2">
              <LayoutTemplate className="h-4 w-4" />
              Créer depuis un modèle
            </Button>
          )}
          <Button onClick={openCreateDialog} className="gap-2">
            <Plus className="h-4 w-4" />
            {t("publicPages.newPage")}
          </Button>
        </div>
      </div>

      {/* ── Stats & Filters ─────────────────────────────────────────────── */}
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        {/* Stats badges */}
        <div className="flex flex-wrap gap-2">
          <Badge variant="outline" className="gap-1.5 px-3 py-1.5 text-sm">
            <FileText className="h-3.5 w-3.5" />
            {t("publicPages.totalPages", { count: stats.total })}
          </Badge>
          <Badge className="gap-1.5 px-3 py-1.5 text-sm bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200 border-green-200 dark:border-green-800">
            <Globe className="h-3.5 w-3.5" />
            {t("publicPages.publishedPages", { count: stats.published })}
          </Badge>
          <Badge variant="secondary" className="gap-1.5 px-3 py-1.5 text-sm">
            <FilePlus className="h-3.5 w-3.5" />
            {t("publicPages.draftPages", { count: stats.draft })}
          </Badge>
        </div>

        {/* Filters */}
        <div className="flex flex-wrap gap-2">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
            <Input
              placeholder={t("publicPages.search")}
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="pl-9 w-[200px]"
            />
          </div>
          <Select value={filterType} onValueChange={setFilterType}>
            <SelectTrigger className="w-[170px]">
              <SelectValue placeholder="Type de page" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{t("publicPages.allTypes")}</SelectItem>
              {Object.entries(PAGE_TYPES).map(([key, label]) => (
                <SelectItem key={key} value={key}>
                  {label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={filterStatus} onValueChange={setFilterStatus}>
            <SelectTrigger className="w-[150px]">
              <SelectValue placeholder="Statut" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{t("publicPages.all")}</SelectItem>
              <SelectItem value="published">{t("publicPages.published")}</SelectItem>
              <SelectItem value="draft">{t("publicPages.drafts")}</SelectItem>
              <SelectItem value="archived">{t("publicPages.archivedPages")}</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </div>

      {/* ── Table ───────────────────────────────────────────────────────── */}
      {isLoading ? (
        <div className="flex items-center justify-center py-16">
          <Loader2 className="h-8 w-8 animate-spin text-primary" />
        </div>
      ) : filteredPages.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-16 text-center">
          <div className="rounded-full bg-muted p-4 mb-4">
            <FileText className="h-8 w-8 text-muted-foreground" />
          </div>
          <h3 className="text-lg font-semibold">{t("publicPages.noPages")}</h3>
          <p className="text-muted-foreground mt-1 max-w-md">
            {searchQuery || filterType !== "all" || filterStatus !== "all"
              ? t("publicPages.noPagesFilter")
              : t("publicPages.noPagesEmpty")}
          </p>
          {!searchQuery && filterType === "all" && filterStatus === "all" && (
            <div className="flex gap-2 mt-4">
              {availableTemplates.length > 0 && (
                <Button variant="outline" onClick={openTemplatePicker} className="gap-2">
                  <LayoutTemplate className="h-4 w-4" />
                  Créer depuis un modèle
                </Button>
              )}
              <Button onClick={openCreateDialog} className="gap-2">
                <Plus className="h-4 w-4" />
                {t("publicPages.createPage")}
              </Button>
            </div>
          )}
        </div>
      ) : (
        <div className="rounded-lg border bg-card">
          <DndContext
            sensors={dndSensors}
            collisionDetection={closestCenter}
            onDragEnd={handleDragEnd}
          >
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-[36px]"></TableHead>
                  <TableHead className="w-[250px]">{t("publicPages.colTitle")}</TableHead>
                  <TableHead className="w-[180px]">Slug</TableHead>
                  <TableHead>{t("publicPages.colType")}</TableHead>
                  <TableHead>Template</TableHead>
                  <TableHead>{t("publicPages.colStatus")}</TableHead>
                  <TableHead className="text-center">{t("publicPages.colOrder")}</TableHead>
                  <TableHead className="text-center">{t("publicPages.colNavigation")}</TableHead>
                  <TableHead className="w-[60px]"></TableHead>
                </TableRow>
              </TableHeader>
              <SortableContext
                items={filteredPages.map((p) => p.id)}
                strategy={verticalListSortingStrategy}
              >
                <TableBody>
                  {filteredPages.map((page, idx) => (
                    <SortablePageRow
                      key={page.id}
                      page={page}
                      idx={idx}
                      isFirst={idx === 0}
                      isLast={idx === filteredPages.length - 1}
                      t={t}
                      PAGE_TYPE_COLORS={PAGE_TYPE_COLORS}
                      PAGE_TYPES={PAGE_TYPES}
                      TEMPLATES={TEMPLATES}
                      togglingPublishId={togglingPublishId}
                      onTogglePublish={handleTogglePublish}
                      onMoveUp={handleMoveUp}
                      onMoveDown={handleMoveDown}
                      onEdit={openEditDialog}
                      onPreview={handlePreview}
                      onHistory={setHistoryTarget}
                      onDuplicate={handleDuplicate}
                      onDelete={setDeleteTarget}
                      onUnarchive={handleUnarchive}
                    />
                  ))}
                </TableBody>
              </SortableContext>
            </Table>
          </DndContext>
        </div>
      )}

      {/* ── Create / Edit Sheet ──────────────────────────────────────────── */}
      <Sheet open={isFormOpen} onOpenChange={(open) => !open && closeForm()}>
        <SheetContent
          side="right"
          className="sm:max-w-2xl w-full overflow-y-auto p-0"
        >
          <SheetHeader className="p-6 pb-0">
            <SheetTitle>
              {editingPage ? t("publicPages.editPage") : t("publicPages.newPage")}
            </SheetTitle>
            <SheetDescription>
              {editingPage
                ? t("publicPages.editPageDesc")
                : t("publicPages.newPageDesc")}
            </SheetDescription>
          </SheetHeader>

          {availableDraft && (
            <div role="status" className="mx-6 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3 text-sm">
              <span>{t("publicPages.draftExists")}</span>
              <Button variant="outline" size="sm" onClick={resumeDraft}>{t("publicPages.resumeDraft")}</Button>
            </div>
          )}
          {resumedDraft && (
            <p role="status" className="mx-6 mt-4 rounded-lg border p-3 text-sm">{t("publicPages.draftResumed")}</p>
          )}

          <Tabs defaultValue="general" className="px-6">
            <TabsList className="w-full grid grid-cols-4 mt-4">
              <TabsTrigger value="general">{t("publicPages.tabGeneral")}</TabsTrigger>
              <TabsTrigger value="content">Contenu</TabsTrigger>
              <TabsTrigger value="design">{t("publicPages.tabDesign")}</TabsTrigger>
              <TabsTrigger value="seo">{t("publicPages.tabSeo")}</TabsTrigger>
            </TabsList>

            {/* ── Tab: General ─────────────────────────────────────────── */}
            <TabsContent value="general" className="space-y-4 mt-4 pb-24">
              <div className="space-y-2">
                <Label htmlFor="page-title">{t("publicPages.fieldTitle")}</Label>
                <Input
                  id="page-title"
                  placeholder={t("publicPages.fieldTitlePlaceholder")}
                  value={form.title}
                  onChange={(e) => updateField("title", e.target.value)}
                />
              </div>

              <div className="space-y-2">
                <Label htmlFor="page-slug">Slug</Label>
                <Input
                  id="page-slug"
                  placeholder="auto-genere-du-titre"
                  value={form.slug}
                  onChange={(e) => updateField("slug", e.target.value)}
                />
                <p className="text-xs text-muted-foreground">
                  {t("publicPages.slugHelp")}
                </p>
              </div>

              <div className="grid grid-cols-2 gap-4">
                <div className="space-y-2">
                  <Label htmlFor="page-type">{t("publicPages.fieldType")}</Label>
                  <Select
                    value={form.page_type}
                    onValueChange={(v) => updateField("page_type", v)}
                  >
                    <SelectTrigger id="page-type">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {Object.entries(PAGE_TYPES).map(([key, label]) => (
                        <SelectItem key={key} value={key}>
                          {label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>

                <div className="space-y-2">
                  <Label htmlFor="page-template">Template</Label>
                  <Select
                    value={form.template}
                    onValueChange={(v) => updateField("template", v)}
                  >
                    <SelectTrigger id="page-template">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {Object.entries(TEMPLATES).map(([key, label]) => (
                        <SelectItem key={key} value={key}>
                          {label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              </div>

              <div className="space-y-2">
                <Label htmlFor="page-sort-order">{t("publicPages.fieldSortOrder")}</Label>
                <Input
                  id="page-sort-order"
                  type="number"
                  min={0}
                  value={form.sort_order}
                  onChange={(e) =>
                    updateField("sort_order", parseInt(e.target.value) || 0)
                  }
                />
                <p className="text-xs text-muted-foreground">
                  {t("publicPages.sortOrderHelp")}
                </p>
              </div>

              {/* Toggles */}
              <div className="space-y-4 pt-2">
                <div className="flex items-center justify-between rounded-lg border p-3">
                  <div className="space-y-0.5">
                    <Label htmlFor="page-published" className="cursor-pointer">
                      {t("publicPages.fieldPublished")}
                    </Label>
                    <p className="text-xs text-muted-foreground">
                      {t("publicPages.fieldPublishedDesc")}
                    </p>
                  </div>
                  <Switch
                    id="page-published"
                    checked={form.is_published}
                    onCheckedChange={(v) => updateField("is_published", v)}
                  />
                </div>

                <div className="flex items-center justify-between rounded-lg border p-3">
                  <div className="space-y-0.5">
                    <Label htmlFor="page-show-nav" className="cursor-pointer">
                      {t("publicPages.fieldShowNav")}
                    </Label>
                    <p className="text-xs text-muted-foreground">
                      {t("publicPages.fieldShowNavDesc")}
                    </p>
                  </div>
                  <Switch
                    id="page-show-nav"
                    checked={form.show_in_nav}
                    onCheckedChange={(v) => updateField("show_in_nav", v)}
                  />
                </div>

                {form.show_in_nav && (
                  <div className="space-y-2">
                    <Label htmlFor="page-nav-label">{t("publicPages.fieldNavLabel")}</Label>
                    <Input
                      id="page-nav-label"
                      placeholder={t("publicPages.fieldNavLabelPlaceholder")}
                      value={form.nav_label}
                      onChange={(e) => updateField("nav_label", e.target.value)}
                    />
                  </div>
                )}
              </div>
            </TabsContent>

            {/* ── Tab: Content (widgets) ───────────────────────────────── */}
            <TabsContent value="content" className="space-y-4 mt-4 pb-24">
              <SectionsBuilder sections={sections} onChange={setSections} />
            </TabsContent>

            {/* ── Tab: Design ──────────────────────────────────────────── */}
            <TabsContent value="design" className="space-y-4 mt-4 pb-24">
              <div className="space-y-2">
                <Label htmlFor="page-primary-color">
                  {t("publicPages.primaryColor")}
                </Label>
                <div className="flex items-center gap-3">
                  <div className="relative">
                    <input
                      type="color"
                      id="page-primary-color-picker"
                      value={form.primary_color}
                      onChange={(e) =>
                        updateField("primary_color", e.target.value)
                      }
                      className="absolute inset-0 opacity-0 cursor-pointer h-10 w-10"
                    />
                    <div
                      className="h-10 w-10 rounded-lg border-2 border-border shadow-sm cursor-pointer"
                      style={{ backgroundColor: form.primary_color }}
                    />
                  </div>
                  <Input
                    id="page-primary-color"
                    placeholder="#3b82f6"
                    value={form.primary_color}
                    onChange={(e) => updateField("primary_color", e.target.value)}
                    className="flex-1 font-mono"
                    maxLength={7}
                  />
                </div>
                <p className="text-xs text-muted-foreground">
                  {t("publicPages.primaryColorHelp")}
                </p>
              </div>

              <div className="space-y-2">
                <Label htmlFor="page-secondary-color">
                  {t("publicPages.secondaryColor")}
                </Label>
                <div className="flex items-center gap-3">
                  <div className="relative">
                    <input
                      type="color"
                      id="page-secondary-color-picker"
                      value={form.secondary_color}
                      onChange={(e) =>
                        updateField("secondary_color", e.target.value)
                      }
                      className="absolute inset-0 opacity-0 cursor-pointer h-10 w-10"
                    />
                    <div
                      className="h-10 w-10 rounded-lg border-2 border-border shadow-sm cursor-pointer"
                      style={{ backgroundColor: form.secondary_color }}
                    />
                  </div>
                  <Input
                    id="page-secondary-color"
                    placeholder="#1e293b"
                    value={form.secondary_color}
                    onChange={(e) =>
                      updateField("secondary_color", e.target.value)
                    }
                    className="flex-1 font-mono"
                    maxLength={7}
                  />
                </div>
                <p className="text-xs text-muted-foreground">
                  {t("publicPages.secondaryColorHelp")}
                </p>
              </div>

              {/* Color preview */}
              <div className="rounded-lg border p-4 space-y-2">
                <Label className="text-sm font-medium">{t("publicPages.colorPreview")}</Label>
                <div className="flex gap-3">
                  <div className="flex-1 space-y-1">
                    <div
                      className="h-16 rounded-lg flex items-center justify-center text-white text-sm font-medium"
                      style={{ backgroundColor: form.primary_color }}
                    >
                      {t("publicPages.primary")}
                    </div>
                    <p className="text-xs text-center text-muted-foreground">
                      {form.primary_color}
                    </p>
                  </div>
                  <div className="flex-1 space-y-1">
                    <div
                      className="h-16 rounded-lg flex items-center justify-center text-white text-sm font-medium"
                      style={{ backgroundColor: form.secondary_color }}
                    >
                      {t("publicPages.secondary")}
                    </div>
                    <p className="text-xs text-center text-muted-foreground">
                      {form.secondary_color}
                    </p>
                  </div>
                </div>
              </div>

              {/* Template preview */}
              <div className="rounded-lg border p-4 space-y-2">
                <Label className="text-sm font-medium">{t("publicPages.selectedTemplate")}</Label>
                <div className="text-center py-6 rounded-lg bg-muted/50 border-2 border-dashed">
                  <Palette className="h-8 w-8 mx-auto text-muted-foreground mb-2" />
                  <p className="text-sm font-medium">
                    {TEMPLATES[form.template] || form.template}
                  </p>
                  <p className="text-xs text-muted-foreground mt-1">
                    {t("publicPages.templateDesc")}
                  </p>
                </div>
              </div>
            </TabsContent>

            {/* ── Tab: SEO & Content ───────────────────────────────────── */}
            <TabsContent value="seo" className="space-y-4 mt-4 pb-24">
              <div className="space-y-2">
                <Label htmlFor="page-meta-title">{t("publicPages.metaTitle")}</Label>
                <Input
                  id="page-meta-title"
                  placeholder={t("publicPages.metaTitlePlaceholder")}
                  value={form.meta_title}
                  onChange={(e) => updateField("meta_title", e.target.value)}
                  maxLength={70}
                />
                <p className="text-xs text-muted-foreground">
                  {t("publicPages.charsRecommended", { count: form.meta_title.length, max: 70 })}
                </p>
              </div>

              <div className="space-y-2">
                <Label htmlFor="page-meta-description">
                  {t("publicPages.metaDescription")}
                </Label>
                <Textarea
                  id="page-meta-description"
                  placeholder={t("publicPages.metaDescriptionPlaceholder")}
                  value={form.meta_description}
                  onChange={(e) =>
                    updateField("meta_description", e.target.value)
                  }
                  rows={3}
                  maxLength={160}
                />
                <p className="text-xs text-muted-foreground">
                  {t("publicPages.charsRecommended", { count: form.meta_description.length, max: 160 })}
                </p>
              </div>

            </TabsContent>
          </Tabs>

          {/* ── Sheet Footer ──────────────────────────────────────────── */}
          <SheetFooter className="absolute bottom-0 left-0 right-0 p-4 bg-background border-t flex gap-2">
            <Button
              variant="outline"
              onClick={closeForm}
              disabled={isSaving}
              className="flex-1"
            >
              {t("publicPages.cancel")}
            </Button>
            {editingPage && (
              <Button variant="secondary" onClick={handleSaveDraft} disabled={isSaving} className="flex-1">
                {t("publicPages.saveDraft")}
              </Button>
            )}
            {/* Un brouillon repris se publie depuis l'historique, jamais par « Enregistrer ». */}
            {!resumedDraft && (
              <Button
                onClick={handleSave}
                disabled={isSaving}
                className="flex-1 gap-2"
              >
                {isSaving && <Loader2 className="h-4 w-4 animate-spin" />}
                {editingPage ? t("publicPages.save") : t("publicPages.createPage")}
              </Button>
            )}
          </SheetFooter>
        </SheetContent>
      </Sheet>

      {/* ── Delete Confirmation Dialog ──────────────────────────────────── */}
      <AlertDialog
        open={!!deleteTarget}
        onOpenChange={(open) => !open && setDeleteTarget(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("publicPages.deleteTitle")}</AlertDialogTitle>
            <AlertDialogDescription>
              {t("publicPages.deleteConfirm", { title: deleteTarget?.title })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={isDeleting}>
              {t("publicPages.cancel")}
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={handleDelete}
              disabled={isDeleting}
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
            >
              {isDeleting ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin mr-2" />
                  {t("publicPages.deleting")}
                </>
              ) : (
                <>
                  <Trash2 className="h-4 w-4 mr-2" />
                  {t("publicPages.delete")}
                </>
              )}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {/* ── Template picker ─────────────────────────────────────────────── */}
      <Dialog open={isTemplatePickerOpen} onOpenChange={setIsTemplatePickerOpen}>
        <DialogContent className="max-w-xl">
          <DialogHeader>
            <DialogTitle>Créer des pages depuis un modèle</DialogTitle>
            <DialogDescription>
              Pages de départ adaptées à votre type d'établissement. Elles sont créées en
              brouillon (non publiées) — modifiez-les avant de les publier.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2 max-h-[50vh] overflow-y-auto">
            {availableTemplates.map((tpl) => (
              <label
                key={tpl.slug}
                className="flex items-start gap-3 p-3 rounded-lg border cursor-pointer hover:bg-muted/50"
              >
                <Checkbox
                  checked={selectedTemplateSlugs.has(tpl.slug)}
                  onCheckedChange={() => toggleTemplateSlug(tpl.slug)}
                  className="mt-0.5"
                />
                <div>
                  <p className="text-sm font-medium">{tpl.title}</p>
                  <p className="text-xs text-muted-foreground mt-0.5">{tpl.description}</p>
                </div>
              </label>
            ))}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setIsTemplatePickerOpen(false)}>
              Annuler
            </Button>
            <Button onClick={handleCreateFromTemplates} disabled={isCreatingFromTemplates}>
              {isCreatingFromTemplates ? (
                <Loader2 className="h-4 w-4 animate-spin mr-2" />
              ) : (
                <Check className="h-4 w-4 mr-2" />
              )}
              Créer {selectedTemplateSlugs.size > 0 ? `(${selectedTemplateSlugs.size})` : ""}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {previewTarget && tenant?.slug && (
        <PublicPagePreview
          title={previewTarget.title}
          queryKey={[previewTarget.id]}
          load={() => fetchFullPage(previewTarget.id)}
          tenantSlug={tenant.slug}
          onClose={() => setPreviewTarget(null)}
        />
      )}
      {historyTarget && tenant?.slug && (
        <PublicPageHistory page={historyTarget} tenantSlug={tenant.slug} onClose={() => setHistoryTarget(null)} />
      )}
    </div>
  );
}

// ─── Sortable table row ────────────────────────────────────────────────────
// Split out from the render body above because useSortable() must run in
// its own component instance per row (one drag transform/listener set per
// draggable), not once for the whole table.

interface SortablePageRowProps {
  page: PublicPageItem;
  idx: number;
  isFirst: boolean;
  isLast: boolean;
  t: (key: string, opts?: Record<string, unknown>) => string;
  PAGE_TYPE_COLORS: Record<string, string>;
  PAGE_TYPES: Record<string, string>;
  TEMPLATES: Record<string, string>;
  togglingPublishId: string | null;
  onTogglePublish: (page: PublicPageItem) => void;
  onMoveUp: (page: PublicPageItem) => void;
  onMoveDown: (page: PublicPageItem) => void;
  onEdit: (page: PublicPageItem) => void;
  onPreview: (page: PublicPageItem) => void;
  onHistory: (page: PublicPageItem) => void;
  onDuplicate: (page: PublicPageItem) => void;
  onDelete: (page: PublicPageItem) => void;
  onUnarchive: (page: PublicPageItem) => void;
}

function SortablePageRow({
  page,
  idx,
  isFirst,
  isLast,
  t,
  PAGE_TYPE_COLORS,
  PAGE_TYPES,
  TEMPLATES,
  togglingPublishId,
  onTogglePublish,
  onMoveUp,
  onMoveDown,
  onEdit,
  onPreview,
  onHistory,
  onDuplicate,
  onDelete,
  onUnarchive,
}: SortablePageRowProps) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: page.id,
  });

  const style = {
    transform: CSS.Transform.toString(transform),
    transition,
    opacity: isDragging ? 0.6 : 1,
  };

  return (
    <TableRow
      ref={setNodeRef}
      style={style}
      className={page.archived_at ? undefined : "cursor-pointer"}
      onClick={() => !page.archived_at && onEdit(page)}
    >
      <TableCell className="w-[36px]">
        <button
          type="button"
          className="flex h-7 w-7 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground cursor-grab active:cursor-grabbing touch-none"
          aria-label={t("publicPages.dragToReorder")}
          onClick={(e) => e.stopPropagation()}
          {...attributes}
          {...listeners}
        >
          <GripVertical className="h-4 w-4" />
        </button>
      </TableCell>
      <TableCell>
        <div className="flex items-center gap-2">
          <div>
            <div className="font-medium">{page.title}</div>
          </div>
        </div>
      </TableCell>
      <TableCell>
        <code className="text-xs bg-muted px-2 py-1 rounded font-mono">{page.slug}</code>
      </TableCell>
      <TableCell>
        <Badge variant="outline" className={PAGE_TYPE_COLORS[page.page_type] || ""}>
          {PAGE_TYPES[page.page_type] || page.page_type}
        </Badge>
      </TableCell>
      <TableCell>
        <div className="flex items-center gap-1.5">
          <LayoutGrid className="h-3.5 w-3.5 text-muted-foreground" />
          <span className="text-sm">{TEMPLATES[page.template] || page.template}</span>
        </div>
      </TableCell>
      <TableCell>
        <div className="flex items-center gap-2" onClick={(e) => e.stopPropagation()}>
          <Switch
            checked={page.is_published}
            disabled={Boolean(page.archived_at) || togglingPublishId === page.id}
            onCheckedChange={() => onTogglePublish(page)}
          />
          {page.is_published ? (
            <Badge className="bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200 border-green-200 dark:border-green-800">
              {t("publicPages.statusPublished")}
            </Badge>
          ) : (
            <Badge variant="secondary">{page.archived_at ? t("publicPages.versionArchived") : t("publicPages.statusDraft")}</Badge>
          )}
        </div>
      </TableCell>
      <TableCell>
        <div className="flex items-center justify-center gap-1">
          <Button aria-label={t("common.moveUp")}
            variant="ghost"
            size="icon"
            className="h-7 w-7"
            disabled={isFirst || Boolean(page.archived_at)}
            onClick={(e) => {
              e.stopPropagation();
              onMoveUp(page);
            }}
          >
            <ChevronUp className="h-4 w-4" />
          </Button>
          <span className="text-sm text-muted-foreground w-6 text-center">{page.sort_order}</span>
          <Button aria-label={t("common.moveDown")}
            variant="ghost"
            size="icon"
            className="h-7 w-7"
            disabled={isLast || Boolean(page.archived_at)}
            onClick={(e) => {
              e.stopPropagation();
              onMoveDown(page);
            }}
          >
            <ChevronDown className="h-4 w-4" />
          </Button>
        </div>
      </TableCell>
      <TableCell className="text-center">
        {page.show_in_nav ? (
          <Badge variant="outline" className="bg-primary/10 text-primary border-primary/20">
            <Globe className="h-3 w-3 mr-1" />
            {t("publicPages.yes")}
          </Badge>
        ) : (
          <span className="text-sm text-muted-foreground">—</span>
        )}
      </TableCell>
      <TableCell>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="icon"
              className="h-8 w-8"
              onClick={(e) => e.stopPropagation()}
            >
              <MoreHorizontal className="h-4 w-4" />
              <span className="sr-only">Actions</span>
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            {!page.archived_at && (
            <DropdownMenuItem
              onClick={(e) => {
                e.stopPropagation();
                onEdit(page);
              }}
            >
              <Pencil className="h-4 w-4 mr-2" />
              {t("publicPages.edit")}
            </DropdownMenuItem>
            )}
            <DropdownMenuItem
              onClick={(e) => {
                e.stopPropagation();
                onPreview(page);
              }}
            >
              <Eye className="h-4 w-4 mr-2" />
              {t("publicPages.preview")}
            </DropdownMenuItem>
            {page.archived_at ? (
              <DropdownMenuItem
                onClick={(e) => {
                  e.stopPropagation();
                  onUnarchive(page);
                }}
              >
                <ArchiveRestore className="h-4 w-4 mr-2" />
                {t("publicPages.unarchive")}
              </DropdownMenuItem>
            ) : (
            <>
            <DropdownMenuItem
              onClick={(e) => {
                e.stopPropagation();
                onHistory(page);
              }}
            >
              <History className="h-4 w-4 mr-2" />
              {t("publicPages.history")}
            </DropdownMenuItem>
            <DropdownMenuItem
              onClick={(e) => {
                e.stopPropagation();
                onDuplicate(page);
              }}
            >
              <Copy className="h-4 w-4 mr-2" />
              {t("publicPages.duplicate")}
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem
              className="text-destructive focus:text-destructive"
              onClick={(e) => {
                e.stopPropagation();
                onDelete(page);
              }}
            >
              <Trash2 className="h-4 w-4 mr-2" />
              {t("publicPages.delete")}
            </DropdownMenuItem>
            </>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </TableCell>
    </TableRow>
  );
}
