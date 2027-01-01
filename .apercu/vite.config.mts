import { defineConfig } from "vite"; import react from "@vitejs/plugin-react-swc"; import path from "node:path";
const r=path.resolve(import.meta.dirname,"..");
export default defineConfig({root:r,plugins:[react()],optimizeDeps:{entries:[".apercu/m.tsx"]},server:{port:3977,host:"127.0.0.1",fs:{strict:false}},resolve:{alias:[
{find:"@/contexts/TenantContext",replacement:r+"/.apercu/tenant.ts"},{find:"@/hooks/usePermissions",replacement:r+"/.apercu/perm.ts"},{find:"@",replacement:r+"/src"}]}});
