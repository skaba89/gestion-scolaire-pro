import { formatDistanceToNow } from "date-fns";
import { BookOpen, CalendarCheck, CalendarDays, CheckCircle2, ClipboardList, TrendingUp } from "lucide-react";
import { useTranslation } from "react-i18next";
import { AnalyticsUnavailable } from "@/components/analytics/AnalyticsUnavailable";
import { CollaborativeTools } from "@/components/collaboration/CollaborativeTools";
import { SharedNotes } from "@/components/collaboration/SharedNotes";
import { FigureStrip, HomeEmpty, HomeHeader, HomeSection } from "@/components/dashboard/home/HomeBlocks";
import { ReminderSystem } from "@/components/reminders/ReminderSystem";
import { StudentDigitalBadge } from "@/components/student/StudentDigitalBadge";
import { StudentGradeTrend } from "@/components/student/StudentGradeTrend";
import { Badge } from "@/components/ui/badge";
import { TableSkeleton } from "@/components/ui/TableSkeleton";
import { useStudentData } from "@/features/students/hooks/useStudentData";
import { useStudentLabel } from "@/hooks/useStudentLabel";
import { useTenantUrl } from "@/hooks/useTenantUrl";
import { dateFnsLocale, intlLocale } from "@/lib/locale";

/** Formes renvoyées par GET /students/dashboard/. */
interface HomeGrade {
  id: string; score: number; created_at: string;
  assessments: { name: string; max_score: number | null; subjects: { name: string | null } };
}
interface HomeHomework { id: string; title: string; due_date: string; subject_name: string | null }
interface HomeSlot {
  id: string; day_of_week: number; start_time: string; end_time: string; room: string | null;
  subject_name: string | null; teacher_first: string | null; teacher_last: string | null;
}
interface HomeCheckIn { id: string; check_in_type: "ENTRY" | "EXIT"; checked_at: string }

const SHOWN = 5;
const URGENT_DAYS = 2;
const DAY_MS = 86_400_000;

