"use strict";
const autoLabels={
  eligible:"Eligible",approved_verified:"Approved verified match",
  exception_requires_review:"Exception requires investigation",
  already_reviewed:"Already reviewed",policy_not_configured:"Policy not configured",
  outcome_not_allowlisted:"Outcome requires review",unresolved_issues:"Unresolved issues",
  nonzero_difference:"Nonzero difference",missing_difference:"Missing difference",
  invalid_allocation_evidence:"Invalid evidence",duplicate_source_in_result:"Duplicate source",
  competing_match_in_run:"Competing matches",source_already_allocated:"Source already allocated",
  source_evidence_changed:"Source evidence changed",not_in_plan:"Not in approval plan"
};
const autoLabel=k=>autoLabels[k]||k.replaceAll("_"," ");
async function autoPanel(id) {
  const job=await api("/runs/"+id+"/auto-approval");
  const body=el("div");
  const box=panel(el("h2",{},"Automatic approval"),
    el("p",{class:"muted"},"Only exact, verified matches can be approved. Exceptions stay in the investigation queue."),body);
  if(job) {
    body.append(el("div",{class:"metrics"},
      [["Processed",job.processed],["Approved",job.approved],["Skipped",job.skipped],["Attempts",job.attempts]]
        .map(([k,v])=>el("div",{class:"metric"+(k==="Approved"?" metric-success":"")},el("span",{},k),el("strong",{},fmt(v))))),
      el("p",{},"Job #"+job.id+" · "+job.status+" · "+job.policy_version+" · requested by "+job.requested_by));
    if(job.error)body.append(el("p",{class:"notice error"},job.error));
    if(job.status==="failed")body.append(button("Retry approval job",act(async()=>{
      await post("/auto-approval-jobs/"+job.id+"/retry",{});await route();
    }),"primary"));
    if(["queued","running","waiting"].includes(job.status))timer=setTimeout(()=>route(),2500);
    if(job.skipped) {
      const details=el("details",{},el("summary",{},"Inspect skipped results")), area=el("div");
      let loaded=false;
      async function load(offset) {
        const page=await api("/auto-approval-jobs/"+job.id+"/items?status=skipped&offset="+offset);
        area.replaceChildren(table(["Result","Scope","Reference","Reason"],page.rows.map(r=>[
          "#"+r.result_id,r.scope,r.work_key,autoLabel(r.reason)
        ])),el("div",{class:"pager"},button("Previous",act(()=>load(Math.max(0,offset-50))),"secondary",{disabled:!offset}),
          el("span",{},page.total ? fmt(offset+1)+"–"+fmt(Math.min(offset+50,page.total))+" of "+fmt(page.total) : "No skipped results"),
          button("Next",act(()=>load(offset+50)),"secondary",{disabled:offset+50>=page.total})));
      }
      details.addEventListener("toggle",act(async()=>{if(details.open&&!loaded){await load(0);loaded=true;}}));
      details.append(area);body.append(details);
    }
  }
  const preview=el("div");
  const actor=identityInput({placeholder:"Operator name","aria-label":"Approving operator",maxlength:100});
  const reason=el("textarea",{placeholder:"Reason for automatic approval","aria-label":"Approval reason",rows:2,maxlength:2000});
  const confirm=el("input",{type:"checkbox","aria-label":"Confirm automatic approval"});
  async function showPreview() {
    const p=await api("/runs/"+id+"/auto-approval/preview");
    preview.replaceChildren(el("p",{class:"muted"},"Preview is advisory. Allocation checks run again during approval."),
      table(["Decision","Count"],Object.entries(p.counts).map(([k,v])=>[autoLabel(k),fmt(v)])));
    if(!p.policy_supported) {
      preview.append(el("p",{class:"notice"},"This run has no compatible approval policy or rules version. Create a new run with a configured policy."));
      return;
    }
    if(job) {
      preview.append(el("p",{class:"muted"},"This is the current eligibility check. An approval job already exists for this run. Its recorded results are shown above."));
      return;
    }
    preview.append(el("div",{class:"fields"},el("label",{},"Operator",actor),el("label",{},"Reason",reason)),
      el("label",{class:"check"},confirm,"I authorize automatic approval of eligible matches in this run."),
      el("div",{class:"actions"},button("Start automatic approval",act(async()=>{
        if(!confirm.checked||!actor.value.trim()||!reason.value.trim())throw Error("Name, reason and confirmation are required.");
        await post("/runs/"+id+"/auto-approval",{actor:actor.value,reason:reason.value,confirm:true});
        await route();
      },preview),"primary")));
  }
  body.append(button("Preview automatic approval",act(showPreview,body),"secondary"),preview);
  return box;
}
