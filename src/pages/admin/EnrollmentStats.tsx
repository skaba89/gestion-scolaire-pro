import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/api/client";
import { useTenant } from "@/contexts/TenantContext";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  PieChart,
  Pie,
  Cell,
  Legend,
  LineChart,
  Line,
} from "recharts";
import {
  Users,
  TrendingUp,
  GraduationCap,
  UserCheck,
  UserX,
  Clock,
  Download,
  BarChart3,
  PieChart as PieChartIcon,
} from "lucide-react";
import { format, startOfMonth, endOfMonth, subMonths, eachMonthOfInterval } from "date-fns";
import { fr } from "date-fns/locale";
import { useStudentLabel } from "@/hooks/useStudentLabel";
import { fetchAcademicYears, fetchClassroomsWithRefs, fetchEnrollments } from "@/lib/academic-structure";
import { fetchAllPages } from "@/lib/export-data";
import { CHART_COLORS, CHART_STATUS } from "@/lib/chart-colors";

interface NamedRef {
  id?: string;
  name?: string;
}


interface EnrollmentRow {
  status?: string | null;
  level?: NamedRef | null;
  classroom?: NamedRef | null;
}

interface StudentRow {
  status?: string | null;
  deleted_at?: string | null;
  gender?: string | null;
  created_at?: string | null;
}

const COLORS = CHART_COLORS;

