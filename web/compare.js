async function comparisonView(query="") {
  const initial=new URLSearchParams(query);
  const left=el("input",{type:"number",min:1,required:true,value:initial.get("left")||""});
  const right=el("input",{type:"number",min:1,required:true,value:initial.get("right")||""});
  const scope=select([["","All scopes"],["ORDER","Orders"],["SETTLEMENT","Settlements"]],"");
  const changed=el("input",{type:"checkbox",checked:true});
  const area=el("div");
  const submit=el("button",{type:"submit",class:"primary"},"Compare runs");
  let generation=0, settings=null;
  function describe(r) {
    if(!r)return "No result";
    return el("div",{},el("strong",{},r.outcome),el("div",{class:"muted"},r.reason_code),
      el("div",{},(r.currency||"—")+" · Expected "+(r.expected??"—")+
        " · Received "+(r.received??"—")+" · Difference "+(r.difference??"—")),
      el("small",{},"Review status · "+r.status+(r.group_review_required?" · Group review required":"")));
  }
  function impactPanel(impact) {
    const labels=["added","removed","newly_matched","no_longer_matched","still_matched","still_unmatched"];
    return panel(el("h2",{},"Policy impact"),
      el("p",{class:"muted"},"Counts cover all results in the selected scope, from left run to right run. Matched outcomes include matches requiring manual review."),
      table(["Scope","Total","Added","Removed","Newly matched","No longer matched","Still matched","Still unmatched"],
        impact.scopes.map(s=>[s.scope,fmt(s.total),...labels.map(k=>fmt(s[k]))])),
      el("details",{},el("summary",{},"Outcome transitions"),
        table(["Scope","From","To","Count"],impact.outcome_transitions.map(t=>
          [t.scope,t.from||"No result",t.to||"No result",fmt(t.count)]))));
  }
  function gatePanel(config) {
    const loss=el("input",{type:"number",min:0,step:1,required:true,value:"0"});
    const removed=el("input",{type:"number",min:0,step:1,required:true,value:"0"});
    const result=el("div");
    const check=el("button",{type:"submit",class:"secondary"},"Evaluate limits");
    const form=el("form",{onSubmit:act(async e=>{
      e.preventDefault();
      check.disabled=true;
      result.replaceChildren();
      try {
        const params=new URLSearchParams({left:config.left,right:config.right,scope:config.scope,
          max_no_longer_matched:loss.value,max_removed:removed.value});
        const data=await api("/run-comparisons/gate?"+params);
        result.replaceChildren(el("p",{role:"status"},data.empty?"No results to evaluate":
          data.passed?"Limits passed":"Limits failed"),
          table(["Scope","Metric","Actual","Limit","Result"],data.checks.map(c=>
            [c.scope,c.metric,fmt(c.actual),fmt(c.limit),c.passed?"Pass":"Fail"])));
      } finally {check.disabled=false;}
    },result)},el("div",{class:"fields"},el("label",{},"Maximum no longer matched per scope",loss),
      el("label",{},"Maximum removed per scope",removed)),el("div",{class:"actions"},check),result);
    return panel(el("h2",{},"Policy release check"),
      el("p",{class:"muted"},"Evaluate these limits against the displayed comparison. Passing does not approve results or assess other risks."),form);
  }
  async function load(offset, config) {
    const current=++generation;
    submit.disabled=true;
    try {
      const params=new URLSearchParams({...config,offset:String(offset),limit:"50"});
      const data=await api("/run-comparisons?"+params);
      if(current!==generation)return;
      settings=config;
      area.replaceChildren(
        panel(el("h2",{},"Comparison summary"),
          el("p",{},"Run #"+data.left.id+" · "+data.left.policy+" → Run #"+data.right.id+" · "+data.right.policy),
          el("details",{},el("summary",{},"Policy settings"),el("pre",{class:"detail"},pretty([data.left,data.right]))),
          el("div",{class:"metrics"},["changed","added","removed","unchanged"].map(k=>
            el("div",{class:"metric"},el("span",{},k),el("strong",{},fmt(data.counts[k])))))),
        impactPanel(data.impact),
        gatePanel(config),
        panel(el("div",{class:"panel-head"},el("h2",{},"Result differences"),
          link("Export CSV","/api/run-comparisons/export?"+new URLSearchParams(config),"button")),
          table(["Scope","Key","Change","Left","Right"],data.rows.map(r=>
            [r.scope,r.work_key,r.change,describe(r.left),describe(r.right)])),
          el("div",{class:"pager"},
            button("Previous",act(()=>load(Math.max(0,offset-50),settings),area),"secondary",{disabled:!offset}),
            el("span",{},data.total ? fmt(offset+1)+"–"+fmt(Math.min(offset+50,data.total))+" of "+fmt(data.total) : "No results"),
            button("Next",act(()=>load(offset+50,settings),area),"secondary",{disabled:offset+50>=data.total}))));
    } finally {if(current===generation)submit.disabled=false;}
  }
  const form=el("form",{onSubmit:act(async e=>{
    e.preventDefault();
    area.replaceChildren();
    await load(0,{left:left.value,right:right.value,scope:scope.value,changed_only:String(changed.checked)});
  },area)},el("div",{class:"fields"},el("label",{},"Left run ID",left),
    el("label",{},"Right run ID",right),el("label",{},"Scope",scope)),
    el("label",{class:"check"},changed,"Show differences only"),el("div",{class:"actions"},submit));
  return [heading("Compare runs","Compare completed runs using the same three source batches."),
    panel(form),area];
}
