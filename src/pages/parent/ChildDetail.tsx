import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useParams, Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/api/client";
import { useAuth } from "@/contexts/AuthContext";
import { useTenant } from "@/contexts/TenantContext";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Progress } from "@/components/ui/progress";
import { toast } from "sonner";
import {
  ArrowLeft,
  Calendar,
  Phone,
  MapPin,
  Mail,
  BookOpen,
  ClipboardCheck,
  FileText,
  TrendingUp,
  CheckCircle2,
  XCircle,
  Clock,
  AlertCircle,
  Download
} from "lucide-react";
import { format } from "date-fns";
import {
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  AreaChart,
  Area
} from 'recharts';

import { useTenantUrl } from "@/hooks/useTenantUrl";
import { StudentDigitalBadge } from "@/components/student/StudentDigitalBadge";
import { CheckInHistoryList } from "@/components/attendance/CheckInHistoryList";
import { parentsService } from "@/features/parents/services/parentsService";
import { attendanceSummary, averageOn20 } from "@/lib/student-metrics";
import { dateFnsLocale } from "@/lib/locale";

const ChildDetail = () => {
  const { t } = useTranslation();
  const { studentId } = useParams<{ studentId: string }>();
  const { user } = useAuth();
  const { tenant } = useTenant();
  const { getTenantUrl } = useTenantUrl();

  // Verify parent has access to this student
  const { data: relation, isLoading: isLoadingRelation } = useQuery({
    queryKey: ["parent-student-relation", tenant?.id, user?.id, studentId],
    queryFn: async () => {
      if (!user?.id || !studentId) return null;
      const { data } = await apiClient.get('/parents/children/', {
        params: { parent_id: user.id, student_id: studentId },
      });
      // L'API renvoie tous les enfants du parent : ne garder que celui de l'adresse.
      return (Array.isArray(data) ? data : []).find((link) => String(link.student_id) === studentId) ?? null;
    },
    enabled: !!user?.id && !!studentId,
  });

  // Fetch student details via parentsService
  const { data: student, isLoading: isLoadingStudent } = useQuery({
    queryKey: ["student-details", tenant?.id, studentId],
    queryFn: () => parentsService.getStudentDetails(studentId || ""),
    enabled: !!studentId && !!relation,
  });

  // Fetch enrollment via parentsService
  const { data: enrollment, isError: isEnrollmentError } = useQuery({
    queryKey: ["student-enrollment-detail", tenant?.id, studentId],
    queryFn: () => parentsService.getStudentEnrollment(studentId || ""),
    enabled: !!studentId && !!relation,
  });

  const [isGeneratingTranscript, setIsGeneratingTranscript] = useState(false);

  // Fetch all grades via parentsService
  const { data: grades } = useQuery({
    queryKey: ["student-all-grades-detailed", tenant?.id, studentId],
    queryFn: () => parentsService.getStudentAllGradesDetailed(studentId || ""),
    enabled: !!studentId && !!relation,
  });

  const handleDownloadTranscript = async () => {
    try {
      setIsGeneratingTranscript(true);

      if (!studentId) {
        toast.error(t("childDetail.incompleteData"));
        return;
      }

      const pdf = await parentsService.generateTranscript(studentId);
      const url = URL.createObjectURL(pdf);
      const link = document.createElement("a");
      link.href = url;
      const safeName = `${student?.last_name || "eleve"}-${student?.first_name || ""}`
        .replace(/[^a-zA-Z0-9_-]+/g, "-");
      link.download = `releve-notes-${safeName}.pdf`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
      toast.success(t("childDetail.downloadRecord"));

    } catch (error: any) {
      toast.error(t("childDetail.recordError"), {
        description: error?.response?.data?.detail || error.message || t("childDetail.retry")
      });
    } finally {
      setIsGeneratingTranscript(false);
    }
  };

  // Fetch attendance history via parentsService
  const { data: attendance } = useQuery({
    queryKey: ["student-all-attendance", tenant?.id, studentId],
    queryFn: () => parentsService.getStudentAllAttendance(studentId || ""),
    enabled: !!studentId && !!relation,
  });

  // Fetch detailed check-in history (scans) via parentsService
  const { data: checkInHistory, isLoading: isLoadingCheckIns } = useQuery({
    queryKey: ["child-check-ins", tenant?.id, studentId],
    queryFn: () => parentsService.getChildCheckInHistory([studentId || ""]),
    enabled: !!studentId && !!relation,
  });

  // Calculate grades by subject
  const gradesBySubject = grades?.reduce((acc: any, grade: any) => {
    const subjectName = grade.assessments?.subjects?.name || t("childDetail.otherSubject");
    if (!acc[subjectName]) {
      acc[subjectName] = { grades: [], total: 0, count: 0 };
    }
    const normalized = (grade.score / (grade.assessments?.max_score || 20)) * 20;
    acc[subjectName].grades.push({ ...grade, normalized });
    acc[subjectName].total += normalized;
    acc[subjectName].count++;
    return acc;
  }, {});

  const subjectAverages = Object.entries(gradesBySubject || {}).map(([subject, data]: any) => ({
    subject,
    average: data.total / data.count,
    grades: data.grades,
  })).sort((a: any, b: any) => b.average - a.average);

  const overallAverage = averageOn20(grades ?? []);

  const attendanceStats = attendanceSummary(attendance ?? []);

  const getAverageColor = (avg: number) => {
    if (avg >= 14) return "text-success";
    if (avg >= 10) return "text-primary";
    if (avg >= 8) return "text-warning";
    return "text-destructive";
  };

  if (isLoadingRelation) {
    return (
      <div className="flex items-center justify-center py-12">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"></div>
      </div>
    );
  }

  if (!relation) {
    return (
      <div className="space-y-6">
        <Link to={getTenantUrl("/parent/children")}>
          <Button variant="ghost" size="sm">
            <ArrowLeft className="w-4 h-4 mr-2" />
            {t("childDetail.back")}
          </Button>
        </Link>
        <Card>
          <CardContent className="py-12 text-center">
            <AlertCircle className="w-12 h-12 text-destructive/50 mx-auto mb-4" />
            <p className="text-muted-foreground">{t("childDetail.noAccess")}</p>
          </CardContent>
        </Card>
      </div>
    );
  }

  if (isLoadingStudent) {
    return (
      <div className="flex items-center justify-center py-12">
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary"></div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <Link to={getTenantUrl("/parent/children")}>
        <Button variant="ghost" size="sm">
          <ArrowLeft className="w-4 h-4 mr-2" />
          {t("childDetail.backToList")}
        </Button>
      </Link>

      <Card>
        <CardContent className="p-6">
          <div className="flex flex-col md:flex-row md:items-center gap-6">
            <div className="w-20 h-20 rounded-full bg-primary/10 flex items-center justify-center border-2 border-primary/20">
              {student?.photo_url ? (
                <img src={student.photo_url} alt={`${student.first_name} ${student.last_name}`} className="w-full h-full rounded-full object-cover" />
              ) : (
                <span className="text-2xl font-bold text-primary">{student?.first_name?.[0]}{student?.last_name?.[0]}</span>
              )}
            </div>
            <div className="flex-1">
              <h1 className="text-2xl font-display font-bold">{student?.first_name} {student?.last_name}</h1>
              <div className="flex flex-wrap items-center gap-2 mt-2">
                {student?.registration_number && <Badge variant="outline">{student.registration_number}</Badge>}
                {enrollment && <Badge variant="secondary">{(enrollment.classrooms as any)?.name || (enrollment.levels as any)?.name}</Badge>}
                {enrollment && <Badge variant="outline" className="bg-muted">{(enrollment.academic_years as any)?.name}</Badge>}
                {isEnrollmentError && (
                  <Badge variant="destructive" role="alert">{t("common.error")}</Badge>
                )}
              </div>
            </div>
            <div className="flex flex-wrap gap-4">
              <div className="text-center">
                <div className={`text-2xl font-bold ${overallAverage !== null ? getAverageColor(overallAverage) : "text-muted-foreground"}`}>{overallAverage !== null ? overallAverage.toFixed(1) : "—"}</div>
                <p className="text-xs text-muted-foreground">{t("childDetail.average")}</p>
              </div>
              <div className="text-center">
                <div className={`text-2xl font-bold ${attendanceStats.rate === null ? 'text-muted-foreground' : attendanceStats.rate >= 90 ? 'text-success' : attendanceStats.rate >= 75 ? 'text-warning' : 'text-destructive'}`}>{attendanceStats.rate !== null ? `${attendanceStats.rate.toFixed(0)}%` : "—"}</div>
                <p className="text-xs text-muted-foreground">{t("childDetail.attendance")}</p>
              </div>
              <div className="flex flex-col justify-center">
                <StudentDigitalBadge student={student as any} className="py-2 px-4" />
              </div>
            </div>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mt-6 pt-6 border-t">
            {student?.date_of_birth && <div className="flex items-center gap-2 text-sm"><Calendar className="w-4 h-4 text-muted-foreground" /><span>{format(new Date(student.date_of_birth), "dd MMM yyyy", { locale: dateFnsLocale() })}</span></div>}
            {student?.email && <div className="flex items-center gap-2 text-sm"><Mail className="w-4 h-4 text-muted-foreground" /><span className="truncate">{student.email}</span></div>}
            {student?.phone && <div className="flex items-center gap-2 text-sm"><Phone className="w-4 h-4 text-muted-foreground" /><span>{student.phone}</span></div>}
            {student?.address && <div className="flex items-center gap-2 text-sm"><MapPin className="w-4 h-4 text-muted-foreground" /><span className="truncate">{student.address}</span></div>}
          </div>
        </CardContent>
      </Card>

      <Tabs defaultValue="grades" className="space-y-4">
        <TabsList className="grid w-full grid-cols-3">
          <TabsTrigger value="grades" className="flex items-center gap-2"><BookOpen className="w-4 h-4" /><span className="hidden sm:inline">{t("childDetail.tabGrades")}</span></TabsTrigger>
          <TabsTrigger value="attendance" className="flex items-center gap-2"><ClipboardCheck className="w-4 h-4" /><span className="hidden sm:inline">{t("childDetail.tabAttendance")}</span></TabsTrigger>
          <TabsTrigger value="reports" className="flex items-center gap-2"><FileText className="w-4 h-4" /><span className="hidden sm:inline">{t("childDetail.tabReportCards")}</span></TabsTrigger>
        </TabsList>

        <TabsContent value="grades" className="space-y-4">
          <Card>
            <CardHeader className="pb-2"><CardTitle className="text-lg flex items-center gap-2"><TrendingUp className="w-5 h-5 text-primary" />{t("childDetail.gradeEvolution")}</CardTitle></CardHeader>
            <CardContent className="h-[250px] pt-4">
              {grades && grades.length > 0 ? (
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={grades.slice(0, 15).reverse().map((g: any) => ({ date: format(new Date(g.created_at), "dd/MM"), score: (g.score / (g.assessments?.max_score || 20)) * 20, subject: g.assessments?.subjects?.name }))}>
                    <defs><linearGradient id="colorScore" x1="0" y1="0" x2="0" y2="1"><stop offset="5%" stopColor="hsl(var(--primary))" stopOpacity={0.3} /><stop offset="95%" stopColor="hsl(var(--primary))" stopOpacity={0} /></linearGradient></defs>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="hsl(var(--muted-foreground))" opacity={0.1} />
                    <XAxis dataKey="date" fontSize={10} tickLine={false} axisLine={false} tick={{ fill: 'hsl(var(--muted-foreground))' }} />
                    <YAxis domain={[0, 20]} fontSize={10} tickLine={false} axisLine={false} tick={{ fill: 'hsl(var(--muted-foreground))' }} ticks={[0, 5, 10, 15, 20]} />
                    <Tooltip contentStyle={{ backgroundColor: 'hsl(var(--background))', borderColor: 'hsl(var(--border))', borderRadius: '12px', fontSize: '12px', boxShadow: '0 4px 12px rgba(0,0,0,0.1)' }} formatter={(value: number) => [value.toFixed(1) + "/20", t("childDetail.average")]} />
                    <Area type="monotone" dataKey="score" stroke="hsl(var(--primary))" strokeWidth={3} fillOpacity={1} fill="url(#colorScore)" />
                  </AreaChart>
                </ResponsiveContainer>
              ) : (
                <div className="h-full flex flex-col items-center justify-center text-muted-foreground"><TrendingUp className="w-12 h-12 mb-2 opacity-10" /><p>{t("childDetail.notEnoughData")}</p></div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle className="text-lg">{t("childDetail.averageBySubject")}</CardTitle></CardHeader>
            <CardContent>
              {subjectAverages.length === 0 ? (
                <div className="text-center py-8 text-muted-foreground">{t("childDetail.noGrades")}</div>
              ) : (
                <div className="space-y-4">
                  {subjectAverages.map((subject: any) => (
                    <div key={subject.subject} className="space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="font-medium">{subject.subject}</span>
                        <div className="flex items-center gap-2">
                          <span className={`font-bold ${getAverageColor(subject.average)}`}>{subject.average.toFixed(1)}/20</span>
                          <Badge variant="outline" className="text-xs">{subject.grades.length} {t("childDetail.gradeCount")}</Badge>
                        </div>
                      </div>
                      <Progress value={(subject.average / 20) * 100} className="h-2" />
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle className="text-lg">{t("childDetail.gradesHistory")}</CardTitle></CardHeader>
            <CardContent>
              {grades?.length === 0 ? (
                <div className="text-center py-8 text-muted-foreground">{t("childDetail.noGrades")}</div>
              ) : (
                <div className="space-y-3">
                  {grades?.slice(0, 20).map((grade: any) => (
                    <div key={grade.id} className="flex items-center justify-between p-3 rounded-lg bg-muted/50">
                      <div className="flex-1">
                        <p className="font-medium">{grade.assessments?.name}</p>
                        <p className="text-sm text-muted-foreground">{[grade.assessments?.subjects?.name, grade.assessments?.type].filter(Boolean).join(" • ")}</p>
                        {grade.assessments?.date && <p className="text-xs text-muted-foreground">{format(new Date(grade.assessments.date), "dd MMM yyyy", { locale: dateFnsLocale() })}</p>}
                      </div>
                      <div className="text-right"><span className={`text-lg font-bold ${getAverageColor((grade.score / (grade.assessments?.max_score || 20)) * 20)}`}>{grade.score}/{grade.assessments?.max_score || 20}</span></div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="attendance" className="space-y-4">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <Card><CardContent className="p-4 text-center"><CheckCircle2 className="w-8 h-8 text-success mx-auto mb-2" /><p className="text-2xl font-bold">{attendanceStats.present}</p><p className="text-sm text-muted-foreground">{t("childDetail.statusPresent")}</p></CardContent></Card>
            <Card><CardContent className="p-4 text-center"><XCircle className="w-8 h-8 text-destructive mx-auto mb-2" /><p className="text-2xl font-bold">{attendanceStats.absent}</p><p className="text-sm text-muted-foreground">{t("childDetail.statusAbsent")}</p></CardContent></Card>
            <Card><CardContent className="p-4 text-center"><Clock className="w-8 h-8 text-warning mx-auto mb-2" /><p className="text-2xl font-bold">{attendanceStats.late}</p><p className="text-sm text-muted-foreground">{t("childDetail.statusLate")}</p></CardContent></Card>
            <Card><CardContent className="p-4 text-center"><AlertCircle className="w-8 h-8 text-info mx-auto mb-2" /><p className="text-2xl font-bold">{attendanceStats.excused}</p><p className="text-sm text-muted-foreground">{t("childDetail.statusExcused")}</p></CardContent></Card>
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <CheckInHistoryList checkIns={checkInHistory || []} isLoading={isLoadingCheckIns} />
            <Card>
              <CardHeader><CardTitle className="text-lg">{t("childDetail.attendanceHistory")}</CardTitle></CardHeader>
              <CardContent>
                {attendance?.length === 0 ? (
                  <div className="text-center py-8 text-muted-foreground">{t("childDetail.noAttendance")}</div>
                ) : (
                  <div className="space-y-2">
                    {attendance?.slice(0, 30).map((record: any) => (
                      <div key={record.id} className="flex items-center justify-between p-3 rounded-lg bg-muted/50">
                        <div className="flex items-center gap-3">
                          <div className={`w-3 h-3 rounded-full ${record.status === "PRESENT" ? "bg-success" : record.status === "ABSENT" ? "bg-destructive" : record.status === "LATE" ? "bg-warning" : "bg-info"}`} />
                          <span className="font-medium">{format(new Date(record.date), "EEEE dd MMMM yyyy", { locale: dateFnsLocale() })}</span>
                        </div>
                        <Badge variant={record.status === "PRESENT" ? "default" : record.status === "ABSENT" ? "destructive" : record.status === "LATE" ? "secondary" : "outline"}>
                          {record.status === "PRESENT" ? t("childDetail.statusPresent") : record.status === "ABSENT" ? t("childDetail.statusAbsent") : record.status === "LATE" ? t("childDetail.statusLate") : t("childDetail.statusExcused")}
                        </Badge>
                      </div>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          </div>
        </TabsContent>

        <TabsContent value="reports">
          <div className="grid gap-4 md:grid-cols-2">
            <Card className="flex flex-col"><CardHeader><CardTitle className="text-lg">{t("childDetail.reportCardsTitle")}</CardTitle></CardHeader><CardContent className="flex-1 flex flex-col items-center justify-center py-8"><FileText className="w-12 h-12 text-muted-foreground/50 mb-4" /><p className="text-muted-foreground text-center mb-6">{t("childDetail.reportCardsDesc")}</p><Link to={getTenantUrl(`/parent/report-cards?student=${studentId}`)}><Button><FileText className="w-4 h-4 mr-2" />{t("childDetail.viewReportCards")}</Button></Link></CardContent></Card>
            <Card className="flex flex-col"><CardHeader><CardTitle className="text-lg">{t("childDetail.academicRecord")}</CardTitle></CardHeader><CardContent className="flex-1 flex flex-col items-center justify-center py-8"><BookOpen className="w-12 h-12 text-primary/50 mb-4" /><p className="text-muted-foreground text-center mb-6">{t("childDetail.academicRecordDesc")}</p><Button onClick={handleDownloadTranscript} disabled={isGeneratingTranscript} variant="outline" className="border-primary text-primary hover:bg-primary/5">{isGeneratingTranscript ? (<><div className="animate-spin rounded-full h-4 w-4 border-b-2 border-primary mr-2"></div>{t("childDetail.generating")}</>) : (<><Download className="w-4 h-4 mr-2" />{t("childDetail.downloadRecord")}</>)}</Button></CardContent></Card>
          </div>
        </TabsContent>
      </Tabs>
    </div>
  );
};

export default ChildDetail;
