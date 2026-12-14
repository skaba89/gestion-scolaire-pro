import { useQuery } from "@tanstack/react-query";
import { Clock } from "lucide-react";
import { Button } from "@/components/ui/button";
import { scheduleQueries } from "@/queries/schedule";

/** day_of_week : 1 = lundi … 6 = samedi ; dimanche saisi 0 ou 7. */
const DAYS = ["Dimanche", "Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi"];
const WEEK = [1, 2, 3, 4, 5, 6, 0];

export const ClassSchedule = ({ tenantId, classId }: { tenantId: string; classId: string }) => {
    const { data, isLoading, isError, refetch } = useQuery(scheduleQueries.byClass(tenantId, classId));

    if (isLoading) return <p role="status" className="py-8 text-center text-muted-foreground">Chargement de l'emploi du temps…</p>;
    if (isError) {
        return (
            <div role="alert" className="py-8 text-center space-y-3">
                <p>L'emploi du temps n'a pas pu être chargé.</p>
                <Button variant="outline" onClick={() => void refetch()}>Réessayer</Button>
            </div>
        );
    }
    if (!data?.length) {
        return (
            <div className="py-12 text-center text-muted-foreground border-2 border-dashed rounded-2xl">
                <Clock className="w-12 h-12 mx-auto mb-3 opacity-20" />
                <p>Aucun créneau pour cette classe</p>
            </div>
        );
    }
    return (
        <div className="space-y-4">
            {WEEK.map((day) => ({ day, slots: data.filter((slot) => slot.day_of_week % 7 === day) }))
                .filter(({ slots }) => slots.length > 0)
                .map(({ day, slots }) => (
                    <section key={day} aria-label={DAYS[day]}>
                        <h3 className="font-semibold text-sm mb-2">{DAYS[day]}</h3>
                        <ul className="space-y-1">
                            {slots.map((slot) => (
                                <li key={slot.id} className="flex flex-wrap gap-x-4 gap-y-1 rounded-lg border p-3 text-sm">
                                    <span className="tabular-nums text-muted-foreground">{slot.start_time} – {slot.end_time}</span>
                                    <span className="font-medium">{slot.subject?.name ?? "Matière non définie"}</span>
                                    {slot.teacher && <span>{slot.teacher.first_name} {slot.teacher.last_name}</span>}
                                    {slot.room && <span className="text-muted-foreground">{slot.room.name}</span>}
                                </li>
                            ))}
                        </ul>
                    </section>
                ))}
        </div>
    );
};
