"use strict";
const $ = s => document.querySelector(s);
const content = $("#content");
const kinds = ["internal","processor","bank"];
const chosen = {internal:"",processor:"",bank:""};
let routeVersion = 0, timer = null, decision = null;
function el(tag, attrs={}, ...children) {
  const node = document.createElement(tag);
  for (const [k,v] of Object.entries(attrs)) {
    if (k.startsWith("on")) node.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "class") node.className = v;
    else if (k !== "value" && v !== undefined && v !== null && v !== false)
      node.setAttribute(k, v === true ? "" : String(v));
  }
  for (const child of children.flat(Infinity)) {
    if (child !== null && child !== undefined && child !== false)
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  if (Object.hasOwn(attrs,"value")) node.value = attrs.value;
  return node;
}
const actionRoles={"Inspect columns":["analyst","admin"],"Save import":["analyst","admin"],
  "Queue reconciliation":["analyst","admin"],"Retry from checkpoint":["analyst","admin"],
  "Start investigation":["analyst","admin"],"Assign":["analyst","admin"],
  "Validate and submit for approval":["analyst","admin"],"Approve":["reviewer","admin"],
  "Reject match":["reviewer","admin"],"Approve resolution":["reviewer","admin"],
  "Return for investigation":["reviewer","admin"],"Reopen case":["reviewer","admin"],
  "Link to approved case":["reviewer","admin"],"Start automatic approval":["reviewer","admin"],
  "Retry approval job":["reviewer","admin"]};
const button = (label, fn, cls="secondary", extra={}) => el("button",{type:"button",class:cls,onClick:fn,
  ...(actionRoles[label] && !can(actionRoles[label])?{disabled:true}:{}),...extra},label);
