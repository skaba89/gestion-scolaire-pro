import { CalendarDays, CheckCircle2 } from "lucide-react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useAuth } from "@/contexts/AuthContext";
import { AnalyticsUnavailable } from "@/components/analytics/AnalyticsUnavailable";
import { RecentAnnouncements } from "@/components/announcements/RecentAnnouncements";
import { HomeEmpty, HomeHeader, HomeSection, HomeTable } from "@/components/dashboard/home/HomeBlocks";
import { Button } from "@/components/ui/button";
import { TableSkeleton } from "@/components/ui/TableSkeleton";
import { useTeacherData, type TeacherLesson } from "@/features/staff/hooks/useStaff";
import { useStudentLabel } from "@/hooks/useStudentLabel";
import { useTenantUrl } from "@/hooks/useTenantUrl";
import { intlLocale } from "@/lib/locale";
import { cn } from "@/lib/utils";

const TeacherDashboard = () => {
  const { t } = useTranslation();
  const { profile } = useAuth();
  const { getTenantUrl } = useTenantUrl();
  const { StudentLabel, StudentsLabel } = useStudentLabel();
  const { lessonsToday, assessmentsToGrade, studentsToFollow, isLoading, isError, refetch } = useTeacherData();

  if (isLoading) return <TableSkeleton columns={3} rows={8} />;

  const today = new Intl.DateTimeFormat(intlLocale(), { weekday: "long", day: "numeric", month: "long", year: "numeric" }).format(new Date());
  const decimal = (value: number | null) =>
    value == null ? "—" : new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 1 }).format(value);

  const lessonAction = (lesson: TeacherLesson) => {
    if (lesson.roll_call === "upcoming") {
      return <span className="text-sm text-muted-foreground">{t("home.teacher.upcoming")}</span>;
    }
    if (lesson.roll_call === "done") {
      return (
        <span className="inline-flex items-center gap-2 text-sm font-medium text-success">
          <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
          {t("home.teacher.rollCallDone")}
        </span>
      );
    }
    return (
      <Button asChild>
        <Link to={getTenantUrl(`/teacher/attendance?class=${lesson.class_id}`)}>{t("home.teacher.takeRollCall")}</Link>
      </Button>
    );
  };

  return (
    <div className="space-y-8">
      <HomeHeader
        title={t("home.hello", { name: profile?.first_name || t("teacherPortal.header.teacher") })}
        subtitle={isError ? today : t("home.teacher.dateAndLessons", { date: today, count: lessonsToday.length })}
      >
        <Button asChild variant="outline">
          <Link to={getTenantUrl("/teacher/grades")}>{t("home.teacher.enterGrades")}</Link>
        </Button>
      </HomeHeader>

      {isError ? (
        <AnalyticsUnavailable onRetry={() => refetch()} />
      ) : (
        <>
          <HomeSection title={t("home.teacher.lessons")}>
            {lessonsToday.length === 0 ? (
              <HomeEmpty icon={CalendarDays}>{t("teacherPortal.today.none")}</HomeEmpty>
            ) : (
              <ul className="space-y-2.5">
                {lessonsToday.map((lesson) => (
                  <li
                    key={lesson.id}
                    className={cn(
                      "flex flex-wrap items-center gap-x-6 gap-y-3 rounded-xl p-5",
                      lesson.roll_call === "to_call" ? "bg-accent/10" : "bg-muted",
                    )}
                  >
                    <p className="w-16 shrink-0 tabular-nums">
                      <span className="block font-display text-xl font-bold">{lesson.start_time}</span>
                      <span className="text-sm text-muted-foreground">{lesson.end_time}</span>
                    </p>
                    <div className="min-w-0 flex-1 basis-40">
                      <p className="font-semibold">{lesson.subject || t("teacherPortal.today.untitled")}</p>
                      <p className="text-sm text-muted-foreground">
                        {lesson.room ? t("home.teacher.classAndRoom", { name: lesson.class_name, room: lesson.room }) : lesson.class_name}
                      </p>
                    </div>
                    {lessonAction(lesson)}
                  </li>
                ))}
              </ul>
            )}
          </HomeSection>

          <div className="grid gap-10 lg:grid-cols-2">
            <HomeSection title={t("home.teacher.toGrade")} link={{ href: getTenantUrl("/teacher/grades"), label: t("teacherDashboard.grades") }}>
              {assessmentsToGrade.length === 0 ? (
                <HomeEmpty icon={CheckCircle2}>{t("home.teacher.nothingToGrade")}</HomeEmpty>
              ) : (
                <HomeTable
                  label={t("home.teacher.toGrade")}
                  rows={assessmentsToGrade}
                  columns={[
                    { header: t("home.teacher.assessment"), cell: (row) => row.name },
                    { header: t("home.class"), cell: (row) => row.class_name },
                    { header: t("home.teacher.graded"), cell: (row) => `${row.graded} / ${row.expected}` },
                  ]}
                />
              )}
            </HomeSection>

            <HomeSection
              title={t("home.teacher.follow", { label: StudentsLabel })}
              link={{ href: getTenantUrl("/teacher/classes"), label: t("teacherDashboard.myClasses") }}
            >
              {studentsToFollow.length === 0 ? (
                <HomeEmpty icon={CheckCircle2}>{t("home.teacher.nobodyToFollow")}</HomeEmpty>
              ) : (
                <>
                  <HomeTable
                    label={t("home.teacher.follow", { label: StudentsLabel })}
                    rows={studentsToFollow}
                    columns={[
                      { header: StudentLabel, cell: (row) => `${row.first_name} ${row.last_name}` },
                      { header: t("home.absences"), cell: (row) => row.absences },
                      { header: t("home.average"), cell: (row) => decimal(row.average) },
                    ]}
                  />
                  <p className="mt-3 text-xs text-muted-foreground">{t("home.teacher.followRule")}</p>
                </>
              )}
            </HomeSection>
          </div>
        </>
      )}

      <RecentAnnouncements />
    </div>
  );
};

export default TeacherDashboard;
