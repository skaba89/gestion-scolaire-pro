import { useState, useEffect, useMemo } from "react";
import { useTranslation } from "react-i18next";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  Globe,
  Eye,
  Save,
  Image,
  Palette,
  Megaphone,
  Camera,
  Share2,
  Settings,
  Plus,
  Trash2,
  Pin,
  Edit3,
  ChevronDown,
  ChevronUp,
  X,
  Loader2,
  School,
  ExternalLink,
  LayoutTemplate,
  Check,
} from "lucide-react";
import { apiClient } from "@/api/client";
import { useAuth } from "@/contexts/AuthContext";
import { resolveUploadUrl } from "@/utils/url";
import { getTenantTemplateGroup } from "@/lib/tenantTemplateGroup";
import { getSiteTemplatesFor } from "@/public-site/registry/siteTemplateRegistry";
import { MultiImageUpload } from "@/components/common/MultiImageUpload";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

interface Announcement {
  id: string;
  title: string;
  content: string;
  date: string;
  pinned: boolean;
  category: string;
}

interface LandingSettings {
  // Général
  name?: string;
  tagline?: string;
  description?: string;
  motto?: string;
  opening_hours?: string;
  // Coordonnées publiées (2026-11-25) : l'e-mail de contact sert aussi d'adresse de réponse aux
  // réponses envoyées depuis « Messages reçus ».
  contact_email?: string;
  contact_phone?: string;
  founded_year?: number | string;
  accreditation?: string;
  // Médias
  logo_url?: string;
  banner_url?: string;
  // Couleurs
  primary_color?: string;
  secondary_color?: string;
  // Annonces
  announcements?: Announcement[];
  // Galerie
  gallery?: string[];
  // Réseaux
  facebook?: string;
  instagram?: string;
  twitter?: string;
  youtube?: string;
  // Options
  show_stats?: boolean;
  show_programs?: boolean;
  show_gallery?: boolean;
  show_campuses?: boolean;
  // Website Builder premium
  site_template_id?: string;
}

type TabKey = "general" | "media" | "colors" | "announcements" | "gallery" | "social" | "options" | "template";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function generateId() {
  return Math.random().toString(36).slice(2, 11);
}

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

function TabButton({
  active,
  onClick,
  icon: Icon,
  label,
}: {
  active: boolean;
  onClick: () => void;
  icon: React.FC<{ className?: string }>;
  label: string;
}) {
  return (
    <button
      onClick={onClick}
      className={`flex items-center gap-2 px-4 py-2.5 text-sm font-medium rounded-lg whitespace-nowrap transition-all ${
        active
          ? "bg-[#1e3a5f] text-white shadow-sm"
          : "text-gray-600 hover:text-[#1e3a5f] hover:bg-blue-50"
      }`}
    >
      <Icon className="w-4 h-4" />
      {label}
    </button>
  );
}

function FormField({
  label,
  help,
  children,
}: {
  label: string;
  help?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <label className="text-sm font-semibold text-gray-700">{label}</label>
      {children}
      {help && <p className="text-xs text-gray-400">{help}</p>}
    </div>
  );
}

function TextInput({
  value,
  onChange,
  placeholder,
  type = "text",
  disabled,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  type?: string;
  disabled?: boolean;
}) {
  return (
    <input
      type={type}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      placeholder={placeholder}
      disabled={disabled}
      className="w-full px-3 py-2.5 bg-white border border-gray-200 rounded-lg text-sm text-gray-800 placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-all disabled:bg-gray-50 disabled:text-gray-400"
    />
  );
}

function TextareaInput({
  value,
  onChange,
  placeholder,
  rows = 4,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  rows?: number;
}) {
  return (
    <textarea
      value={value}
      onChange={(e) => onChange(e.target.value)}
      placeholder={placeholder}
      rows={rows}
      className="w-full px-3 py-2.5 bg-white border border-gray-200 rounded-lg text-sm text-gray-800 placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-all resize-y"
    />
  );
}

