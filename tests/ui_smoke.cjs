// Lightweight DOM smoke check. A real browser test is available in browser_smoke.py.
const fs=require("node:fs"), vm=require("node:vm"), assert=require("node:assert/strict");
class Node {
  constructor(tag="",text=""){this.tag=tag;this.text=text;this.children=[];this.attrs={};this.dataset={};this.value="";this.listeners={};}
  setAttribute(k,v){this.attrs[k]=v;if(k==="value")this.value=v;}
  addEventListener(name,fn){(this.listeners[name]??=[]).push(fn);}
  append(...nodes){this.children.push(...nodes);}
  prepend(...nodes){this.children.unshift(...nodes);}
  replaceChildren(...nodes){this.children=nodes;}
  querySelector(){return null;}
  get classList(){return {toggle(){},add(){},remove(){}};}
  get textContent(){return this.text+this.children.map(n=>n instanceof Node?n.textContent:String(n)).join(" ");}
  set textContent(v){this.text=String(v);}
}
const nodes=Object.fromEntries(["#content","#crumb","#cancel-review","#review-form","#review","#auth-status",".side-note"].map(k=>[k,new Node(k)]));
const document={body:new Node("body"),createElement:t=>new Node(t),createTextNode:t=>new Node("",t),
  querySelector:s=>nodes[s]||null,querySelectorAll:()=>[]};
const sample={id:1,status:"completed",policy:"custom_v1",created:1700000000,checkpoint:2,total:2,attempts:1};
const routes={
  "/auth/session":{mode:"disabled",user:null,csrf:null},
  "/overview":{batches:3,source_rows:3,recent_runs:[sample]},
  "/batches":[],"/runs":[sample],"/audit":[],
  "/cases":{total:1,counts:{open:1},rows:[{id:2,run_id:1,scope:"ORDER",work_key:"O2",outcome:"AMOUNT_MISMATCH",state:"open"}]},
  "/cases/2":{result:{id:2,run_id:1,scope:"ORDER",work_key:"O2",outcome:"AMOUNT_MISMATCH",evidence:{records:[],issues:[]}},
    case:{state:"open",version:0},events:[],edit_fields:[]},
  "/runs/1":sample,"/runs/1/metrics":{counts:{pending:2}},"/runs/1/auto-approval":null,
  "/runs/1/results":{total:1,rows:[{id:1,scope:"ORDER",work_key:"O1",status:"pending",
    outcome:"MATCHED",reason_code:"L1_EXACT_ORDER_MATCH",evidence:{records:[],issues:[]}}]}
};
const location={hash:"#overview"};
const context=vm.createContext({Node,document,location,window:{addEventListener(){}},
  URLSearchParams,FormData,Headers,console,setTimeout:()=>1,clearTimeout(){},crypto:require("node:crypto").webcrypto,
  fetch:async p=>{
    if(p==="/api/structured-error") return {ok:false,status:422,json:async()=>({detail:{
      message:"Only balanced links can be submitted.",
      issues:[{kind:"bank",id:"B1",reason:"Source row is invalid."}]}})};
    const key=p.replace(/^\/api/,"").split("?")[0];
    assert.ok(Object.hasOwn(routes,key),"Unexpected route "+p);
    return {ok:true,json:async()=>routes[key]};
  }});
const html=fs.readFileSync("web/index.html","utf8");
assert.match(html, /<script src="\/studio\.js\?v=[^"]+" defer><\/script>/);
assert.equal((html.match(/<script\b/g)||[]).length,1);
function findClass(node,name) {
  if(!(node instanceof Node))return [];
  const found=(node.className||node.attrs.class||"").split(/\s+/).includes(name)?[node]:[];
  return found.concat(...node.children.map(child=>findClass(child,name)));
}
(async()=>{
  await vm.runInContext(fs.readFileSync("web/studio.js","utf8"),context);
  for(const [hash,expected] of [["#overview","Overview"],["#imports","Data imports"],
    ["#runs","Reconciliation"],["#run/1","Results"],["#exceptions","Exception workspace"],["#case/2","Original evidence"],["#audit","Audit history"]]){
    location.hash=hash;await vm.runInContext("route()",context);
    assert.ok(nodes["#content"].textContent.includes(expected),hash+" failed");
    assert.ok(!nodes["#content"].textContent.includes("Request failed"));
  }
  const message=await vm.runInContext("api('/structured-error').then(()=>'',e=>e.message)",context);
  assert.equal(message,"Only balanced links can be submitted. bank B1: Source row is invalid. (HTTP 422)");
  const styles=fs.readFileSync("web/style.css","utf8");
  const failed=styles.match(/\.badge\.failed,\s*\.badge\.rejected\s*\{([^}]*)\}/);
  assert.ok(failed,"Failed and rejected statuses need error styling.");
  assert.match(failed[1],/background:\s*var\(--danger-bg\)/);
  assert.match(failed[1],/color:\s*var\(--danger\)/);
  assert.doesNotMatch(styles,/\.amber,[^{]*\.failed/);
  assert.match(styles,/\.metric-success\s*\{[^}]*border-top-color:\s*var\(--success\)/);
  assert.match(styles,/\.metric-error\s*\{[^}]*border-top-color:\s*var\(--danger\)/);
  assert.doesNotMatch(styles,/\.metric:nth-child\(/);
  location.hash="#run/1";
  await vm.runInContext("route()",context);
  for(const [status,tone] of [["approved","metric-success"],["rejected","metric-error"]]) {
    const card=findClass(nodes["#content"],"metric").find(n=>n.children[0]?.textContent===status);
    assert.ok(card?.className.split(/\s+/).includes(tone),status+" metric tone missing");
  }
  const settlement=await vm.runInContext("settlementLinksView()",context);
  function findCurrency(node) {
    if(!(node instanceof Node))return null;
    if(node.attrs.pattern==="[A-Z]{3}")return node;
    return node.children.map(findCurrency).find(Boolean)||null;
  }
  const currency=settlement.map(findCurrency).find(Boolean);
  assert.ok(currency,"Currency input missing");
  currency.value="usd";
  for(const listener of currency.listeners.input||[])listener();
  assert.equal(currency.value,"USD","Lowercase currency should normalize before validation");
  console.log("PASS structured API errors and failed-status styling");
  console.log("PASS UI route rendering and currency normalization smoke");
})().catch(e=>{console.error(e);process.exitCode=1;});
