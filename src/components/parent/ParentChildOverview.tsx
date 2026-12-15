import { useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { BookOpen, Users } from "lucide-react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { HomeEmpty, HomeSection } from "@/components/dashboard/home/HomeBlocks";
import { parentsService } from "@/features/parents/services/parentsService";
import { useTenantUrl } from "@/hooks/useTenantUrl";
import { intlLocale } from "@/lib/locale";
import { attendanceSummary, averageOn20 } from "@/lib/student-metrics";
import { cn } from "@/lib/utils";

interface Child { student_id: string; first_name?: string; last_name?: string }

interface ParentChildOverviewProps {
  childrenList: Child[];
  tenantId: string;
  /** Bloc placé entre les chiffres de l'enfant et ses notes (paiement). */
  payment?: ReactNode;
}

const LATEST_GRADES = 3;

/** Accueil parent : un enfant à la fois, ses deux chiffres clés, puis ses dernières notes. */
export const ParentChildOverview = ({ childrenList, tenantId, payment }: ParentChildOverviewProps) => {
  const { t } = useTranslation();
  const { getTenantUrl } = useTenantUrl();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const child = childrenList.find((c) => c.student_id === selectedId) ?? childrenList[0];
  const studentId = child?.student_id ?? "";

  const { data: enrollment } = useQuery({
    queryKey: ["student-enrollment", tenantId, studentId],
    queryFn: () => parentsService.getStudentEnrollment(studentId),
    enabled: !!studentId,
  });
  const { data: grades, isError: gradesUnavailable } = useQuery({
    queryKey: ["parent-home-grades", tenantId, studentId],
    queryFn: () => parentsService.getStudentAllGradesDetailed(studentId),
    enabled: !!studentId,
  });
  const { data: attendance } = useQuery({
    queryKey: ["student-attendance-stats", tenantId, studentId],
    queryFn: async () => attendanceSummary(await parentsService.getStudentAllAttendance(studentId)),
    enabled: !!studentId,
  });

  if (!child) {
    return (
      <HomeEmpty icon={Users}>
        {t("parentPortal.grid.none")}. {t("parentPortal.grid.noneHint")}
      </HomeEmpty>
    );
  }

  const decimal = new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 1 });
  const percent = new Intl.NumberFormat(intlLocale(), { style: "percent", maximumFractionDigits: 0 });
  const average = grades ? averageOn20(grades) : null;
  const latest = (grades ?? [])
    .filter((g) => g.score !== null)
    .sort((a, b) => (b.assessments?.date ?? "").localeCompare(a.assessments?.date ?? ""))
    .slice(0, LATEST_GRADES);
  const className = enrollment?.classrooms?.name || enrollment?.levels?.name;

  return (
    <div className="space-y-8">
      <section aria-label={`${child.first_name} ${child.last_name}`} className="home-hero rounded-2xl p-5 text-white shadow-lg sm:p-7">
        {childrenList.length > 1 && (
          <div role="group" aria-label={t("parentDashboard.myChildren")} className="mb-5 flex flex-wrap gap-2">
            {childrenList.map((c) => (
              <button
                key={c.student_id}
                type="button"
                aria-pressed={c.student_id === studentId}
                onClick={() => setSelectedId(c.student_id)}
                className={cn(
                  "min-h-11 rounded-full border px-4 text-sm font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white",
                  c.student_id === studentId ? "border-white bg-white text-navy" : "border-white/40 hover:bg-white/10",
                )}
              >
                {c.first_name}
              </button>
            ))}
          </div>
        )}
        <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
          <div>
            <h1 className="font-display text-2xl font-bold sm:text-3xl">{child.first_name} {child.last_name}</h1>
            {className && <p className="text-white/80">{className}</p>}
          </div>
          <Link to={getTenantUrl(`/parent/children/${studentId}`)} className="py-2 text-sm font-semibold underline underline-offset-4">
            {t("parentPortal.childCard.seeDetails")}
          </Link>
        </div>
        <dl className="mt-5 grid max-w-md grid-cols-2 gap-6">
          <div className="flex flex-col-reverse justify-end">
            <dt className="text-sm text-white/80">{t("home.average")}</dt>
            <dd className="font-display text-3xl font-bold">
              {average == null ? "—" : <>{decimal.format(average)}<span className="text-lg"> / 20</span></>}
            </dd>
          </div>
          <div className="flex flex-col-reverse justify-end">
            <dt className="text-sm text-white/80">
              {attendance?.rate == null ? t("home.attendance") : t("home.parent.attendanceAndAbsences", { count: attendance.absent })}
            </dt>
            <dd className="font-display text-3xl font-bold">{attendance?.rate == null ? "—" : percent.format(attendance.rate / 100)}</dd>
          </div>
        </dl>
      </section>

      {payment}

      <HomeSection title={t("parentDashboard.latestGrades")} link={{ href: getTenantUrl("/parent/report-cards"), label: t("home.parent.seeAll") }}>
        {latest.length === 0 ? (
          <HomeEmpty icon={BookOpen}>
            {gradesUnavailable ? t("dashboard.analyticsUnavailable.title") : t("parentDashboard.noRecentGrade")}
          </HomeEmpty>
        ) : (
          <ul>
            {latest.map((grade) => (
              <li key={grade.id} className="flex items-center justify-between gap-4 border-b border-border py-3">
                <div className="min-w-0">
                  <p className="truncate font-semibold">{grade.assessments?.subjects?.name}</p>
                  <p className="truncate text-sm text-muted-foreground">
                    {[grade.assessments?.name, grade.assessments?.date && new Date(grade.assessments.date).toLocaleDateString(intlLocale(), { day: "numeric", month: "long" })]
                      .filter(Boolean).join(", ")}
                  </p>
                </div>
                <p className="shrink-0 font-display text-xl font-bold tabular-nums">
                  {decimal.format(grade.score as number)}
                  <span className="text-sm font-medium text-muted-foreground"> / {decimal.format(grade.max_score)}</span>
                </p>
              </li>
            ))}
          </ul>
        )}
      </HomeSection>
    </div>
  );
};