const EnrollmentStats = () => {
  const { t } = useTranslation();
  const { tenant } = useTenant();
  const [selectedYear, setSelectedYear] = useState<string>("all");
  const { studentLabel, StudentLabel, studentsLabel, StudentsLabel } = useStudentLabel();

  // 2026-11-12 (AUD-ROUTES) : /students/academic-years/,
  // /admissions/enrollments/ et /admissions/applications/ n'existent pas
  // (pages vides) ; /students/ n'était lue que sur sa première page (50).
  const { data: academicYears } = useQuery({
    queryKey: ["academic-years-stats", tenant?.id],
    queryFn: fetchAcademicYears,
    enabled: !!tenant?.id,
  });

  const { data: enrollments } = useQuery({
    queryKey: ["enrollments-stats", tenant?.id, selectedYear],
    queryFn: async (): Promise<EnrollmentRow[]> => {
      const [rows, classrooms] = await Promise.all([
        fetchEnrollments(selectedYear !== "all" ? { academicYearId: selectedYear } : {}),
        fetchClassroomsWithRefs(),
      ]);
      const classById = new Map(classrooms.map((c) => [c.id, c]));
      return rows.map((e) => {
        const classroom = classById.get(e.class_id);
        return { status: e.status, classroom: classroom ? { id: classroom.id, name: classroom.name } : null,
                 level: classroom?.level ?? null };
      });
    },
    enabled: !!tenant?.id,
  });

  const { data: students } = useQuery({
    queryKey: ["students-stats", tenant?.id],
    queryFn: () => fetchAllPages<StudentRow>("/students/"),
    enabled: !!tenant?.id,
  });

  // Effectifs de candidatures par statut, calculés par le serveur.
  const { data: applicationCounts } = useQuery({
    queryKey: ["applications-stats", tenant?.id, selectedYear],
    queryFn: async (): Promise<Record<string, number>> => {
      const { data } = await apiClient.get<Record<string, number>>("/admissions/stats/", {
        params: selectedYear !== "all" ? { academic_year_id: selectedYear } : {},
      });
      return data || {};
    },
    enabled: !!tenant?.id,
  });
  const countOf = (...statuses: string[]) =>
    statuses.reduce((sum, st) => sum + (applicationCounts?.[st] ?? 0), 0);

  // Calculate statistics
  const stats = {
    totalStudents: students?.filter(s => s.status === 'ACTIVE' && !s.deleted_at).length || 0,
    archivedStudents: students?.filter(s => s.status === 'ARCHIVED' || s.deleted_at).length || 0,
    totalEnrollments: enrollments?.length || 0,
    activeEnrollments: enrollments?.filter(e => (e.status || "").toUpperCase() === "ACTIVE").length || 0,
    pendingApplications: countOf("SUBMITTED", "UNDER_REVIEW"),
    acceptedApplications: countOf("ACCEPTED", "CONVERTED_TO_STUDENT"),
    rejectedApplications: countOf("REJECTED"),
  };

  // Enrollments by level
  const enrollmentsByLevel = enrollments?.reduce((acc: Record<string, number>, e) => {
    const levelName = e.level?.name || "Non assigné";
    acc[levelName] = (acc[levelName] || 0) + 1;
    return acc;
  }, {}) || {};

  const levelChartData = Object.entries(enrollmentsByLevel).map(([name, count]) => ({
    name,
    value: count,
  }));

  // Enrollments by classroom
  const enrollmentsByClassroom = enrollments?.reduce((acc: Record<string, number>, e) => {
    const classroomName = e.classroom?.name || "Non assigné";
    acc[classroomName] = (acc[classroomName] || 0) + 1;
    return acc;
  }, {}) || {};

  const classroomChartData = Object.entries(enrollmentsByClassroom).map(([name, count]) => ({
    name,
    count,
  })).sort((a, b) => b.count - a.count).slice(0, 10);

  // Gender distribution
  const genderStats = students?.reduce((acc: Record<string, number>, s) => {
    const gender = s.gender || "Non spécifié";
    acc[gender] = (acc[gender] || 0) + 1;
    return acc;
  }, {}) || {};

  const genderChartData = Object.entries(genderStats).map(([name, value]) => ({
    // Genre stocké MALE/FEMALE (le libellé brut s'affichait).
    name: ["M", "MALE"].includes(name) ? t("enrollmentStats.male")
      : ["F", "FEMALE"].includes(name) ? t("enrollmentStats.female") : name,
    value,
  }));

  // Monthly registrations trend (last 12 months)
  const last12Months = eachMonthOfInterval({
    start: subMonths(new Date(), 11),
    end: new Date(),
  });

  const monthlyTrendData = last12Months.map(month => {
    const monthStart = startOfMonth(month);
    const monthEnd = endOfMonth(month);
    const count = students?.filter(s => {
      const createdAt = new Date(s.created_at || "");
      return createdAt >= monthStart && createdAt <= monthEnd;
    }).length || 0;

    return {
      month: format(month, "MMM yy", { locale: fr }),
      inscriptions: count,
    };
  });

  // Application status distribution
  const applicationStatusData = [
    { name: t("enrollmentStats.statusPending"), value: stats.pendingApplications, color: CHART_STATUS.warning },
    { name: t("enrollmentStats.statusAccepted"), value: stats.acceptedApplications, color: CHART_STATUS.good },
    { name: t("enrollmentStats.statusRejected"), value: stats.rejectedApplications, color: CHART_STATUS.bad },
  ].filter(d => d.value > 0);

  const exportStats = () => {
    const data = {
      summary: stats,
      byLevel: enrollmentsByLevel,
      byClassroom: enrollmentsByClassroom,
      byGender: genderStats,
      exportedAt: new Date().toISOString(),
    };

    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `statistiques-inscriptions-${format(new Date(), "yyyy-MM-dd")}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-display font-bold text-foreground">{t("enrollmentStats.pageTitle")}</h1>
          <p className="text-muted-foreground">{t("enrollmentStats.pageSubtitle")}</p>
        </div>
        <div className="flex gap-2">
          <Select value={selectedYear} onValueChange={setSelectedYear}>
            <SelectTrigger className="w-48">
              <SelectValue placeholder="Année académique" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{t("enrollmentStats.allYears")}</SelectItem>
              {academicYears?.map((year) => (
                <SelectItem key={year.id} value={year.id}>
                  {year.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button variant="outline" onClick={exportStats}>
            <Download className="w-4 h-4 mr-2" />
            {t("enrollmentStats.export")}
          </Button>
        </div>
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-3">
              <div className="p-3 rounded-lg bg-primary/10">
                <Users className="w-5 h-5 text-primary" />
              </div>
              <div>
                <p className="text-2xl font-bold">{stats.totalStudents}</p>
                <p className="text-xs text-muted-foreground">{t("enrollmentStats.activeStudents", { label: StudentsLabel })}</p>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-3">
              <div className="p-3 rounded-lg bg-green-500/10">
                <UserCheck className="w-5 h-5 text-green-500" />
              </div>
              <div>
                <p className="text-2xl font-bold">{stats.activeEnrollments}</p>
                <p className="text-xs text-muted-foreground">{t("enrollmentStats.activeEnrollments")}</p>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-3">
              <div className="p-3 rounded-lg bg-yellow-500/10">
                <Clock className="w-5 h-5 text-yellow-500" />
              </div>
              <div>
                <p className="text-2xl font-bold">{stats.pendingApplications}</p>
                <p className="text-xs text-muted-foreground">{t("enrollmentStats.pendingApplications")}</p>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-3">
              <div className="p-3 rounded-lg bg-muted">
                <UserX className="w-5 h-5 text-muted-foreground" />
              </div>
              <div>
                <p className="text-2xl font-bold">{stats.archivedStudents}</p>
                <p className="text-xs text-muted-foreground">{t("enrollmentStats.archivedStudents", { label: StudentsLabel })}</p>
              </div>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Charts Row 1 */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Monthly Trend */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <TrendingUp className="w-5 h-5" />
              {t("enrollmentStats.trendTitle")}
            </CardTitle>
            <CardDescription>{t("enrollmentStats.trendDesc")}</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={monthlyTrendData}>
                  <CartesianGrid strokeDasharray="3 3" className="stroke-muted" />
                  <XAxis dataKey="month" className="text-xs" />
                  <YAxis className="text-xs" />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "hsl(var(--card))",
                      border: "1px solid hsl(var(--border))",
                      borderRadius: "8px",
                    }}
                  />
                  <Line
                    type="monotone"
                    dataKey="inscriptions"
                    stroke="hsl(var(--primary))"
                    strokeWidth={2}
                    dot={{ fill: "hsl(var(--primary))" }}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </CardContent>
        </Card>

        {/* Enrollments by Level */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <PieChartIcon className="w-5 h-5" />
              {t("enrollmentStats.byLevelTitle")}
            </CardTitle>
            <CardDescription>{t("enrollmentStats.byLevelDesc", { label: studentsLabel })}</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={levelChartData}
                    cx="50%"
                    cy="50%"
                    innerRadius={40}
                    outerRadius={80}
                    dataKey="value"
                    label={({ name, percent }) => `${name} (${(percent * 100).toFixed(0)}%)`}
                    labelLine={false}
                  >
                    {levelChartData.map((_, index) => (
                      <Cell key={`cell-${index}`} fill={COLORS[index % COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip />
                </PieChart>
              </ResponsiveContainer>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Charts Row 2 */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Enrollments by Classroom */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <BarChart3 className="w-5 h-5" />
              {t("enrollmentStats.byClassTitle")}
            </CardTitle>
            <CardDescription>{t("enrollmentStats.byClassDesc", { label: studentsLabel })}</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={classroomChartData} layout="vertical">
                  <CartesianGrid strokeDasharray="3 3" className="stroke-muted" />
                  <XAxis type="number" className="text-xs" />
                  <YAxis type="category" dataKey="name" width={100} className="text-xs" />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "hsl(var(--card))",
                      border: "1px solid hsl(var(--border))",
                      borderRadius: "8px",
                    }}
                  />
                  <Bar dataKey="count" fill="hsl(var(--primary))" radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </CardContent>
        </Card>

        {/* Gender Distribution */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Users className="w-5 h-5" />
              {t("enrollmentStats.byGenderTitle")}
            </CardTitle>
            <CardDescription>{t("enrollmentStats.byGenderDesc", { label: studentsLabel })}</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={genderChartData}
                    cx="50%"
                    cy="50%"
                    outerRadius={80}
                    dataKey="value"
                    label={({ name, value }) => `${name}: ${value}`}
                  >
                    {genderChartData.map((_, index) => (
                      <Cell
                        key={`cell-${index}`}
                        fill={index < 2 ? CHART_COLORS[index] : CHART_STATUS.neutral}
                      />
                    ))}
                  </Pie>
                  <Legend />
                  <Tooltip />
                </PieChart>
              </ResponsiveContainer>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Application Status */}
      {applicationStatusData.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <GraduationCap className="w-5 h-5" />
              {t("enrollmentStats.applicationStatusTitle")}
            </CardTitle>
            <CardDescription>{t("enrollmentStats.applicationStatusDesc")}</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-3 gap-4">
              {applicationStatusData.map((item) => (
                <div
                  key={item.name}
                  className="p-4 rounded-lg text-center"
                  style={{ backgroundColor: `${item.color}15` }}
                >
                  <p className="text-3xl font-bold" style={{ color: item.color }}>
                    {item.value}
                  </p>
                  <p className="text-sm text-muted-foreground">{item.name}</p>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
};

export default EnrollmentStats;
