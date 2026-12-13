import { useState, useEffect } from "react";
import { useTranslation } from "react-i18next";
import {
    Dialog,
    DialogContent,
    DialogHeader,
    DialogTitle,
    DialogDescription,
    DialogFooter
} from "@/components/ui/dialog";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Department } from "@/queries/departments";

const NO_HEAD = "none";

interface DepartmentFormDialogProps {
    /** Comptes qui portent le rôle « chef de département ». */
    heads: { id: string; name: string }[];
    open: boolean;
    onOpenChange: (open: boolean) => void;
    editingDepartment: Department | null;
    onSubmit: (formData: any) => void;
    isPending: boolean;
}

export const DepartmentFormDialog = ({
    open,
    onOpenChange,
    editingDepartment,
    onSubmit,
    isPending,
    heads,
}: DepartmentFormDialogProps) => {
    const { t } = useTranslation();
    const [formData, setFormData] = useState({
        name: "",
        code: "",
        description: "",
        head_id: NO_HEAD,
    });

    useEffect(() => {
        if (editingDepartment) {
            setFormData({
                name: editingDepartment.name || "",
                code: editingDepartment.code || "",
                description: editingDepartment.description || "",
                head_id: editingDepartment.head_id || NO_HEAD,
            });
        } else {
            setFormData({
                name: "",
                code: "",
                description: "",
                head_id: NO_HEAD,
            });
        }
    }, [editingDepartment, open]);

    const handleSubmit = (e: React.FormEvent) => {
        e.preventDefault();
        onSubmit({ ...formData, head_id: formData.head_id === NO_HEAD ? null : formData.head_id });
    };

    // Chef actuel absent de la liste (rôle retiré, liste non chargée) : il reste affiché.
    const currentHead = editingDepartment?.head_id;
    const options = currentHead && !heads.some((h) => h.id === currentHead)
        ? [...heads, { id: currentHead, name: t("departments.currentHead") }]
        : heads;

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="max-h-[95vh] flex flex-col p-6">
                <DialogHeader>
                    <DialogTitle>
                        {editingDepartment ? "Modifier le département" : "Nouveau département"}
                    </DialogTitle>
                    <DialogDescription>
                        Le code du département sera utilisé pour générer les numéros d'étudiants (ex: INFO-2024-001).
                    </DialogDescription>
                </DialogHeader>
                <ScrollArea className="flex-1 px-1 overflow-y-auto">
                    <form onSubmit={handleSubmit} className="space-y-4 py-2">
                        <div className="space-y-2">
                            <Label htmlFor="code">Code (Abréviation) *</Label>
                            <Input
                                id="code"
                                placeholder="Ex: INFO, DROIT, ECO"
                                value={formData.code}
                                onChange={(e) => setFormData({ ...formData, code: e.target.value })}
                                required
                                maxLength={10}
                                className="uppercase font-mono"
                            />
                            <p className="text-xs text-muted-foreground">
                                Ce code apparaître dans le numéro d'étudiant des étudiants (ex: <strong>{formData.code || "CODE"}-2024-001</strong>).
                            </p>
                        </div>

                        <div className="space-y-2">
                            <Label htmlFor="name">Nom du département *</Label>
                            <Input
                                id="name"
                                placeholder="Ex: Informatique et Sciences Numériques"
                                value={formData.name}
                                onChange={(e) => setFormData({ ...formData, name: e.target.value })}
                                required
                            />
                        </div>

                        <div className="space-y-2">
                            <Label htmlFor="description">Description</Label>
                            <Textarea
                                id="description"
                                placeholder="Description optionnelle..."
                                value={formData.description}
                                onChange={(e) => setFormData({ ...formData, description: e.target.value })}
                            />
                        </div>

                        <div className="space-y-2">
                            <Label htmlFor="head">{t("departments.head")}</Label>
                            <Select value={formData.head_id} onValueChange={(v) => setFormData({ ...formData, head_id: v })}>
                                <SelectTrigger id="head">
                                    <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                    <SelectItem value={NO_HEAD}>{t("departments.noHead")}</SelectItem>
                                    {options.map((h) => (
                                        <SelectItem key={h.id} value={h.id}>{h.name}</SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                            <p className="text-xs text-muted-foreground">{t("departments.headHelp")}</p>
                        </div>

                        <DialogFooter>
                            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
                                Annuler
                            </Button>
                            <Button type="submit" disabled={isPending}>
                                {isPending ? (editingDepartment ? "Modification..." : "Création...") : (editingDepartment ? "Modifier" : "Créer")}
                            </Button>
                        </DialogFooter>
                    </form>
                </ScrollArea>
            </DialogContent>
        </Dialog>
    );
};
