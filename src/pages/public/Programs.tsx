import { useParams, Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/api/client";
import { usePublicTenant } from "@/hooks/usePublicTenant";
import { resolveUploadUrl } from "@/utils/url";
import { tenantHeroStyle } from "@/utils/tenantBranding";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  GraduationCap,
  ArrowLeft,
  ChevronRight,
  Loader2,
  UserPlus,
  Target
} from "lucide-react";
import { LanguageSwitcher } from "@/components/LanguageSwitcher";
import { CURRENCIES } from "@/hooks/useCurrency";

import { PublicProgramsHero } from "@/components/programs/PublicProgramsHero";
import { PublicProgramsGrid } from "@/components/programs/PublicProgramsGrid";
import { PublicSubjectsSection } from "@/components/programs/PublicSubjectsSection";

const Programs = () => {
  const { tenantSlug } = useParams<{ tenantSlug: string }>();
  const { t } = useTranslation();

  const { data: tenant, isLoading: tenantLoading } = usePublicTenant(tenantSlug);

  const { data: levels, isLoading: levelsLoading } = useQuery({
    queryKey: ["public-levels", tenant?.slug],
    queryFn: async () => {
      if (!tenant?.slug) return [];
      const { data } = await apiClient.get<any[]>(`/tenants/slug/${tenant.slug}/levels/`);
      return data || [];
    },
    enabled: !!tenant?.slug,
  });

  // Aucun endpoint public n'expose matières/tarifs par établissement pour
  // l'instant — la grille et la section matières gèrent déjà les tableaux vides.
  const subjects: any[] = [];
  const fees: any[] = [];

  // La réponse publique (TenantPublicResponse) n'expose jamais settings ;
  // la devise y est un champ facultatif de premier niveau (GNF à défaut).
  const currencyCode = tenant?.currency || "GNF";
  const currencyConfig = CURRENCIES[currencyCode] || CURRENCIES.GNF;

  const formatAmount = (value: number): string => {
    const formattedNumber = new Intl.NumberFormat(currencyConfig.locale, { minimumFractionDigits: 0, maximumFractionDigits: 0 }).format(value);
    if (currencyConfig.position === "before") return `${currencyConfig.symbol}${formattedNumber}`;
    return `${formattedNumber} ${currencyConfig.symbol}`;
  };

  if (tenantLoading) {
    return (<div className="min-h-screen flex items-center justify-center bg-background"><Loader2 className="w-8 h-8 animate-spin text-primary" /></div>);
  }

  if (!tenant) {
    return (<div className="min-h-screen flex flex-col items-center justify-center bg-background"><h1 className="text-2xl font-bold text-foreground mb-4">Établissement non trouvé</h1><Link to="/"><Button variant="outline"><ArrowLeft className="w-4 w-4 mr-2" />Retour à l'accueil</Button></Link></div>);
  }

  return (
    <div className="min-h-screen bg-background">
      <header className="bg-gradient-hero text-primary-foreground" style={tenantHeroStyle(tenant.landing)}><div className="container mx-auto px-4 py-4"><div className="flex items-center justify-between"><Link to={`/ecole/${tenantSlug}`} className="flex items-center gap-3">{tenant.landing?.logo_url ? (<img src={resolveUploadUrl(tenant.landing.logo_url)} alt={tenant.name} className="h-12 w-auto object-contain" />) : (<div className="h-12 w-12 rounded-lg bg-primary-foreground/20 flex items-center justify-center"><GraduationCap className="w-6 h-6" /></div>)}<span className="font-display font-bold text-xl hidden sm:block">{tenant.name}</span></Link><div className="flex items-center gap-4"><LanguageSwitcher /><Link to={`/admissions/${tenantSlug}`}><Button className="bg-sky hover:bg-sky/90"><UserPlus className="w-4 h-4 mr-2" />Postuler</Button></Link></div></div></div></header>
      <div className="bg-muted/50 border-b"><div className="container mx-auto px-4 py-3"><nav className="flex items-center gap-2 text-sm"><Link to={`/ecole/${tenantSlug}`} className="text-muted-foreground hover:text-foreground">Accueil</Link><ChevronRight className="w-4 w-4 text-muted-foreground" /><span className="text-foreground font-medium">Programmes & Formations</span></nav></div></div>
      <PublicProgramsHero title="Nos Programmes & Formations" description="Découvrez l'ensemble de nos formations et trouvez le programme qui correspond à vos ambitions." />
      <PublicProgramsGrid levels={levels || []} fees={fees || []} levelsLoading={levelsLoading} tenantSlug={tenantSlug || ""} formatAmount={formatAmount} />
      <PublicSubjectsSection subjects={subjects || []} />
      <section className="container mx-auto px-4 py-16"><Card className="bg-gradient-hero text-primary-foreground border-0"><CardContent className="p-8 md:p-12 text-center"><Target className="w-12 h-12 mx-auto mb-4 opacity-80" /><h2 className="text-2xl md:text-3xl font-display font-bold mb-4">Prêt à commencer votre parcours ?</h2><p className="text-primary-foreground/80 mb-6 max-w-xl mx-auto">Rejoignez notre établissement et bénéficiez d'une formation de qualité adaptée à vos objectifs.</p><div className="flex flex-wrap justify-center gap-4"><Link to={`/admissions/${tenantSlug}`}><Button size="lg" className="bg-sky hover:bg-sky/90"><UserPlus className="w-5 h-5 mr-2" />Déposer ma candidature</Button></Link><Link to={`/info/${tenantSlug}`}><Button size="lg" variant="outline" className="border-primary-foreground/30 text-primary-foreground hover:bg-primary-foreground/10" style={{ color: "white" }}>En savoir plus</Button></Link></div></CardContent></Card></section>
      <footer className="bg-card border-t border-border py-8"><div className="container mx-auto px-4 text-center"><p className="text-sm text-muted-foreground">© {new Date().getFullYear()} {tenant.name}. Tous droits réservés.</p></div></footer>
    </div>
  );
};

export default Programs;