const link = (label, href, cls="") => el("a",{href,class:cls},label);
const badge = status => el("span",{class:"badge " + status},status);
const panel = (...c) => el("section",{class:"panel"},...c);
const heading = (title, desc) => el("div",{class:"heading"},el("div",{},el("div",{class:"eyebrow"},"Financial reconciliation"),el("h1",{},title),el("p",{},desc)));
const fmt = n => Number(n || 0).toLocaleString();
const when = t => t ? new Date(t*1000).toLocaleString() : "—";
const pretty = v => JSON.stringify(v,null,2);
function errorMessage(detail, status) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail.map(d => (d.loc||[]).filter(x=>x!=="body").join(".")+
      ": "+(d.msg||"Invalid value")).filter(Boolean);
    return messages.join("; ") || "Request failed ("+status+").";
  }
  if (detail && typeof detail === "object") {
    const issues = Array.isArray(detail.issues) ? detail.issues.map(issue => {
      if (typeof issue === "string") return issue;
      if (!issue || typeof issue !== "object") return "";
      const source = [issue.kind, issue.id].filter(v=>v!==undefined && v!==null && String(v)).join(" ");
      return [source, issue.reason].filter(Boolean).join(": ");
    }) : [];
    const messages = [detail.message, ...issues].filter(v=>typeof v==="string" && v.trim());
    return messages.join(" ") || "Request failed ("+status+").";
  }
  return "Request failed ("+status+").";
}
async function api(path, options={}) {
  const headers=new Headers(options.headers||{});
  if(csrfToken && options.method && !["GET","HEAD"].includes(options.method.toUpperCase()))
    headers.set("X-CSRF-Token",csrfToken);
  const r = await fetch("/api" + path, {...options,headers});
  if(r.status===401 && authMode==="required"){showLogin();throw Error("Your session has ended.");}
  let data;
  try { data = await r.json(); } catch { throw Error("Invalid server response."); }
  if (!r.ok) throw Error(errorMessage(data.detail,r.status)+" (HTTP "+r.status+")");
  return data;
}
const post = (path, data) => api(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
function error(e, target=content) {
  const old = target.querySelector(".error");
  if (old) old.remove();
  target.prepend(el("div",{class:"notice error",role:"alert"},e.message || String(e)));
}
function act(fn, target=content) { return async (...args) => {try {await fn(...args);} catch(e) {error(e,target);}}; }
function table(headers, rows) {
  return el("div",{class:"table-wrap"},el("table",{},
    el("thead",{},el("tr",{},headers.map(h=>el("th",{},h)))),
    el("tbody",{},rows.length ? rows.map(row=>el("tr",{},row.map(v=>el("td",{},v)))) :
      el("tr",{},el("td",{colspan:headers.length,class:"empty"},"No records.")))));
}
function select(options, value, onChange) {
  return el("select",{value,onChange},options.map(([v,l])=>el("option",{value:v},l)));
}
async function allBatches() {
  const out=[];
  for (let offset=0;;offset+=200) {
    const page=await api("/batches?limit=200&offset="+offset);
    out.push(...page); if(page.length<200) return out;
  }
}
function go(hash) { if(location.hash === hash) route(); else location.hash = hash; }
async function overview() {
  const d=await api("/overview");
  const latest=d.recent_runs[0];
  let metrics=null, cases=null;
  if(latest?.status==="completed") [metrics,cases]=await Promise.all([
    api("/runs/"+latest.id+"/metrics"),api("/cases?run_id="+latest.id+"&limit=1")]);
  return [heading("Overview","Live information from this local workspace."),
    el("div",{class:"metrics"},
      [["Imported batches",d.batches,""],["Source rows",d.source_rows,""],
       ["Pending review",metrics?.counts.pending || 0,"metric-warning"],
       ["Active exceptions",cases ? (cases.counts.open||0)+(cases.counts.investigating||0)+(cases.counts.awaiting_approval||0) : 0,"metric-warning"]]
      .map(([label,value,tone])=>el("div",{class:"metric"+(tone?" "+tone:"")},el("span",{},label),el("strong",{},fmt(value))))),
    latest ? el("p",{class:"muted"},"Review and exception counts refer to latest run #"+latest.id+".") : null,
    panel(el("div",{class:"panel-head"},el("h2",{},"Recent runs"),link("Reconciliation →","#runs","button")),
      table(["Run","Status","Policy","Created"],d.recent_runs.map(r=>[
        link("#"+r.id,"#run/"+r.id),badge(r.status),r.policy,when(r.created)]))),
    panel(el("h2",{},"Start a reconciliation"),el("p",{class:"muted"},"Import three source files, select their batches, then queue a run."),
      el("div",{class:"actions"},link("Import data","#imports","button primary"),link("New run","#runs","button"))),
    latest && latest.status!=="completed" ? el("div",{class:"notice"},"Latest run is "+latest.status+". ",link("View run","#run/"+latest.id)) : null];
}
async function imports() {
  const history=await allBatches();
  const file=el("input",{type:"file",accept:".csv","aria-label":"CSV file"});
  const kind=select(kinds.map(k=>[k,k]),"internal",()=>preview.replaceChildren());
  kind.setAttribute("aria-label","Source type");
  const preview=el("div");
  file.addEventListener("change",()=>preview.replaceChildren());
  async function inspectFile() {
    if(!file.files[0]) throw Error("Choose a CSV file first.");
    const f=new FormData();f.append("file",file.files[0]);f.append("kind",kind.value);
    const data=await api("/inspect",{method:"POST",body:f});
    const fields={...data.suggested}, controls=[];
    for(const field of data.fields) {
      const c=select([["","Unmapped"],...data.headers.map(h=>[h,h])],fields[field]||"",
        e=>{fields[field]=e.target.value;});
      controls.push(el("label",{},field.replaceAll("_"," "),c));
    }
    const save=button("Save import",act(async()=>{
      const mapping=Object.fromEntries(Object.entries(fields).filter(([,v])=>v));
      const form=new FormData();form.append("file",file.files[0]);form.append("kind",kind.value);
      form.append("mapping",JSON.stringify(mapping));save.disabled=true;
      try {
        const result=await api("/batches",{method:"POST",body:form});
        chosen[kind.value]=String(result.id);
        await route();
        content.prepend(el("div",{class:"notice"},"Batch #"+result.id+" saved. ",link("Create run","#runs")));
      } finally {save.disabled=false;}
    },preview),"primary");
    preview.replaceChildren(el("p",{class:"muted"},fmt(data.rows)+" rows · Review suggested mappings. Invalid rows are retained for review."),
      el("div",{class:"fields"},controls),
      el("details",{},el("summary",{},"Original preview"),el("pre",{class:"detail"},pretty(data.sample))),
      el("div",{class:"actions"},save));
  }
  return [heading("Data imports","CSV files are stored as separate, immutable batches."),
    panel(el("h2",{},"Import a source"),
      el("div",{class:"fields"},el("label",{},"Source type",kind),el("label",{},"CSV file",file)),
      el("div",{class:"actions"},button("Inspect columns",act(inspectFile),"primary")),preview),
    panel(el("h2",{},"Saved batches"),
      table(["Batch","Source","File","Rows","Invalid","Use"],history.map(b=>[
        "#"+b.id,b.kind,b.filename,fmt(b.rows),fmt(b.invalid_rows),
        button("Select",()=>{chosen[b.kind]=String(b.id);go("#runs");})])))];
}
async function runs() {
  const [batches, recent]=await Promise.all([allBatches(),api("/runs")]);
  const controls={};
  for(const k of kinds) {
    controls[k]=select([["","Select batch"],...batches.filter(b=>b.kind===k).map(b=>
      [String(b.id),"#"+b.id+" "+b.filename+" ("+fmt(b.rows)+")"])],chosen[k],e=>{chosen[k]=e.target.value;});
    controls[k].setAttribute("aria-label",k);
  }
  const policy=select([["strict","Strict · unconfigured rules require review"],
    ["reconriver_mixed_v1","ReconRiver synthetic benchmark"],
    ["custom_v1","Custom · single-currency policy"],
    ["grouped_v1","Grouped orders · manual review"],
    ["refunds_v1","Linked refunds · manual review"]],"strict",()=>updatePolicy());
  policy.setAttribute("aria-label","Policy");
  const synthetic=el("input",{type:"checkbox","aria-label":"I confirm this is synthetic test data."});
  const currency=el("input",{value:"USD",maxlength:3,pattern:"[A-Z]{3}"});
  const rate=el("input",{type:"number",min:"0",max:"1",step:"0.00000001",value:"0.029"});
  const fixed=el("input",{type:"number",min:"0",step:"0.000001",value:"0.30"});
  const days=el("input",{type:"number",min:"0",max:"365",step:"1",value:"3"});
  const units=el("input",{type:"number",min:"0",max:"3",step:"1",value:"2"});
  const refundFee=el("input",{type:"number",min:"0",step:"0.000001",value:"0"});
  const refundBox=el("label",{},"Fixed fee per refund",refundFee);
  const synthBox=el("div",{class:"notice"},el("p",{},"Synthetic policy assumes 2.9% + 0.30 fee and a 3-day window."),
    el("label",{class:"check"},synthetic,"I confirm this is synthetic test data."));
  const customBox=el("div",{},el("div",{class:"notice"},"Custom policy supports gross minus fee, one currency, and no separate tax."),
    el("div",{class:"fields"},el("label",{},"Currency",currency),el("label",{},"Fee rate (0–1)",rate),
      el("label",{},"Fixed fee",fixed),el("label",{},"Window days",days),
      el("label",{},"Currency decimal places",units),refundBox));
  const groupBox=el("div",{class:"notice"},"Grouped orders compare totals for one order reference. Linked refunds require original capture IDs and a configured fee per refund. Review independent evidence before approval. Automatic approval is unsupported.");
  const autoCheck=el("input",{type:"checkbox","aria-label":"Auto-approve verified matches"});
  const autoActor=identityInput({placeholder:"Operator name","aria-label":"Automatic approval operator",maxlength:100});
  const autoSettings=el("div",{},el("label",{class:"check"},autoCheck,
    "Authorize automatic approval of verified matches after this run"),
    el("label",{},"Requesting operator",autoActor));
  function updatePolicy() {
    autoSettings.hidden=!can(["reviewer","admin"]) || ["strict","grouped_v1","refunds_v1"].includes(policy.value);
    if(["strict","grouped_v1","refunds_v1"].includes(policy.value)){autoCheck.checked=false;autoActor.value=authUser?.username||"";}
    synthBox.hidden=policy.value!=="reconriver_mixed_v1";
    customBox.hidden=!["custom_v1","grouped_v1","refunds_v1"].includes(policy.value);
    groupBox.hidden=!["grouped_v1","refunds_v1"].includes(policy.value);
    refundBox.hidden=policy.value!=="refunds_v1";
    synthetic.checked=false;
  }
  updatePolicy();
  if(!can(["reviewer","admin"]))autoSettings.hidden=true;
  let key=null, lastPayload="";
  const queue=button("Queue reconciliation",act(async()=>{
    const payload={...Object.fromEntries(kinds.map(k=>[k,Number(controls[k].value)])),policy:policy.value};
    if(kinds.some(k=>!payload[k])) throw Error("Select all three source batches.");
    if(policy.value==="reconriver_mixed_v1") {
      if(!synthetic.checked) throw Error("Confirm the synthetic test policy.");
      payload.confirm_synthetic=true;
    }
    if(["custom_v1","grouped_v1","refunds_v1"].includes(policy.value)) payload.custom={currency:currency.value.toUpperCase(),
      rate:rate.value,fixed:fixed.value,window_days:Number(days.value),minor_units:Number(units.value)};
    if(policy.value==="refunds_v1") payload.custom.refund_fee=refundFee.value;
    if(autoCheck.checked) {
      if(!autoActor.value.trim()) throw Error("Enter the automatic approval operator.");
      payload.auto_approve=true;payload.auto_actor=autoActor.value.trim();payload.confirm_auto_approval=true;
    }
    const signature=JSON.stringify(payload);
    if(!key || signature!==lastPayload) {key=crypto.randomUUID();lastPayload=signature;}
    queue.disabled=true;
    try {const r=await post("/runs",{...payload,request_key:key});key=null;go("#run/"+r.id);}
    finally {queue.disabled=false;}
  }),"primary");
  return [heading("Reconciliation","Choose exactly one batch per source. Runs never include unrelated batches."),
    panel(el("h2",{},"New run"),el("div",{class:"fields"},kinds.map(k=>el("label",{},k,controls[k]))),
      el("label",{},"Policy",policy),synthBox,customBox,groupBox,autoSettings,
      el("p",{class:"muted"},"Strict mode leaves unknown fees and settlement rules unverified."),
      el("div",{class:"actions"},queue)),
    panel(el("h2",{},"Run history"),runTable(recent),
      el("p",{class:"muted"},"Showing the latest 50 runs. Open a run by its ID."),runLookup(),
      link("Compare runs","#compare","button"),link("Settlement links","#settlement-links","button"),
      link("Settlement reviews","#settlement-reviews","button"))];
}
function runLookup() {
  const id=el("input",{type:"number",min:1,placeholder:"Run ID"});
  return el("div",{class:"actions"},id,button("Open run",()=>{if(Number(id.value)>0)go("#run/"+Number(id.value));}));
}
function runTable(rows) {
  return table(["Run","Status","Policy","Created"],rows.map(r=>[
    link("#"+r.id,"#run/"+r.id),badge(r.status),r.policy,when(r.created)]));
}
async function exceptions(query="") {
  return caseQueue(new URLSearchParams(query).get("run") || "");
}
async function runView(id, initialStatus="") {
  const run=await api("/runs/"+id);
  const top=heading("Run #"+id,"Policy · "+run.policy+" · "+when(run.created));
  const statePanel=panel(el("div",{class:"panel-head"},el("h2",{},"Run status"),badge(run.status)),
    el("p",{},fmt(run.checkpoint)+" / "+(run.total===null?"planning":fmt(run.total))+" results checkpointed"),
    el("progress",{class:"run-progress",max:100,value:run.total?100*run.checkpoint/run.total:0}),
    el("p",{class:"muted"},"Worker attempts: "+run.attempts));
  if(run.error) statePanel.append(el("div",{class:"notice error"},run.error));
  if(run.status==="failed") statePanel.append(button("Retry from checkpoint",act(async()=>{
    await post("/runs/"+id+"/retry",{});await route();
  }),"primary"));
  if(["queued","running"].includes(run.status)) {
    timer=setTimeout(()=>route(),2500);
    return [top,statePanel,el("p",{class:"muted"},"The worker will resume after an interrupted lease. This page refreshes automatically.")];
  }
  if(run.status!=="completed") return [top,statePanel];
  const [metrics,approvalPanel]=await Promise.all([api("/runs/"+id+"/metrics"),autoPanel(id)]);
  const metricTone={pending:"warning",exception:"warning",approved:"success",rejected:"error"};
  const cards=el("div",{class:"metrics"},["pending","exception","approved","rejected"].map(s=>
    el("div",{class:"metric metric-"+metricTone[s]},el("span",{},s==="exception"?"Detected exceptions":s),el("strong",{},fmt(metrics.counts[s])))));
  const scope=select([["","All scopes"],["ORDER","Orders"],["SETTLEMENT","Settlements"]],"",()=>load(0));
  const status=select([["","All statuses"],...["pending","exception","approved","rejected"].map(s=>[s,s])],initialStatus,()=>load(0));
  const search=el("input",{placeholder:"Search key, outcome or reason",maxlength:120});
  const area=el("div");
  let serial=0;
  async function load(offset) {
    const my=++serial;
    const params=new URLSearchParams({scope:scope.value,status:status.value,q:search.value,offset:String(offset)});
    const page=await api("/runs/"+id+"/results?"+params);
    if(my!==serial)return;
    const rows=page.rows.map(r=>{
      const e=r.evidence;
      const details=el("details",{class:"result-detail"},el("summary",{},r.scope+" · "+r.work_key+" · "+r.outcome),
        el("p",{},"Reason "+r.reason_code+" · "+(e.currency||"")),
        el("p",{},"Expected "+(e.expected??"—")+" · Received "+(e.received??"—")+" · Difference "+(e.difference??"—")),
        ...(e.issues||[]).map(x=>el("p",{class:"notice"},x)),
        el("details",{},el("summary",{},"Evidence records"),el("pre",{class:"detail"},pretty(e.records))),
        e.group_review_required ? el("div",{class:"notice"},e.refund_group ? "Explicit refund links verified · "+e.refund_state+" refund. Verify independent evidence before approval." : "Group totals match. Individual pairings are not inferred. Verify independent evidence before approval.",
          e.refund_group ? table(["Refund", "Capture", "Amount", "Currency"],
            (e.links||[]).map(l=>[l.refund_id,l.capture_id,l.amount,l.currency])) :
            el("pre",{class:"detail"},pretty(e.links))) : null,
        e.invalid_source ? el("pre",{class:"detail"},pretty(e.invalid_source)) : null);
      if(r.status==="exception" || (r.status==="rejected" && !["MATCHED","REFUND_MATCHED"].includes(r.outcome))) details.append(el("div",{class:"actions"},
        link("Investigate exception","#case/"+r.id,"button primary")));
      if(r.status==="pending") {
        const open=action=>{decision={id:r.id,action,refresh:()=>load(offset)};
          $("#review-description").textContent=action+" result "+r.work_key;
          $("#review-form").reset();
          $("#review-error").hidden=true;$("#review-error").textContent="";
          const reviewer=$("#review-form").elements.actor;
          if(authUser){reviewer.value=authUser.username;reviewer.readOnly=true;}
          const confirm=$("#group-confirm"), required=action==="approve" && !!e.group_review_required;
          confirm.hidden=!required;confirm.querySelector("input").required=required;
          $("#review").showModal();};
        details.append(el("div",{class:"actions"},
          r.status==="pending" && ["MATCHED","REFUND_MATCHED"].includes(r.outcome) ?
            button("Approve",()=>open("approve"),"primary") : null,
          button("Reject match",()=>open("reject"),"secondary danger")));
      }
      return details;
    });
    area.replaceChildren(...rows,el("div",{class:"pager"},
      button("Previous",act(()=>load(Math.max(0,offset-50))),"secondary",{disabled:offset===0}),
      el("span",{},page.total?fmt(offset+1)+"–"+fmt(Math.min(offset+50,page.total))+" of "+fmt(page.total):"No results"),
      button("Next",act(()=>load(offset+50)),"secondary",{disabled:offset+50>=page.total})));
  }
  const form=el("form",{class:"toolbar",onSubmit:act(async e=>{e.preventDefault();await load(0);})},
    scope,status,search,el("button",{type:"submit",class:"secondary"},"Search"),
    link("Export CSV","/api/runs/"+id+"/export","button"));
  const resultPanel=panel(el("div",{class:"panel-head"},el("h2",{},"Results"),
    link("Investigate exceptions","#exceptions?run="+id,"button")),form,area);
  await load(0);
  return [top,statePanel,cards,approvalPanel,resultPanel];
}
async function audit() {
  const area=el("div");
  async function load(offset) {
    const rows=await api("/audit?offset="+offset);
    area.replaceChildren(table(["Time","Event","Subject","Actor","Details"],rows.map(r=>[
      when(r.created),r.event,r.subject,r.actor,el("details",{},el("summary",{},"View"),el("pre",{class:"detail"},pretty(r.detail)))])),
      el("div",{class:"pager"},button("Previous",act(()=>load(Math.max(0,offset-50))),"secondary",{disabled:!offset}),
      button("Next",act(()=>load(offset+50)),"secondary",{disabled:rows.length<50})));
  }
  await load(0);
  return [heading("Audit history","Recorded imports, run requests and review decisions."),panel(area)];
}
async function route() {
  const version=++routeVersion;
  clearTimeout(timer);timer=null;
  const raw=location.hash.slice(1)||"overview";
  const [path,query=""]=raw.split("?");
  const view=path.split("/")[0], parts=path.split("/");
  const labels={overview:"Overview",imports:"Data imports",runs:"Reconciliation",run:"Run",compare:"Compare runs","settlement-links":"Settlement links","settlement-reviews":"Settlement reviews","settlement-review":"Settlement review",case:"Exception case",exceptions:"Exceptions",audit:"Audit history"};
  $("#crumb").textContent=labels[view]||"Overview";
  document.querySelectorAll("nav a").forEach(a=>a.classList.toggle("active",
    a.dataset.view===(["run","compare","settlement-links","settlement-reviews","settlement-review"].includes(view)?"runs":view==="case"?"exceptions":view)));
  content.replaceChildren(el("p",{class:"muted"},"Loading…"));
  try {
    let nodes;
    if(view==="imports")nodes=await imports();
    else if(view==="runs")nodes=await runs();
    else if(view==="compare")nodes=await comparisonView(query);
    else if(view==="settlement-links")nodes=await settlementLinksView();
    else if(view==="settlement-reviews")nodes=await settlementReviewList(query);
    else if(view==="settlement-review" && /^\d+$/.test(parts[1]||""))nodes=await settlementReviewDetail(Number(parts[1]));
    else if(view==="exceptions")nodes=await exceptions(query);
    else if(view==="case" && /^\d+$/.test(parts[1]||""))nodes=await caseDetail(Number(parts[1]));
    else if(view==="audit")nodes=await audit();
    else if(view==="run" && /^\d+$/.test(parts[1]||""))
      nodes=await runView(Number(parts[1]),new URLSearchParams(query).get("status")||"");
    else nodes=await overview();
    if(version===routeVersion) content.replaceChildren(...nodes.filter(Boolean));
  } catch(e) {if(version===routeVersion && !loginVisible){content.replaceChildren();error(e);}}
}
let reviewSubmitting=false;
$("#cancel-review").addEventListener("click",()=>{if(!reviewSubmitting)$("#review").close();});
$("#review").addEventListener("cancel",e=>{if(reviewSubmitting)e.preventDefault();});
$("#review-form").addEventListener("submit",async e=>{
  e.preventDefault();
  if(!decision || reviewSubmitting)return;
  const form=new FormData(e.target), current=decision;
  const message=$("#review-error"), submit=e.target.querySelector('[type="submit"]');
  message.hidden=true;message.textContent="";reviewSubmitting=true;submit.disabled=true;
  try {
    await post("/results/"+current.id+"/decision",{action:current.action,
      actor:form.get("actor"),reason:form.get("reason"),confirm_group:form.get("confirm_group")==="on"});
    $("#review").close();decision=null;await route();
  } catch(err) {message.textContent=err.message || String(err);message.hidden=false;}
  finally {reviewSubmitting=false;submit.disabled=false;}
});
window.addEventListener("hashchange",()=>{if(!loginVisible)route();});
startAuth();
