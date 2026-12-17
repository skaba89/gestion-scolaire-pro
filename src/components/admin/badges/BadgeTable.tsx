import { useTranslation } from "react-i18next";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { QrCode } from "lucide-react";
import { resolveUploadUrl } from "@/utils/url";

interface StudentBadge {
    id: string;
    student_id: string;
    badge_code: string;
    status: "ACTIVE" | "INACTIVE" | "LOST" | "EXPIRED";
    /** Absent des cartes élèves (seul le code est stocké) : ne jamais le lire sans contrôle. */
    issued_at?: string | null;
    student?: {
        first_name: string;
        last_name: string;
        registration_number?: string | null;
        photo_url?: string | null;
    };
    classroomName?: string;
    levelName?: string;
}

interface BadgeTableProps {
    badges: StudentBadge[];
    onSelect: (badge: StudentBadge) => void;
    onUpdateStatus: (id: string, status: any) => void;
    onDelete: (id: string) => void;
    statusLabels: Record<string, string>;
    statusColors: Record<string, string>;
    /** Libellé de l'établissement : « Élève » (école) ou « Étudiant » (université). */
    studentLabel?: string;
}

export function BadgeTable({
    badges,
    onSelect,
    onUpdateStatus: _onUpdateStatus,
    onDelete: _onDelete,
    statusLabels,
    statusColors,
    studentLabel = "Élève",
}: BadgeTableProps) {
    const { t } = useTranslation();
    return (
        <Table>
            <TableHeader>
                <TableRow>
                    <TableHead>{studentLabel}</TableHead>
                    <TableHead>Classe</TableHead>
                    <TableHead>Matricule</TableHead>
                    <TableHead>Code Badge</TableHead>
                    <TableHead>Statut</TableHead>
                    <TableHead>Actions</TableHead>
                </TableRow>
            </TableHeader>
            <TableBody>
                {badges.map((badge) => (
                    <TableRow key={badge.id}>
                        <TableCell className="font-medium">
                            <div className="flex items-center gap-3">
                                {badge.student?.photo_url ? (
                                    <img
                                        src={resolveUploadUrl(badge.student.photo_url)}
                                        alt={`${badge.student.first_name} ${badge.student.last_name}`}
                                        className="w-8 h-8 rounded-full object-cover"
                                    />
                                ) : (
                                    <div aria-hidden="true" className="w-8 h-8 rounded-full bg-muted flex items-center justify-center text-xs font-medium">
                                        {badge.student?.first_name?.[0]}{badge.student?.last_name?.[0]}
                                    </div>
                                )}
                                <span>{badge.student?.first_name} {badge.student?.last_name}</span>
                            </div>
                        </TableCell>
                        <TableCell>
                            {badge.classroomName || "-"}
                            {badge.levelName && <span className="block text-xs text-muted-foreground">{badge.levelName}</span>}
                        </TableCell>
                        <TableCell>{badge.student?.registration_number || "-"}</TableCell>
                        <TableCell>
                            <code className="bg-muted px-2 py-1 rounded text-sm">
                                {badge.badge_code}
                            </code>
                        </TableCell>
                        <TableCell>
                            <Badge className={statusColors[badge.status]}>
                                {statusLabels[badge.status]}
                            </Badge>
                        </TableCell>
                        <TableCell>
                            <div className="flex gap-2">
                                <Button aria-label={t("common.qrCode")}
                                    variant="outline"
                                    size="sm"
                                    onClick={() => onSelect(badge)}
                                >
                                    <QrCode className="h-4 w-4" />
                                </Button>
                            </div>
                        </TableCell>
                    </TableRow>
                ))}
            </TableBody>
        </Table>
    );
}
