import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { HRStats } from "@/components/human-resources/HRStats";
import { EmployeesTab } from "@/components/human-resources/EmployeesTab";
import { ContractsTab } from "@/components/human-resources/ContractsTab";
import { LeavesTab } from "@/components/human-resources/LeavesTab";
import { PayslipsTab } from "@/components/human-resources/PayslipsTab";
import { usePermissions } from "@/hooks/usePermissions";

const HumanResources = () => {
  const { t } = useTranslation();
  const { can } = usePermissions();
  const [activeTab, setActiveTab] = useState("employees");

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold text-foreground">{t("humanResources.pageTitle")}</h1>
        <p className="text-muted-foreground">{t("humanResources.pageSubtitle")}</p>
      </div>

      <HRStats />

      <Tabs value={activeTab} onValueChange={setActiveTab}>
        <TabsList className="flex w-full flex-wrap h-auto">
          {can("hr_directory:read") && <TabsTrigger className="flex-1" value="employees">{t("humanResources.tabEmployees")}</TabsTrigger>}
          {can("hr_contracts:read") && <TabsTrigger className="flex-1" value="contracts">{t("humanResources.tabContracts")}</TabsTrigger>}
          {can("hr_leave:read") && <TabsTrigger className="flex-1" value="leaves">{t("humanResources.tabLeaves")}</TabsTrigger>}
          {can("hr_payroll:read") && <TabsTrigger className="flex-1" value="payslips">{t("humanResources.tabPayslips")}</TabsTrigger>}
        </TabsList>

        {can("hr_directory:read") && <TabsContent value="employees">
          <EmployeesTab />
        </TabsContent>}

        {can("hr_contracts:read") && <TabsContent value="contracts">
          <ContractsTab />
        </TabsContent>}

        {can("hr_leave:read") && <TabsContent value="leaves">
          <LeavesTab />
        </TabsContent>}

        {can("hr_payroll:read") && <TabsContent value="payslips">
          <PayslipsTab />
        </TabsContent>}
      </Tabs>
    </div>
  );
};

export default HumanResources;
