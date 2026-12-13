import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/api/client";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Progress } from "@/components/ui/progress";
import {
  User,
  BookOpen,
  CalendarCheck,
  TrendingUp,
  Clock,
  CheckCircle2,
  XCircle,
  AlertCircle
} from "lucide-react";
import { Link } from "react-router-dom";
import { useTenantUrl } from "@/hooks/useTenantUrl";
import { resolveUploadUrl } from "@/utils/url";
import { useTranslation } from "react-i18next";
import { attendanceSummary, averageOn20 } from "@/lib/student-metrics";
import { parentsService } from "@/features/parents/services/parentsService";

interface Student {
  id: string;
  first_name: string;
  last_name: string;
  registration_number: string | null;
  photo_url: string | null;
}

interface ParentChildCardProps {
  student: Student;
  tenantId: string;
}

export const ParentChildCard = ({ student, tenantId }: ParentChildCardProps) => {
  const { t } = useTranslation();
  const { getTenantUrl } = useTenantUrl();

  // Fetch enrollment info
  const { data: enrollment } = useQuery({
    queryKey: ["student-enrollment", tenantId, student.id],
    queryFn: () => parentsService.getStudentEnrollment(student.id),
  });

  // Fetch recent grades
  const { data: gradesStats } = useQuery({
    queryKey: ["student-grades-stats", tenantId, student.id],
    queryFn: async () => {
      const grades = await parentsService.getStudentAllGradesDetailed(student.id);
      return { average: averageOn20(grades), count: grades.filter((g) => g.score !== null).length };
    },
  });

  // Fetch attendance stats
  const { data: attendanceStats } = useQuery({
    queryKey: ["student-attendance-stats", tenantId, student.id],
    queryFn: async () => attendanceSummary(await parentsService.getStudentAllAttendance(student.id)),
  });

  // Fetch pending homework
  const { data: homeworkStats } = useQuery({
    queryKey: ["student-homework-stats", student.id, enrollment?.class_id],
    queryFn: async () => {
      if (!enrollment?.class_id) return { pending: 0, submitted: 0, graded: 0 };

      const today = new Date().toISOString().split("T")[0];

      // Get homework for the classroom
      const { data: homeworkData } = await apiClient.get<any>("/homework/", {
        params: {
          class_id: enrollment.class_id,
          is_published: true,
          due_date_gte: today,
        },
      });

      const homework: { id: string }[] = Array.isArray(homeworkData) ? homeworkData : (homeworkData?.items ?? []);

      const homeworkIds = homework.map(h => h.id);

      if (homeworkIds.length === 0) return { pending: 0, submitted: 0, graded: 0 };

      // Get submissions
      const { data: submissions } = await apiClient.get<any[]>("/homework-submissions/", {
        params: {
          student_id: student.id,
          homework_id__in: homeworkIds.join(","),
        },
      });

      const submittedIds = submissions?.map(s => s.homework_id) || [];
      const gradedCount = submissions?.filter(s => s.grade !== null).length || 0;

      return {
        pending: homeworkIds.filter(id => !submittedIds.includes(id)).length,
        submitted: submittedIds.length,
        graded: gradedCount,
      };
    },
    enabled: !!enrollment?.class_id,
  });

  const getAverageColor = (avg: number) => {
    if (avg >= 14) return "text-success";
    if (avg >= 10) return "text-primary";
    if (avg >= 8) return "text-warning";
    return "text-destructive";
  };

  const getAttendanceColor = (rate: number) => {
    if (rate >= 90) return "text-success";
    if (rate >= 75) return "text-warning";
    return "text-destructive";
  };

  return (
    <Card className="overflow-hidden hover:shadow-lg transition-shadow">
      <CardHeader className="bg-gradient-to-r from-primary/5 to-primary/10 pb-4">
        <div className="flex items-center gap-4">
          <div className="w-16 h-16 rounded-full bg-primary/10 flex items-center justify-center border-2 border-primary/20">
            {student.photo_url ? (
              <img
                src={resolveUploadUrl(student.photo_url)}
                alt={`${student.first_name} ${student.last_name}`}
                className="w-full h-full rounded-full object-cover"
              />
            ) : (
              <span className="text-xl font-bold text-primary">
                {student.first_name[0]}{student.last_name[0]}
              </span>
            )}
          </div>
          <div className="flex-1">
            <CardTitle className="text-lg">
              {student.first_name} {student.last_name}
            </CardTitle>
            <div className="flex items-center gap-2 mt-1">
              {enrollment && (
                <Badge variant="secondary" className="text-xs">
                  {(enrollment.classrooms as any)?.name || (enrollment.levels as any)?.name}
                </Badge>
              )}
              {student.registration_number && (
                <span className="text-xs text-muted-foreground">
                  {student.registration_number}
                </span>
              )}
            </div>
          </div>
          <Link
            to={getTenantUrl(`/parent/children/${student.id}`)}
            className="text-sm text-primary hover:underline"
          >
            {t("parentPortal.childCard.seeDetails")}
          </Link>
        </div>
      </CardHeader>

      <CardContent className="p-4 space-y-4">
        {/* Performance Grid */}
        <div className="grid grid-cols-2 gap-4">
          {/* Average Grade */}
          <div className="bg-muted/50 rounded-lg p-3">
            <div className="flex items-center gap-2 mb-2">
              <TrendingUp className="w-4 h-4 text-muted-foreground" />
              <span className="text-xs text-muted-foreground">{t("parentPortal.childCard.average")}</span>
            </div>
            <div className={`text-2xl font-bold ${gradesStats?.average != null ? getAverageColor(gradesStats.average) : "text-muted-foreground"}`}>
              {gradesStats?.average != null ? `${gradesStats.average.toFixed(1)}/20` : "—"}
            </div>
            <p className="text-xs text-muted-foreground mt-1">
              {t("parentPortal.childCard.assessments", { count: gradesStats?.count || 0 })}
            </p>
          </div>

          {/* Attendance Rate */}
          <div className="bg-muted/50 rounded-lg p-3">
            <div className="flex items-center gap-2 mb-2">
              <CalendarCheck className="w-4 h-4 text-muted-foreground" />
              <span className="text-xs text-muted-foreground">{t("parentPortal.childCard.presence")}</span>
            </div>
            <div className={`text-2xl font-bold ${attendanceStats?.rate != null ? getAttendanceColor(attendanceStats.rate) : "text-muted-foreground"}`}>
              {attendanceStats?.rate != null ? `${attendanceStats.rate.toFixed(0)}%` : "—"}
            </div>
            <Progress
              value={attendanceStats?.rate ?? 0}
              className="h-1.5 mt-2"
            />
          </div>
        </div>

        {/* Attendance Details */}
        {attendanceStats && attendanceStats.total > 0 && (
          <div className="flex items-center gap-3 text-xs">
            <div className="flex items-center gap-1 text-success">
              <CheckCircle2 className="w-3 h-3" />
              {t("parentPortal.childCard.presentCount", { count: attendanceStats.present })}
            </div>
            <div className="flex items-center gap-1 text-destructive">
              <XCircle className="w-3 h-3" />
              {t("parentPortal.childCard.absentCount", { count: attendanceStats.absent })}
            </div>
            <div className="flex items-center gap-1 text-warning">
              <Clock className="w-3 h-3" />
              {t("parentPortal.childCard.lateCount", { count: attendanceStats.late })}
            </div>
          </div>
        )}

        {/* Homework Status */}
        {homeworkStats && (homeworkStats.pending > 0 || homeworkStats.submitted > 0) && (
          <div className="border-t border-border pt-3">
            <div className="flex items-center gap-2 mb-2">
              <BookOpen className="w-4 h-4 text-muted-foreground" />
              <span className="text-sm font-medium">{t("parentPortal.childCard.homework")}</span>
            </div>
            <div className="flex items-center gap-3 text-xs">
              {homeworkStats.pending > 0 && (
                <Badge variant="outline" className="bg-warning/10 text-warning border-warning/20">
                  <AlertCircle className="w-3 h-3 mr-1" />
                  {t("parentPortal.childCard.toSubmit", { count: homeworkStats.pending })}
                </Badge>
              )}
              {homeworkStats.submitted > 0 && (
                <Badge variant="outline" className="bg-success/10 text-success border-success/20">
                  <CheckCircle2 className="w-3 h-3 mr-1" />
                  {t("parentPortal.childCard.submitted", { count: homeworkStats.submitted })}
                </Badge>
              )}
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
};
