function settlementSubmission(mapping) {
  const actor=identityInput({required:true,maxlength:100,placeholder:"Your name"});
  const reason=el("textarea",{required:true,maxlength:2000,rows:3,placeholder:"Evidence reference and reason"});
  let key=crypto.randomUUID();
  const submit=el("button",{type:"submit",class:"primary"},"Submit for independent review");
  const feedback=el("div");
  const form=el("form",{onSubmit:act(async e=>{
    e.preventDefault();
    submit.disabled=true;
    try {
      const saved=await post("/settlement-reviews",{actor:actor.value,reason:reason.value,request_key:key,mapping});
      go("#settlement-review/"+saved.id);
    } finally {submit.disabled=false;}
  },feedback)},el("h2",{},"Submit balanced links"),el("label",{},"Your name",actor),
    el("label",{},"Reason and evidence reference",reason),submit,feedback);
  return panel(form);
}

function settlementDecisionForm(r) {
  const actor=identityInput({required:true,maxlength:100,placeholder:"Your name"});
  const reason=el("textarea",{required:true,maxlength:2000,rows:3,placeholder:"Review reason and evidence reference"});
  const feedback=el("div");
  const actions=r.state==="pending"?["approve","reject"]:r.state==="approved"?["revoke"]:[];
  if(!actions.length || !can(["reviewer","admin"]))return null;
  const buttons=actions.map(action=>button(action[0].toUpperCase()+action.slice(1),act(async()=>{
    if(!actor.reportValidity() || !reason.reportValidity())return;
    if(!window.confirm("Confirm "+action+" for settlement review #"+r.id+"?"))return;
    await post("/settlement-reviews/"+r.id+"/decision",{actor:actor.value,reason:reason.value,version:r.version,action});
    await route();
  },feedback),action==="approve"?"primary":"secondary"));
  return panel(el("h2",{},"Review decision"),el("label",{},"Your name",actor),
    el("label",{},"Reason and evidence reference",reason),el("div",{class:"actions"},buttons),feedback);
}

async function settlementReviewDetail(id) {
  const r=await api("/settlement-reviews/"+id);
  return [heading("Settlement review #"+r.id,"Explicit link review register."),
    panel(el("p",{},"State · "+r.state+" · Version "+r.version),
      el("p",{},"Proposed by "+r.proposer),el("p",{},"Reason · "+r.reason),
      el("p",{},"Batches · Processor #"+r.mapping.processor_batch+" · Bank #"+r.mapping.bank_batch),
      el("p",{},"Linked total · "+r.validation.linked_total+" "+r.mapping.currency),
      table(["Processor","Bank","Amount"],r.mapping.links.map(l=>[l.processor_id,l.bank_id,l.amount])),
      link("All settlement reviews","#settlement-reviews","button")),
    panel(el("h2",{},"Review history"),table(["Event","Actor","Time","Reason"],
      r.history.map(e=>[e.event,e.actor,when(e.created),e.detail.reason||"—"]))),
    settlementDecisionForm(r)];
}

async function settlementReviewList(query) {
  const p=new URLSearchParams(query);
  const offset=Math.max(0,Math.floor(Number(p.get("offset"))||0));
  const [rows,overlaps]=await Promise.all([api("/settlement-reviews?limit=50&offset="+offset),
    api("/settlement-reviews/overlaps?limit=50")]);
  return [heading("Settlement reviews","Stored proposals and independent review decisions."),
    panel(table(["Review","State","Proposer","Total"],rows.map(r=>[
      link("#"+r.id,"#settlement-review/"+r.id),r.state,r.proposer,r.linked_total+" "+r.currency])),
      el("div",{class:"pager"},button("Previous",()=>go("#settlement-reviews?offset="+Math.max(0,offset-50)),"secondary",{disabled:!offset}),
        button("Next",()=>go("#settlement-reviews?offset="+(offset+50)),"secondary",{disabled:rows.length<50})),
      link("Validate new links","#settlement-links","button")),
    panel(el("h2",{},"Historical overlaps"),overlaps.length ?
      el("div",{},el("p",{class:"notice"},"Previously approved records overlap across workflows. Review and revoke the register approval where appropriate."),
        table(["Kind","Source ID","Review","Run result"],overlaps.map(o=>[
          o.kind,o.external_id,link("#"+o.review_id,"#settlement-review/"+o.review_id),"#"+o.result_id]))) :
      el("p",{class:"muted"},"No overlapping approved source IDs found."))];
}