const StudentDashboard = () => {
  const { t } = useTranslation();
  const { StudentLabel } = useStudentLabel();
  const { getTenantUrl } = useTenantUrl();
  const { student, enrollment, summary, isLoading, queries, ...data } = useStudentData();

  if (isLoading) return <TableSkeleton columns={4} rows={10} />;

  // Compte sans fiche rattachée (404) : état informatif ; toute autre erreur est une panne.
  const status = (queries.dashboard.error as { response?: { status?: number } } | null)?.response?.status;
  if (queries.dashboard.isError && status !== 404) {
    return <AnalyticsUnavailable onRetry={() => queries.dashboard.refetch()} />;
  }
  if (!student) {
    return (
      <div className="flex min-h-[400px] flex-col items-center justify-center gap-3 p-8 text-center">
        <p className="text-lg font-semibold">{t("studentPortal.dashboard.noProfile", { label: StudentLabel.toLowerCase() })}</p>
        <p className="max-w-sm text-sm text-muted-foreground">
          {t("studentPortal.dashboard.noProfileHint", { label: StudentLabel.toLowerCase() })}
        </p>
      </div>
    );
  }

  const grades = (data.grades ?? []) as unknown as HomeGrade[];
  const homework = (data.homework ?? []) as unknown as HomeHomework[];
  const checkIns = (data.checkInHistory ?? []) as unknown as HomeCheckIn[];
  const now = new Date();
  const lessons = ((data.schedule ?? []) as unknown as HomeSlot[])
    .filter((slot) => slot.day_of_week === now.getDay())
    .sort((a, b) => a.start_time.localeCompare(b.start_time));

  const decimal = new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 1 });
  const percent = new Intl.NumberFormat(intlLocale(), { style: "percent", maximumFractionDigits: 0 });
  const today = new Intl.DateTimeFormat(intlLocale(), { weekday: "long", day: "numeric", month: "long", year: "numeric" }).format(now);
  const shortDay = new Intl.DateTimeFormat(intlLocale(), { day: "2-digit", month: "2-digit" });
  const passage = new Intl.DateTimeFormat(intlLocale(), { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
  const isUrgent = (due: string) => new Date(due).getTime() - now.getTime() <= URGENT_DAYS * DAY_MS;
  const trend = grades
    .filter((grade) => grade.assessments.max_score)
    .map((grade) => ({
      date: shortDay.format(new Date(grade.created_at)),
      score: (grade.score / (grade.assessments.max_score as number)) * 20,
    }))
    .reverse();

  return (
    <div className="space-y-8">
      <HomeHeader
        title={t("home.hello", { name: student.first_name || StudentLabel })}
        subtitle={[today, enrollment?.class_name].filter(Boolean).join(", ")}
      >
        <StudentDigitalBadge student={student} className="px-4 py-2" />
      </HomeHeader>

      <FigureStrip
        figures={[
          { icon: TrendingUp, label: t("home.average"), value: summary?.average == null ? "—" : `${decimal.format(summary.average)} / 20` },
          {
            icon: CalendarCheck, label: t("home.attendance"),
            value: summary?.attendanceRate == null ? "—" : percent.format(summary.attendanceRate / 100),
            hint: summary?.attendanceRate == null ? undefined : t("home.student.absences", { count: summary.absences }),
          },
          { icon: CalendarDays, label: t("studentDashboard.todayCourses"), value: String(lessons.length) },
          { icon: ClipboardList, label: t("studentDashboard.homeworkDue"), value: String(homework.length) },
        ]}
      />

      <div className="grid gap-10 lg:grid-cols-2">
        <HomeSection title={t("studentPortal.today.title")} link={{ href: getTenantUrl("/student/schedule"), label: t("studentDashboard.schedule") }}>
          {lessons.length === 0 ? (
            <HomeEmpty icon={CalendarDays}>{t("studentPortal.today.none")}</HomeEmpty>
          ) : (
            <ul className="space-y-2.5">
              {lessons.map((slot) => (
                <li key={slot.id} className="flex items-center gap-5 rounded-xl bg-muted p-4">
                  <p className="w-14 shrink-0 tabular-nums">
                    <span className="block font-display text-lg font-bold">{slot.start_time.slice(0, 5)}</span>
                    <span className="text-sm text-muted-foreground">{slot.end_time.slice(0, 5)}</span>
                  </p>
                  <div className="min-w-0">
                    <p className="font-semibold">{slot.subject_name || t("studentPortal.today.subject")}</p>
                    <p className="text-sm text-muted-foreground">
                      {[
                        [slot.teacher_first, slot.teacher_last].filter(Boolean).join(" "),
                        slot.room && t("home.student.room", { room: slot.room }),
                      ].filter(Boolean).join(", ")}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </HomeSection>

        <HomeSection title={t("studentPortal.upcoming.title")} link={{ href: getTenantUrl("/student/homework"), label: t("studentDashboard.homework") }}>
          {homework.length === 0 ? (
            <HomeEmpty icon={CheckCircle2}>{t("studentPortal.upcoming.none")}</HomeEmpty>
          ) : (
            <ul>
              {homework.slice(0, SHOWN).map((item) => (
                <li key={item.id} className="flex items-center justify-between gap-4 border-b border-border py-3">
                  <div className="min-w-0">
                    <p className="truncate font-semibold">{item.title}</p>
                    <p className="text-sm text-muted-foreground">
                      {[item.subject_name, formatDistanceToNow(new Date(item.due_date), { addSuffix: true, locale: dateFnsLocale() })]
                        .filter(Boolean).join(", ")}
                    </p>
                  </div>
                  {isUrgent(item.due_date) && <Badge variant="outline" className="text-destructive">{t("studentPortal.upcoming.urgent")}</Badge>}
                </li>
              ))}
            </ul>
          )}
        </HomeSection>

        <HomeSection title={t("studentPortal.recent.title")} link={{ href: getTenantUrl("/student/grades"), label: t("studentPortal.recent.seeAll") }}>
          {grades.length === 0 ? (
            <HomeEmpty icon={BookOpen}>{t("studentPortal.recent.none")}</HomeEmpty>
          ) : (
            <ul>
              {grades.slice(0, SHOWN).map((grade) => (
                <li key={grade.id} className="flex items-center justify-between gap-4 border-b border-border py-3">
                  <div className="min-w-0">
                    <p className="truncate font-semibold">{grade.assessments.subjects.name || grade.assessments.name}</p>
                    <p className="truncate text-sm text-muted-foreground">{grade.assessments.name}</p>
                  </div>
                  <p className="shrink-0 font-display text-xl font-bold tabular-nums">
                    {decimal.format(grade.score)}
                    {grade.assessments.max_score && (
                      <span className="text-sm font-medium text-muted-foreground"> / {decimal.format(grade.assessments.max_score)}</span>
                    )}
                  </p>
                </li>
              ))}
            </ul>
          )}
        </HomeSection>

        <HomeSection title={t("studentDashboard.gradeEvolution")}>
          {trend.length === 0
            ? <HomeEmpty icon={TrendingUp}>{t("studentDashboard.noGradesYet")}</HomeEmpty>
            : <StudentGradeTrend points={trend} />}
        </HomeSection>
      </div>

      {checkIns.length > 0 && (
        <HomeSection title={t("checkInHistory.title")}>
          <ul>
            {checkIns.slice(0, SHOWN).map((checkIn) => (
              <li key={checkIn.id} className="flex items-center justify-between gap-4 border-b border-border py-3">
                <p className="font-semibold">{checkIn.check_in_type === "ENTRY" ? t("checkInHistory.entry") : t("checkInHistory.exit")}</p>
                <p className="text-end text-sm text-muted-foreground first-letter:uppercase">{passage.format(new Date(checkIn.checked_at))}</p>
              </li>
            ))}
          </ul>
        </HomeSection>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <ReminderSystem />
        <SharedNotes />
        <CollaborativeTools />
      </div>
    </div>
  );
};

export default StudentDashboard;
