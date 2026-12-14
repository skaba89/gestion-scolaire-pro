import type { ReactElement } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { ArrowLeft } from "lucide-react";
import { useTenant } from "@/contexts/TenantContext";
import { isSettingsSection, type SettingsSectionId } from "@/lib/settings-sections";
import { SettingsHome } from "@/components/settings/SettingsHome";
import { EducationModuleSettings } from "@/components/settings/EducationModuleSettings";
import { EducationCycleSettings } from "@/components/settings/EducationCycleSettings";
import { EducationStaffCycleSettings } from "@/components/settings/EducationStaffCycleSettings";
import EstablishmentSettings from "@/components/settings/EstablishmentSettings";
import NotificationSettings from "@/components/settings/NotificationSettings";
import GradingSettings from "@/components/settings/GradingSettings";
import AttendanceSettings from "@/components/settings/AttendanceSettings";
import FinanceSettings from "@/components/settings/FinanceSettings";
import RoleManagement from "@/components/settings/RoleManagement";
import ScheduleSettings from "@/components/settings/ScheduleSettings";
import MatriculeSettings from "@/components/settings/MatriculeSettings";
import { PushNotificationSettings } from "@/components/settings/PushNotificationSettings";
import SignatureSettings from "@/components/settings/SignatureSettings";
import { AccessibilitySettings } from "@/components/accessibility/AccessibilitySettings";
import SaaSSettings from "@/components/settings/SaaSSettings";
import { BrandingSettings } from "@/components/settings/BrandingSettings";
import { SystemSettings } from "@/components/settings/SystemSettings";
import { LanguageSwitcher } from "@/components/settings/LanguageSwitcher";
import { MenuSettings } from "@/components/settings/MenuSettings";
import { SecuritySettings } from "@/components/settings/SecuritySettings";
import UsersPage from "./Users";
import { PrivacySettings } from "@/components/settings/PrivacySettings";

const SECTIONS: Record<SettingsSectionId, () => ReactElement> = {
  establishment: () => <EstablishmentSettings />,
  branding: () => <BrandingSettings />,
  modules: () => <EducationModuleSettings />,
  cycles: () => (
    <div className="space-y-6">
      <EducationCycleSettings />
      <EducationStaffCycleSettings />
    </div>
  ),
  menu: () => <MenuSettings />,
  system: () => <SystemSettings />,
  signatures: () => <SignatureSettings />,
  matricule: () => <MatriculeSettings />,
  notifications: () => <NotificationSettings />,
  grading: () => <GradingSettings />,
  attendance: () => <AttendanceSettings />,
  schedule: () => <ScheduleSettings />,
  finance: () => <FinanceSettings />,
  push: () => <PushNotificationSettings />,
  accessibility: () => <AccessibilitySettings />,
  roles: () => <RoleManagement />,
  users: () => <UsersPage />,
  security: () => <SecuritySettings />,
  privacy: () => <PrivacySettings />,
  language: () => <LanguageSwitcher />,
  governance: () => <SaaSSettings />,
};

/** `?section=` garde le réglage ouvert au rechargement et rend le bouton « précédent » utile. */
const Settings = () => {
  const { tenant } = useTenant();
  const { t } = useTranslation();
  const [params] = useSearchParams();
  const section = params.get("section");

  if (!isSettingsSection(section)) return <SettingsHome tenantName={tenant?.name} />;

  const label = t(`settingsHub.sections.${section}.label`);
  return (
    <div className="space-y-5">
      <nav aria-label={t("settings.title")} className="flex flex-wrap items-center gap-2 text-sm">
        <Link to={{ search: "" }} className="inline-flex min-h-10 items-center gap-2 font-medium underline-offset-4 hover:underline">
          <ArrowLeft className="h-4 w-4 rtl:rotate-180" aria-hidden="true" />
          {t("settings.title")}
        </Link>
        <span aria-hidden="true" className="text-muted-foreground">/</span>
        <span aria-current="page" className="text-muted-foreground">{label}</span>
      </nav>
      {/* La page Utilisateurs porte déjà son propre titre principal. */}
      {section !== "users" && <h1 className="sr-only">{label}</h1>}
      {SECTIONS[section]()}
    </div>
  );
};

export default Settings;
