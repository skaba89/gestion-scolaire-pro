import "../src/index.css"; import i18n from "../src/i18n/config";
import { createRoot } from "react-dom/client"; import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AccountingExportDialog } from "../src/features/finance/components/AccountingExportDialog"; import { Toaster } from "sonner";
const q=new URLSearchParams(location.search); const l=q.get("l")||"fr";
void i18n.changeLanguage(l).then(()=>{document.documentElement.lang=l;document.documentElement.dir=l==="ar"?"rtl":"ltr"; if(q.get("dark"))document.documentElement.classList.add("dark");
createRoot(document.getElementById("root")!).render(<QueryClientProvider client={new QueryClient()}><AccountingExportDialog/><Toaster/></QueryClientProvider>);});
