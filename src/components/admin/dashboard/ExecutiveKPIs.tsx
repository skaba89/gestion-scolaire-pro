import { KPICard } from "@/components/dashboard/KPICard";
import { DollarSign, TrendingUp, AlertCircle, GraduationCap, Users, UserCheck, Clock } from "lucide-react";
import { FinancialKPIs, AcademicKPIs, OperationalKPIs } from "@/queries/dashboardKPIs";
import { useStudentLabel } from "@/hooks/useStudentLabel";
import { useCurrency } from "@/hooks/useCurrency";
import { StatsSkeleton } from "@/components/ui/SkeletonLibrary";

export const FinancialExecutiveKPIs = ({
    data,
    period,
    currency: _currencyProp,
    isLoading
}: {
    data: FinancialKPIs | undefined;
    period: string;
    currency?: string;
    isLoading?: boolean;
}) => {
    const { formatCurrency } = useCurrency();
    if (isLoading) return <StatsSkeleton count={4} />;

    return (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
            <KPICard
                title="Revenus totaux"
                value={formatCurrency(data?.totalRevenue || 0)}
                subtitle={`Période: ${period}`}
                icon={<DollarSign className="w-4 h-4" />}
                status="good"
            />
            <KPICard
                title="Taux de recouvrement"
                value={`${(data?.collectionRate ?? 0).toFixed(1)}%`}
                target={90}
                trend={{
                    value: 5.2,
                    direction: "up",
                    label: "vs période précédente",
                }}
                icon={<TrendingUp className="w-4 h-4" />}
                status={
                    (data?.collectionRate || 0) >= 90 ? "good" :
                        (data?.collectionRate || 0) >= 80 ? "warning" :
                            "critical"
                }
            />
            <KPICard
                title="Revenus encaissés"
                value={formatCurrency(data?.paidRevenue || 0)}
                subtitle="Montant payé"
                icon={<DollarSign className="w-4 h-4" />}
                status="good"
            />
            <KPICard
                title="Impayés"
                value={formatCurrency(data?.pendingRevenue || 0)}
                subtitle="À recouvrer"
                icon={<AlertCircle className="w-4 h-4" />}
                status={(data?.pendingRevenue || 0) > 500000 ? "warning" : "good"}
            />
        </div>
    );
};

export const AcademicExecutiveKPIs = ({
    data,
    riskScores,
    isLoading
}: {
    data: AcademicKPIs | undefined;
    riskScores?: { total: number; critical: number; high: number; moderate: number; low: number; unknown: number };
    isLoading?: boolean;
}) => {
    const { studentsLabel, StudentsLabel } = useStudentLabel();
    if (isLoading) return <StatsSkeleton count={4} />;
    return (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
            <KPICard
                title="Taux de réussite global"
                value={`${(data?.overallSuccessRate ?? 0).toFixed(1)}%`}
                target={85}
                trend={{
                    value: 2.3,
                    direction: "up",
                    label: "vs année précédente",
                }}
                icon={<GraduationCap className="w-4 h-4" />}
                status={
                    (data?.overallSuccessRate || 0) >= 85 ? "good" :
                        (data?.overallSuccessRate || 0) >= 75 ? "warning" :
                            "critical"
                }
            />
            <KPICard
                title={`${StudentsLabel} admis`}
                value={data?.passingStudents || 0}
                subtitle={`Sur ${data?.totalStudents || 0} ${studentsLabel}`}
                icon={<Users className="w-4 h-4" />}
                status="good"
            />
            <KPICard
                title="Moyenne générale"
                value={`${(data?.averageGrade ?? 0).toFixed(2)}/20`}
                subtitle="Toutes matières confondues"
                icon={<GraduationCap className="w-4 h-4" />}
                status={(data?.averageGrade || 0) >= 12 ? "good" : "warning"}
            />
            <KPICard
                title={`${StudentsLabel} en difficulté`}
                value={data?.failingStudents || 0}
                subtitle="Nécessitent un suivi"
                icon={<AlertCircle className="w-4 h-4" />}
                status={(data?.failingStudents || 0) > 50 ? "warning" : "good"}
            />
            <KPICard
                title={`${StudentsLabel} à risque (scores enregistrés)`}
                value={riskScores?.critical || 0}
                subtitle={`${(riskScores?.high || 0)} élevé, ${(riskScores?.moderate || 0)} modéré — toutes périodes confondues`}
                icon={<AlertCircle className="w-4 h-4" />}
                status={
                    (riskScores?.critical || 0) > 5 ? "critical" :
                        (riskScores?.critical || 0) > 2 ? "warning" : "good"
                }
            />
            <KPICard
                title="Scores enregistrés non évaluables"
                value={riskScores?.unknown ?? 0}
                subtitle="Évaluations à compléter — non classées comme faible risque"
                icon={<AlertCircle className="w-4 h-4" />}
                status={(riskScores?.unknown ?? 0) > 0 ? "warning" : "good"}
            />
        </div>
    );
};

export const OperationalExecutiveKPIs = ({
    data,
    isLoading
}: {
    data: OperationalKPIs | undefined;
    isLoading?: boolean;
}) => {
    const { studentsLabel } = useStudentLabel();
    if (isLoading) return <StatsSkeleton count={4} />;
    return (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
            <KPICard
                title={`Taux de présence ${studentsLabel}`}
                value={data?.studentAttendanceRate == null ? "—" : `${data.studentAttendanceRate.toFixed(1)}%`}
                target={data?.studentAttendanceRate == null ? undefined : 95}
                icon={<UserCheck className="w-4 h-4" />}
                subtitle={data?.studentAttendanceRate == null ? "Aucune présence saisie" : undefined}
                status={
                    data?.studentAttendanceRate == null ? "neutral" :
                        data.studentAttendanceRate >= 95 ? "good" :
                            data.studentAttendanceRate >= 90 ? "warning" :
                                "critical"
                }
            />
            {/* ANALYTICS-MOCK-01 : aucune donnée de présence des enseignants n'existe ; le taux
                valait toujours 0 % (statut « critique »). Affiché « non mesuré » tant qu'il est null. */}
            <KPICard
                title="Présence profs (Actifs)"
                value={data?.teacherAttendanceRate == null ? "—" : `${data.teacherAttendanceRate.toFixed(1)}%`}
                target={data?.teacherAttendanceRate == null ? undefined : 95}
                icon={<UserCheck className="w-4 h-4" />}
                subtitle={data?.teacherAttendanceRate == null ? "Non mesuré" : "Basé sur les heures saisies"}
                status={
                    data?.teacherAttendanceRate == null ? "neutral" :
                        data.teacherAttendanceRate >= 90 ? "good" :
                            data.teacherAttendanceRate >= 70 ? "warning" :
                                "critical"
                }
            />
            <KPICard
                title="Charge de travail (Total)"
                value={`${data?.totalTeacherHours || 0}h`}
                subtitle="Heures totales déclarées"
                icon={<Clock className="w-4 h-4" />}
                status="good"
            />
            <KPICard
                title="Taux d'abandon"
                value={`${(data?.dropoutRate ?? 0).toFixed(1)}%`}
                subtitle={`${data?.dropoutCount || 0} ${studentsLabel}`}
                icon={<AlertCircle className="w-4 h-4" />}
                status={
                    (data?.dropoutRate || 0) <= 2 ? "good" :
                        (data?.dropoutRate || 0) <= 5 ? "warning" :
                            "critical"
                }
            />
        </div>
    );
};
