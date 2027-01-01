import { chromium } from "@playwright/test";
const S="/tmp/vues/";
const g=[{day:"2027-01-14",kind:"RECORDED",method:"CASH",count:12,amount:"1850000"},{day:"2027-01-15",kind:"RECORDED",method:"BANK_TRANSFER",count:3,amount:"4200000"},{day:"2027-01-15",kind:"REVERSED",method:"CASH",count:1,amount:"150000"}];
const st={enabled:true,settings:{start_date:"2027-01-01",journal:"GSP",credit_account:"411900",accounts:{CASH:"571000",BANK_TRANSFER:"521000"}},pending:g,excluded:[{payment_id:"p",reference:"REC-2027-0042",day:"2027-01-15",amount:"10000.50",currency:"GNF",reason:"FRACTIONAL"}],excluded_count:1,mismatches:1};
const b=(n,s,c,d)=>({id:n,number:"GSP-20270113-"+n,day:"2027-01-13",status:s,groups:g,created_by:"Compte Fictif",decided_by:null,first_downloaded_at:d,can_approve:c});
const br=await chromium.launch({});
await Promise.all([["fr",1280,0,1],["ar",390,0,1],["fr",390,1,1],["en",1280,0,0],["es",390,0,0],["zh",390,0,1]].map(async([l,w,dark,set])=>{
 const p=await br.newPage({viewport:{width:w,height:1000}}); const err=[]; p.on("pageerror",e=>err.push(e.message));
 await p.route("**/accounting-export/**",r=>r.fulfill({contentType:"application/json",headers:{"access-control-allow-origin":"*","access-control-allow-headers":"*"},body:JSON.stringify(r.request().url().includes("batches")?{items:[b("3","PREPARED",true,null),b("2","PREPARED",false,null),b("1","APPROVED",false,"2027-01-13T10:00:00Z")],total:3}:set?st:{...st,settings:null,pending:[]})}));
 await p.goto(`http://127.0.0.1:3977/.apercu/index.html?l=${l}${dark?"&dark=1":""}`); await p.getByRole("button").first().click(); await p.waitForTimeout(700);
 const o=await p.evaluate(()=>{const d=document.querySelector('[role=dialog]');return [d.scrollWidth,d.clientWidth,document.documentElement.scrollWidth,...[...d.querySelectorAll(".overflow-x-auto")].map(e=>e.scrollWidth-e.clientWidth)]});
 await p.screenshot({path:`${S}v-${l}-${w}-${dark}.png`}); if(o[0]>o[1]||o.slice(3).some(x=>x>0)||o[2]>w||err.length)process.exitCode=1; console.log(l,w,dark,set,"largeurs",o,"erreurs",err);
})); await br.close();