function Toggle({
  checked,
  onChange,
  label,
  description,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  description?: string;
}) {
  return (
    <div className="flex items-center justify-between p-4 bg-gray-50 rounded-xl border border-gray-100">
      <div>
        <p className="text-sm font-semibold text-gray-800">{label}</p>
        {description && <p className="text-xs text-gray-400 mt-0.5">{description}</p>}
      </div>
      <button
        onClick={() => onChange(!checked)}
        className={`relative w-11 h-6 rounded-full transition-all duration-200 flex-shrink-0 ${
          checked ? "bg-blue-600" : "bg-gray-300"
        }`}
        role="switch"
        aria-checked={checked}
      >
        <span
          className={`absolute top-0.5 left-0.5 w-5 h-5 bg-white rounded-full shadow-sm transition-transform duration-200 ${
            checked ? "translate-x-5" : "translate-x-0"
          }`}
        />
      </button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Tab: General
// ---------------------------------------------------------------------------

function TabGeneral({
  data,
  onChange,
}: {
  data: LandingSettings;
  onChange: (patch: Partial<LandingSettings>) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="grid sm:grid-cols-2 gap-5">
      <FormField label={t("landingPageEditor.fieldName")} help={t("landingPageEditor.fieldNameHelp")}>
        <TextInput
          value={data.name ?? ""}
          onChange={(v) => onChange({ name: v })}
          placeholder={t("landingPageEditor.fieldNamePlaceholder")}
        />
      </FormField>

      <FormField label={t("landingPageEditor.fieldTagline")} help={t("landingPageEditor.fieldTaglineHelp")}>
        <TextInput
          value={data.tagline ?? ""}
          onChange={(v) => onChange({ tagline: v })}
          placeholder={t("landingPageEditor.fieldTaglinePlaceholder")}
        />
      </FormField>

      <div className="sm:col-span-2">
        <FormField label={t("landingPageEditor.fieldDescription")} help={t("landingPageEditor.fieldDescriptionHelp")}>
          <TextareaInput
            value={data.description ?? ""}
            onChange={(v) => onChange({ description: v })}
            placeholder={t("landingPageEditor.fieldDescriptionPlaceholder")}
            rows={5}
          />
        </FormField>
      </div>

      <FormField label={t("landingPageEditor.fieldMotto")}>
        <TextInput
          value={data.motto ?? ""}
          onChange={(v) => onChange({ motto: v })}
          placeholder={t("landingPageEditor.fieldMottoPlaceholder")}
        />
      </FormField>

      <FormField label={t("landingPageEditor.fieldOpeningHours")}>
        <TextInput
          value={data.opening_hours ?? ""}
          onChange={(v) => onChange({ opening_hours: v })}
          placeholder={t("landingPageEditor.fieldOpeningHoursPlaceholder")}
        />
      </FormField>

      <FormField label={t("landingPageEditor.fieldContactEmail")} help={t("landingPageEditor.fieldContactEmailHelp")}>
        <TextInput
          value={data.contact_email ?? ""}
          onChange={(v) => onChange({ contact_email: v })}
          placeholder="contact@etablissement.gn"
          type="email"
        />
      </FormField>

      <FormField label={t("landingPageEditor.fieldContactPhone")}>
        <TextInput
          value={data.contact_phone ?? ""}
          onChange={(v) => onChange({ contact_phone: v })}
          placeholder="+224 6XX XX XX XX"
        />
      </FormField>

      <FormField label={t("landingPageEditor.fieldFoundedYear")}>
        <TextInput
          value={String(data.founded_year ?? "")}
          onChange={(v) => onChange({ founded_year: v })}
          placeholder={t("landingPageEditor.fieldFoundedYearPlaceholder")}
          type="number"
        />
      </FormField>

      <FormField label={t("landingPageEditor.fieldAccreditation")}>
        <TextInput
          value={data.accreditation ?? ""}
          onChange={(v) => onChange({ accreditation: v })}
          placeholder={t("landingPageEditor.fieldAccreditationPlaceholder")}
        />
      </FormField>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Tab: Media
// ---------------------------------------------------------------------------

function TabMedia({
  data,
  onChange,
}: {
  data: LandingSettings;
  onChange: (patch: Partial<LandingSettings>) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="flex flex-col gap-8">
      {/* Logo */}
      <div className="p-6 bg-gray-50 rounded-2xl border border-gray-100">
        <h3 className="font-semibold text-gray-800 mb-4 flex items-center gap-2">
          <School className="w-4 h-4 text-blue-600" />
          {t("landingPageEditor.logoSection")}
        </h3>
        <FormField
          label={t("landingPageEditor.logoUrlLabel")}
          help={t("landingPageEditor.logoUrlHelp")}
        >
          <TextInput
            value={data.logo_url ?? ""}
            onChange={(v) => onChange({ logo_url: v })}
            placeholder={t("landingPageEditor.logoUrlPlaceholder")}
          />
        </FormField>
        {data.logo_url && (
          <div className="mt-4 flex items-center gap-4">
            <img
              src={resolveUploadUrl(data.logo_url)}
              alt="Logo preview"
              className="w-24 h-24 rounded-xl object-cover border border-gray-200 bg-white"
              onError={(e) => {
                (e.target as HTMLImageElement).style.display = "none";
              }}
            />
            <p className="text-xs text-gray-400">{t("landingPageEditor.logoPreview")}</p>
          </div>
        )}
      </div>

      {/* Banner */}
      <div className="p-6 bg-gray-50 rounded-2xl border border-gray-100">
        <h3 className="font-semibold text-gray-800 mb-4 flex items-center gap-2">
          <Image className="w-4 h-4 text-blue-600" />
          {t("landingPageEditor.bannerSection")}
        </h3>
        <FormField
          label={t("landingPageEditor.bannerUrlLabel")}
          help={t("landingPageEditor.bannerUrlHelp")}
        >
          <TextInput
            value={data.banner_url ?? ""}
            onChange={(v) => onChange({ banner_url: v })}
            placeholder={t("landingPageEditor.bannerUrlPlaceholder")}
          />
        </FormField>
        {data.banner_url && (
          <div className="mt-4">
            <img
              src={data.banner_url}
              alt="Banner preview"
              className="w-full h-32 object-cover rounded-xl border border-gray-200"
              onError={(e) => {
                (e.target as HTMLImageElement).style.display = "none";
              }}
            />
            <p className="text-xs text-gray-400 mt-2">{t("landingPageEditor.bannerPreview")}</p>
          </div>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Tab: Colors
// ---------------------------------------------------------------------------

function TabColors({
  data,
  onChange,
}: {
  data: LandingSettings;
  onChange: (patch: Partial<LandingSettings>) => void;
}) {
  const { t } = useTranslation();
  const primaryColor = data.primary_color ?? "#1e3a5f";
  const secondaryColor = data.secondary_color ?? "#3b82f6";

  return (
    <div className="flex flex-col gap-6">
      <div className="p-6 bg-gray-50 rounded-2xl border border-gray-100">
        <h3 className="font-semibold text-gray-800 mb-4 flex items-center gap-2">
          <Palette className="w-4 h-4 text-blue-600" />
          {t("landingPageEditor.colorsSection")}
        </h3>
        <div className="grid sm:grid-cols-2 gap-6">
          {/* Primary */}
          <FormField label={t("landingPageEditor.primaryColor")} help={t("landingPageEditor.primaryColorHelp")}>
            <div className="flex items-center gap-3">
              <input
                type="color"
                value={primaryColor}
                onChange={(e) => onChange({ primary_color: e.target.value })}
                className="w-12 h-10 rounded-lg border border-gray-200 cursor-pointer p-0.5 bg-white"
              />
              <TextInput
                value={primaryColor}
                onChange={(v) => onChange({ primary_color: v })}
                placeholder="#1e3a5f"
              />
            </div>
          </FormField>

          {/* Secondary */}
          <FormField label={t("landingPageEditor.secondaryColor")} help={t("landingPageEditor.secondaryColorHelp")}>
            <div className="flex items-center gap-3">
              <input
                type="color"
                value={secondaryColor}
                onChange={(e) => onChange({ secondary_color: e.target.value })}
                className="w-12 h-10 rounded-lg border border-gray-200 cursor-pointer p-0.5 bg-white"
              />
              <TextInput
                value={secondaryColor}
                onChange={(v) => onChange({ secondary_color: v })}
                placeholder="#3b82f6"
              />
            </div>
          </FormField>
        </div>
      </div>

      {/* Preview */}
      <div className="p-6 rounded-2xl border-2 border-dashed border-gray-200">
        <p className="text-xs text-gray-400 uppercase tracking-widest mb-4 font-semibold">{t("landingPageEditor.preview")}</p>
        <div
          className="rounded-xl p-6 text-white text-center"
          style={{ backgroundColor: primaryColor }}
        >
          <h3 className="text-xl font-bold mb-2">{t("landingPageEditor.previewTitle")}</h3>
          <p className="text-sm opacity-80 mb-4">{t("landingPageEditor.previewSubtitle")}</p>
          <button
            className="px-5 py-2 rounded-lg text-sm font-semibold transition-opacity"
            style={{ backgroundColor: secondaryColor, color: "#fff" }}
          >
            {t("landingPageEditor.previewButton")}
          </button>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Tab: Announcements
// ---------------------------------------------------------------------------

const BLANK_ANNOUNCEMENT: Omit<Announcement, "id"> = {
  title: "",
  content: "",
  date: new Date().toISOString().split("T")[0],
  pinned: false,
  category: "general",
};

function TabAnnouncements({
  data,
  onChange,
}: {
  data: LandingSettings;
  onChange: (patch: Partial<LandingSettings>) => void;
}) {
  const { t } = useTranslation();
  const announcements = data.announcements ?? [];
  const [form, setForm] = useState<Omit<Announcement, "id">>(BLANK_ANNOUNCEMENT);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [formOpen, setFormOpen] = useState(false);

  const setAnnouncements = (list: Announcement[]) => onChange({ announcements: list });

  const handleSave = () => {
    if (!form.title.trim()) {
      toast.error(t("landingPageEditor.announcementTitleRequired"));
      return;
    }
    if (editingId) {
      setAnnouncements(announcements.map((a) => (a.id === editingId ? { ...form, id: editingId } : a)));
      setEditingId(null);
    } else {
      setAnnouncements([{ ...form, id: generateId() }, ...announcements]);
    }
    setForm(BLANK_ANNOUNCEMENT);
    setFormOpen(false);
  };

  const handleEdit = (a: Announcement) => {
    setForm({ title: a.title, content: a.content, date: a.date, pinned: a.pinned, category: a.category });
    setEditingId(a.id);
    setFormOpen(true);
  };

  const handleDelete = (id: string) => {
    setAnnouncements(announcements.filter((a) => a.id !== id));
  };

  const handlePin = (id: string) => {
    setAnnouncements(announcements.map((a) => (a.id === id ? { ...a, pinned: !a.pinned } : a)));
  };

  const handleCancel = () => {
    setForm(BLANK_ANNOUNCEMENT);
    setEditingId(null);
    setFormOpen(false);
  };

  return (
    <div className="flex flex-col gap-6">
      {/* Add button */}
      {!formOpen && (
        <button
          onClick={() => setFormOpen(true)}
          className="flex items-center gap-2 px-4 py-2.5 bg-[#1e3a5f] text-white text-sm font-semibold rounded-xl hover:bg-[#162d4a] transition-all w-fit shadow-sm"
        >
          <Plus className="w-4 h-4" />
          {t("landingPageEditor.newAnnouncement")}
        </button>
      )}

      {/* Form */}
      {formOpen && (
        <div className="p-6 bg-blue-50 rounded-2xl border border-blue-100 flex flex-col gap-4">
          <h3 className="font-semibold text-[#1e3a5f] flex items-center gap-2">
            <Megaphone className="w-4 h-4" />
            {editingId ? t("landingPageEditor.editAnnouncement") : t("landingPageEditor.newAnnouncement")}
          </h3>
          <div className="grid sm:grid-cols-2 gap-4">
            <FormField label={t("landingPageEditor.announcementTitle")}>
              <TextInput
                value={form.title}
                onChange={(v) => setForm({ ...form, title: v })}
                placeholder={t("landingPageEditor.announcementTitlePlaceholder")}
              />
            </FormField>
            <FormField label={t("landingPageEditor.announcementDate")}>
              <TextInput
                value={form.date}
                onChange={(v) => setForm({ ...form, date: v })}
                type="date"
              />
            </FormField>
            <div className="sm:col-span-2">
              <FormField label={t("landingPageEditor.announcementContent")}>
                <TextareaInput
                  value={form.content}
                  onChange={(v) => setForm({ ...form, content: v })}
                  placeholder={t("landingPageEditor.announcementContentPlaceholder")}
                  rows={3}
                />
              </FormField>
            </div>
            <FormField label={t("landingPageEditor.announcementCategory")}>
              <select
                value={form.category}
                onChange={(e) => setForm({ ...form, category: e.target.value })}
                className="w-full px-3 py-2.5 bg-white border border-gray-200 rounded-lg text-sm text-gray-800 focus:outline-none focus:ring-2 focus:ring-blue-500"
              >
                <option value="general">{t("landingPageEditor.categoryGeneral")}</option>
                <option value="academic">{t("landingPageEditor.categoryAcademic")}</option>
                <option value="event">{t("landingPageEditor.categoryEvent")}</option>
                <option value="urgent">{t("landingPageEditor.categoryUrgent")}</option>
                <option value="administrative">{t("landingPageEditor.categoryAdministrative")}</option>
              </select>
            </FormField>
            <div className="flex items-center gap-3 mt-1">
              <input
                type="checkbox"
                id="pinned"
                checked={form.pinned}
                onChange={(e) => setForm({ ...form, pinned: e.target.checked })}
                className="w-4 h-4 rounded border-gray-300 text-blue-600 focus:ring-blue-500"
              />
              <label htmlFor="pinned" className="text-sm text-gray-700 font-medium cursor-pointer">
                {t("landingPageEditor.pinAnnouncement")}
              </label>
            </div>
          </div>
          <div className="flex gap-3 pt-2">
            <button
              onClick={handleSave}
              className="px-5 py-2 bg-[#1e3a5f] text-white text-sm font-semibold rounded-lg hover:bg-[#162d4a] transition-all"
            >
              {editingId ? t("landingPageEditor.save") : t("landingPageEditor.add")}
            </button>
            <button
              onClick={handleCancel}
              className="px-5 py-2 bg-white text-gray-600 text-sm font-medium rounded-lg border border-gray-200 hover:bg-gray-50 transition-all"
            >
              {t("landingPageEditor.cancel")}
            </button>
          </div>
        </div>
      )}

      {/* List */}
      {announcements.length === 0 ? (
        <div className="text-center py-12 text-gray-400">
          <Megaphone className="w-10 h-10 mx-auto mb-3 opacity-30" />
          <p className="text-sm">{t("landingPageEditor.noAnnouncements")}</p>
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          {[...announcements]
            .sort((a, b) => (b.pinned ? 1 : 0) - (a.pinned ? 1 : 0))
            .map((ann) => (
              <div
                key={ann.id}
                className={`p-4 bg-white rounded-xl border flex items-start gap-4 ${
                  ann.pinned ? "border-blue-200 bg-blue-50/30" : "border-gray-100"
                }`}
              >
                {ann.pinned && <Pin className="w-4 h-4 text-blue-500 flex-shrink-0 mt-0.5" />}
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap mb-1">
                    <p className="font-semibold text-gray-900 text-sm">{ann.title}</p>
                    <span className="text-xs px-2 py-0.5 bg-gray-100 text-gray-600 rounded-full">
                      {ann.category}
                    </span>
                  </div>
                  {ann.content && (
                    <p className="text-gray-500 text-xs line-clamp-2 mb-1">{ann.content}</p>
                  )}
                  <p className="text-gray-400 text-xs">{ann.date}</p>
                </div>
                <div className="flex items-center gap-1 flex-shrink-0">
                  <button
                    onClick={() => handlePin(ann.id)}
                    className={`p-1.5 rounded-lg transition-colors ${
                      ann.pinned ? "text-blue-600 bg-blue-100" : "text-gray-400 hover:text-gray-700 hover:bg-gray-100"
                    }`}
                    title="Épingler"
                  >
                    <Pin className="w-3.5 h-3.5" />
                  </button>
                  <button
                    onClick={() => handleEdit(ann)}
                    className="p-1.5 rounded-lg text-gray-400 hover:text-gray-700 hover:bg-gray-100 transition-colors"
                    title="Modifier"
                  >
                    <Edit3 className="w-3.5 h-3.5" />
                  </button>
                  <button
                    onClick={() => handleDelete(ann.id)}
                    className="p-1.5 rounded-lg text-gray-400 hover:text-red-600 hover:bg-red-50 transition-colors"
                    title="Supprimer"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            ))}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Tab: Gallery
// ---------------------------------------------------------------------------

function TabGallery({
  data,
  onChange,
}: {
  data: LandingSettings;
  onChange: (patch: Partial<LandingSettings>) => void;
}) {
  const { t } = useTranslation();
  const gallery = data.gallery ?? [];
  const [newUrl, setNewUrl] = useState("");

  const addPhotoByUrl = () => {
    const url = newUrl.trim();
    if (!url) return;
    if (gallery.includes(url)) {
      toast.error(t("landingPageEditor.galleryDuplicateUrl"));
      return;
    }
    onChange({ gallery: [...gallery, url] });
    setNewUrl("");
  };

  return (
    <div className="flex flex-col gap-6">
      {/* Ces mêmes photos alimentent aussi le carrousel de la bannière
          d'accueil (templates premium) — pas seulement la section
          galerie. */}
      <MultiImageUpload
        images={gallery}
        onChange={(next) => onChange({ gallery: next })}
        emptyLabel={t("landingPageEditor.noPhotos")}
        helpText={t("landingPageEditor.noPhotosHelp")}
      />

      {/* Repli : coller une URL externe (image déjà hébergée ailleurs) */}
      <div className="flex gap-3 pt-2 border-t border-gray-100">
        <input
          type="url"
          value={newUrl}
          onChange={(e) => setNewUrl(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && addPhotoByUrl()}
          placeholder="https://exemple.com/photo.jpg"
          className="flex-1 px-3 py-2.5 bg-white border border-gray-200 rounded-xl text-sm text-gray-800 placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition-all"
        />
        <button
          onClick={addPhotoByUrl}
          disabled={!newUrl.trim()}
          className="px-4 py-2.5 bg-[#1e3a5f] text-white text-sm font-semibold rounded-xl hover:bg-[#162d4a] disabled:opacity-40 disabled:cursor-not-allowed transition-all flex items-center gap-2"
        >
          <Plus className="w-4 h-4" />
          {t("landingPageEditor.addPhoto")}
        </button>
      </div>

      <p className="text-xs text-gray-400">
        {t("landingPageEditor.photoCount", { count: gallery.length })}
      </p>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Tab: Social
// ---------------------------------------------------------------------------

function TabSocial({
  data,
  onChange,
}: {
  data: LandingSettings;
  onChange: (patch: Partial<LandingSettings>) => void;
}) {
  const { t } = useTranslation();
  const socials = [
    { key: "facebook" as const, label: "Facebook", placeholder: "https://facebook.com/votrepagé" },
    { key: "instagram" as const, label: "Instagram", placeholder: "https://instagram.com/votre_compte" },
    { key: "twitter" as const, label: "Twitter / X", placeholder: "https://twitter.com/votre_compte" },
    { key: "youtube" as const, label: "YouTube", placeholder: "https://youtube.com/@votrechaine" },
  ];

  return (
    <div className="flex flex-col gap-5">
      <p className="text-sm text-gray-500">
        {t("landingPageEditor.socialDescription")}
      </p>
      {socials.map(({ key, label, placeholder }) => (
        <FormField key={key} label={label}>
          <TextInput
            value={(data[key] as string) ?? ""}
            onChange={(v) => onChange({ [key]: v })}
            placeholder={placeholder}
            type="url"
          />
        </FormField>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Tab: Options
// ---------------------------------------------------------------------------

function TabOptions({
  data,
  onChange,
}: {
  data: LandingSettings;
  onChange: (patch: Partial<LandingSettings>) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-gray-500 mb-2">
        {t("landingPageEditor.optionsDescription")}
      </p>
      <Toggle
        checked={data.show_stats ?? true}
        onChange={(v) => onChange({ show_stats: v })}
        label={t("landingPageEditor.showStats")}
        description={t("landingPageEditor.showStatsDesc")}
      />
      <Toggle
        checked={data.show_programs ?? true}
        onChange={(v) => onChange({ show_programs: v })}
        label={t("landingPageEditor.showPrograms")}
        description={t("landingPageEditor.showProgramsDesc")}
      />
      <Toggle
        checked={data.show_gallery ?? true}
        onChange={(v) => onChange({ show_gallery: v })}
        label={t("landingPageEditor.showGallery")}
        description={t("landingPageEditor.showGalleryDesc")}
      />
      <Toggle
        checked={data.show_campuses ?? false}
        onChange={(v) => onChange({ show_campuses: v })}
        label={t("landingPageEditor.showCampuses")}
        description={t("landingPageEditor.showCampusesDesc")}
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Tab: Site Template (Website Builder premium)
// ---------------------------------------------------------------------------

function TabTemplate({
  data,
  onChange,
  tenantType,
}: {
  data: LandingSettings;
  onChange: (patch: Partial<LandingSettings>) => void;
  tenantType?: string;
}) {
  const { t } = useTranslation();
  const group = getTenantTemplateGroup(tenantType);
  const available = getSiteTemplatesFor(group);

  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-gray-500 mb-2">{t("landingPageEditor.templatePickerDescription")}</p>

      {available.length === 0 ? (
        <p className="text-sm text-gray-400 italic">{t("landingPageEditor.templatePickerNoneAvailable")}</p>
      ) : (
        <div className="grid sm:grid-cols-2 gap-4">
          <button
            type="button"
            onClick={() => onChange({ site_template_id: undefined })}
            className={`text-left p-4 rounded-xl border-2 transition-all ${
              !data.site_template_id ? "border-[#1e3a5f] bg-blue-50" : "border-gray-200 hover:border-gray-300"
            }`}
          >
            <div className="flex items-center justify-between mb-1">
              <p className="font-semibold text-gray-800">{t("landingPageEditor.templatePickerDefault")}</p>
              {!data.site_template_id && <Check className="w-4 h-4 text-[#1e3a5f]" />}
            </div>
            <p className="text-xs text-gray-400">{t("landingPageEditor.templatePickerDefaultDesc")}</p>
          </button>

          {available.map((tpl) => {
            const selected = data.site_template_id === tpl.id;
            return (
              <button
                key={tpl.id}
                type="button"
                onClick={() => onChange({ site_template_id: tpl.id })}
                className={`text-left p-4 rounded-xl border-2 transition-all ${
                  selected ? "border-[#1e3a5f] bg-blue-50" : "border-gray-200 hover:border-gray-300"
                }`}
              >
                <div className="flex items-center justify-between mb-1">
                  <p className="font-semibold text-gray-800">{tpl.name}</p>
                  {selected && <Check className="w-4 h-4 text-[#1e3a5f]" />}
                </div>
                <p className="text-xs text-gray-400">{tpl.description}</p>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export default function LandingPageEditor() {
  const { t } = useTranslation();
  const { tenant } = useAuth();
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<TabKey>("general");
  const [localData, setLocalData] = useState<LandingSettings>({});
  const [isDirty, setIsDirty] = useState(false);

  const tabs = useMemo<{ key: TabKey; label: string; icon: React.FC<{ className?: string }> }[]>(() => [
    { key: "general", label: t("landingPageEditor.tabGeneral"), icon: School },
    { key: "template", label: t("landingPageEditor.tabTemplate"), icon: LayoutTemplate },
    { key: "media", label: t("landingPageEditor.tabMedia"), icon: Image },
    { key: "colors", label: t("landingPageEditor.tabColors"), icon: Palette },
    { key: "announcements", label: t("landingPageEditor.tabAnnouncements"), icon: Megaphone },
    { key: "gallery", label: t("landingPageEditor.tabGallery"), icon: Camera },
    { key: "social", label: t("landingPageEditor.tabSocial"), icon: Share2 },
    { key: "options", label: t("landingPageEditor.tabOptions"), icon: Settings },
  ], [t]);

  // Fetch current tenant settings
  const { data: tenantData, isLoading } = useQuery({
    queryKey: ["tenant-settings-landing"],
    queryFn: async () => {
      const response = await apiClient.get("/tenants/settings/");
      return response.data;
    },
    enabled: !!tenant,
  });

  // Sync server data to local state
  useEffect(() => {
    if (tenantData) {
      setLocalData({
        name: tenantData.name ?? "",
        tagline: tenantData.landing?.tagline ?? "",
        description: tenantData.description ?? tenantData.landing?.description ?? "",
        motto: tenantData.landing?.motto ?? "",
        opening_hours: tenantData.landing?.opening_hours ?? "",
        contact_email: tenantData.landing?.contact_email ?? "",
        contact_phone: tenantData.landing?.contact_phone ?? "",
        founded_year: tenantData.landing?.founded_year ?? "",
        accreditation: tenantData.landing?.accreditation ?? "",
        logo_url: tenantData.logo_url ?? tenantData.landing?.logo_url ?? "",
        banner_url: tenantData.landing?.banner_url ?? "",
        primary_color: tenantData.landing?.primary_color ?? "#1e3a5f",
        secondary_color: tenantData.landing?.secondary_color ?? "#3b82f6",
        announcements: tenantData.landing?.announcements ?? [],
        gallery: tenantData.landing?.gallery ?? [],
        facebook: tenantData.landing?.facebook ?? "",
        instagram: tenantData.landing?.instagram ?? "",
        twitter: tenantData.landing?.twitter ?? "",
        youtube: tenantData.landing?.youtube ?? "",
        show_stats: tenantData.landing?.show_stats ?? true,
        show_programs: tenantData.landing?.show_programs ?? true,
        show_gallery: tenantData.landing?.show_gallery ?? true,
        show_campuses: tenantData.landing?.show_campuses ?? false,
        site_template_id: tenantData.landing?.site_template_id ?? undefined,
      });
    }
  }, [tenantData]);

  // Mutation: PATCH /tenants/settings
  const saveMutation = useMutation({
    mutationFn: async (payload: { landing: LandingSettings }) => {
      const response = await apiClient.patch("/tenants/settings/", payload);
      return response.data;
    },
    onSuccess: () => {
      toast.success(t("landingPageEditor.savedSuccess"));
      setIsDirty(false);
      queryClient.invalidateQueries({ queryKey: ["tenant-settings-landing"] });
    },
    onError: (error: any) => {
      const msg =
        error?.response?.data?.detail ??
        error?.message ??
        t("landingPageEditor.saveError");
      toast.error(msg);
    },
  });

  const handleChange = (patch: Partial<LandingSettings>) => {
    setLocalData((prev) => ({ ...prev, ...patch }));
    setIsDirty(true);
  };

  const handleSave = () => {
    const { name, description, logo_url, ...rest } = localData;
    saveMutation.mutate({
      landing: {
        ...rest,
        // Also include top-level fields that might be sent alongside landing
        name,
        description,
        logo_url,
      },
    });
  };

  const tenantSlug = tenantData?.slug ?? "";

  if (isLoading) {
    return (
      <div className="flex items-center justify-center min-h-96">
        <Loader2 className="w-8 h-8 animate-spin text-blue-600" />
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-gray-50">
      {/* ================================================================ */}
      {/* HEADER                                                           */}
      {/* ================================================================ */}
      <div className="bg-white border-b border-gray-100 px-4 sm:px-6 lg:px-8 py-5">
        <div className="max-w-6xl mx-auto flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold text-[#1e3a5f] flex items-center gap-2">
              <Globe className="w-6 h-6 text-blue-600" />
              {t("landingPageEditor.pageTitle")}
            </h1>
            <p className="text-gray-500 text-sm mt-1">
              {t("landingPageEditor.pageSubtitle")}
            </p>
          </div>
          <div className="flex items-center gap-3">
            {tenantSlug && (
              <a
                href={`/ecole/${tenantSlug}`}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center gap-2 px-4 py-2 text-sm font-medium text-gray-600 bg-gray-100 rounded-xl hover:bg-gray-200 transition-all"
              >
                <Eye className="w-4 h-4" />
                {t("landingPageEditor.previewPage")}
                <ExternalLink className="w-3.5 h-3.5" />
              </a>
            )}
            <button
              onClick={handleSave}
              disabled={saveMutation.isPending || !isDirty}
              className="flex items-center gap-2 px-5 py-2 bg-[#1e3a5f] text-white text-sm font-semibold rounded-xl hover:bg-[#162d4a] disabled:opacity-50 disabled:cursor-not-allowed transition-all shadow-sm"
            >
              {saveMutation.isPending ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <Save className="w-4 h-4" />
              )}
              {saveMutation.isPending ? t("landingPageEditor.saving") : isDirty ? t("landingPageEditor.saveUnsaved") : t("landingPageEditor.saved")}
            </button>
          </div>
        </div>
      </div>

      {/* ================================================================ */}
      {/* CONTENT                                                          */}
      {/* ================================================================ */}
      <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        <div className="flex flex-col lg:flex-row gap-8">
          {/* Sidebar tabs (desktop) */}
          <aside className="hidden lg:flex flex-col gap-1 w-48 flex-shrink-0">
            {tabs.map((tab) => (
              <TabButton
                key={tab.key}
                active={activeTab === tab.key}
                onClick={() => setActiveTab(tab.key)}
                icon={tab.icon}
                label={tab.label}
              />
            ))}
          </aside>

          {/* Mobile tab scroll */}
          <div className="lg:hidden flex gap-2 overflow-x-auto pb-2 scrollbar-hide -mx-4 px-4">
            {tabs.map((tab) => (
              <TabButton
                key={tab.key}
                active={activeTab === tab.key}
                onClick={() => setActiveTab(tab.key)}
                icon={tab.icon}
                label={tab.label}
              />
            ))}
          </div>

          {/* Main content */}
          <main className="flex-1 min-w-0">
            <div className="bg-white rounded-2xl border border-gray-100 shadow-sm p-6 lg:p-8">
              {/* Tab heading */}
              <div className="mb-6 pb-5 border-b border-gray-100">
                {(() => {
                  const tab = tabs.find((t) => t.key === activeTab);
                  const Icon = tab?.icon ?? Settings;
                  return (
                    <h2 className="text-lg font-bold text-[#1e3a5f] flex items-center gap-2">
                      <Icon className="w-5 h-5 text-blue-600" />
                      {tab?.label}
                    </h2>
                  );
                })()}
              </div>

              {/* Tab content */}
              {activeTab === "general" && (
                <TabGeneral data={localData} onChange={handleChange} />
              )}
              {activeTab === "template" && (
                <TabTemplate data={localData} onChange={handleChange} tenantType={tenantData?.type} />
              )}
              {activeTab === "media" && (
                <TabMedia data={localData} onChange={handleChange} />
              )}
              {activeTab === "colors" && (
                <TabColors data={localData} onChange={handleChange} />
              )}
              {activeTab === "announcements" && (
                <TabAnnouncements data={localData} onChange={handleChange} />
              )}
              {activeTab === "gallery" && (
                <TabGallery data={localData} onChange={handleChange} />
              )}
              {activeTab === "social" && (
                <TabSocial data={localData} onChange={handleChange} />
              )}
              {activeTab === "options" && (
                <TabOptions data={localData} onChange={handleChange} />
              )}
            </div>

            {/* Unsaved changes banner */}
            {isDirty && (
              <div className="mt-4 p-4 bg-amber-50 border border-amber-200 rounded-xl flex items-center justify-between gap-4">
                <p className="text-sm text-amber-700 font-medium">
                  {t("landingPageEditor.unsavedChanges")}
                </p>
                <button
                  onClick={handleSave}
                  disabled={saveMutation.isPending}
                  className="flex items-center gap-2 px-4 py-2 bg-warning text-warning-foreground text-sm font-semibold rounded-lg hover:bg-warning/90 transition-all"
                >
                  {saveMutation.isPending ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Save className="w-4 h-4" />
                  )}
                  {t("landingPageEditor.saveNow")}
                </button>
              </div>
            )}
          </main>
        </div>
      </div>
    </div>
  );
}
