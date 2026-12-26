"use strict";
const caseStates=["open","investigating","awaiting_approval","resolved"];
const caseLabel=s=>({open:"Open",investigating:"Investigating",awaiting_approval:"Awaiting approval",resolved:"Resolved"}[s]||s);
const caseMetricTone={open:"warning",investigating:"info",awaiting_approval:"warning",resolved:"success"};

async function caseQueue(runId="") {
  const state=select([["","All states"],...caseStates.map(s=>[s,caseLabel(s)])],"",()=>load(0));
  state.setAttribute("aria-label","Case state");
  const search=el("input",{placeholder:"Search reference, outcome or reason","aria-label":"Search exceptions"});
  const area=el("div"), cards=el("div",{class:"metrics"});
  let serial=0;
  async function load(offset) {
    const v=++serial, p=new URLSearchParams({offset:String(offset),limit:"50",state:state.value,q:search.value});
    if(/^\d+$/.test(runId))p.set("run_id",runId);
    const data=await api("/cases?"+p);
    if(v!==serial)return;
    cards.replaceChildren(...caseStates.map(s=>el("div",{class:"metric metric-"+caseMetricTone[s]},
      el("span",{},caseLabel(s)),el("strong",{},fmt(data.counts[s])))));
    area.replaceChildren(table(["Case","Run","Reference","Outcome","State","Investigator"],data.rows.map(r=>[
      link("#"+r.id,"#case/"+r.id),link("#"+r.run_id,"#run/"+r.run_id),
      r.scope+" · "+r.work_key,r.outcome,badge(r.state),r.assignee||"Unassigned"
    ])),el("div",{class:"pager"},
      button("Previous",act(()=>load(Math.max(0,offset-50))),"secondary",{disabled:!offset}),
      el("span",{},data.total ? fmt(offset+1)+"–"+fmt(Math.min(offset+50,data.total))+" of "+fmt(data.total) : "No cases"),
      button("Next",act(()=>load(offset+50)),"secondary",{disabled:offset+50>=data.total})));
  }
  const toolbar=el("form",{class:"toolbar",onSubmit:act(async e=>{e.preventDefault();await load(0);})},
    state,search,el("button",{type:"submit",class:"secondary"},"Search"));
  await load(0);
  return [heading("Exception workspace",runId ? "Investigations for run #"+runId+"." :
    "Investigate discrepancies and track their resolution."),
    runId ? el("div",{class:"actions"},link("All exceptions","#exceptions","button")) : null,
    cards,panel(toolbar,area)];
}

async function caseDetail(id) {
  const data=await api("/cases/"+id), c=data.case, r=data.result, evidence=r.evidence;
  const actor=identityInput({value:c.assignee||"",placeholder:"Your name","aria-label":"Your name",maxlength:100});
  const reason=el("textarea",{placeholder:"Reason and supporting evidence reference","aria-label":"Reason and evidence",rows:3,maxlength:2000});
  const detailError=el("div",{"aria-live":"polite"});
  function requireDetails() {
    detailError.replaceChildren();
    const missing=!actor.value.trim()?actor:!reason.value.trim()?reason:null;
    if(missing) {
      detailError.append(el("p",{class:"notice error",role:"alert"},
        missing===actor?"Enter your name.":"Enter a reason and supporting evidence reference."));
      missing.focus();
      throw Error("Complete the required name and reason fields.");
    }
  }
  for(const input of [actor,reason])input.addEventListener("input",()=>detailError.replaceChildren());
  const base=()=>({actor:actor.value.trim(),reason:reason.value.trim(),version:c.version});
  async function send(action,extra={}) {
    requireDetails();
    const response=await post("/cases/"+id+"/"+action,{...base(),...extra});
    await route();
    if(response.related_review?.length) content.prepend(el("div",{class:"notice"},
      "Related cases still require review. ",response.related_review.map(x=>link("#"+x+" ","#case/"+x))));
  }
  function evidenceCard(record) {
    return el("details",{class:"result-detail"},el("summary",{},
      record.kind+" · "+(record.data.record_id||"row "+record.source_row)+" · source #"+record.id),
      el("pre",{class:"detail"},pretty(record.data)),
      record.invalid ? el("p",{class:"notice error"},record.invalid) : null);
  }
  const original=panel(el("h2",{},"Original evidence"),
    el("p",{class:"muted"},"Source rows remain unchanged."),
    ...(evidence.issues||[]).map(x=>el("p",{class:"notice"},x)),
    ...(evidence.records||[]).map(evidenceCard));
  const controls=el("div",{class:"fields"},el("label",{},"Your name",actor),
    el("label",{},"Reason and evidence reference (required)",reason));
  const actions=el("div",{class:"actions"});
  const actionPanel=panel(el("h2",{},"Case actions"),controls,detailError,actions);
  let proposalPanel=null;
  if(c.state==="open") {
    actions.append(button("Start investigation",act(()=>send("start")),"primary"));
  } else if(c.state==="investigating") {
    const assignee=el("input",{placeholder:"New investigator","aria-label":"New investigator",maxlength:100});
    actions.append(button("Assign",act(()=>send("assign",{assignee:assignee.value})),"secondary"),assignee);
    const parent=el("input",{type:"number",min:1,placeholder:"Approved case ID","aria-label":"Approved case ID"});
    actions.append(button("Link to approved case",act(()=>send("link",{parent_id:Number(parent.value)})),"secondary"),parent);
    const selected=new Map(), edits=[], excluded=new Set(), removed=new Map(), drafts=new Map(), undoStack=[];
    const originals=evidence.records||[];
    for(const rec of originals)selected.set(rec.id,{...rec,original:true});
    let lastScope=r.scope;
    const scope=select([["ORDER","Order"],["SETTLEMENT","Settlement"]],r.scope,()=>{
      saveUndo(lastScope);
      lastScope=scope.value;edits.length=0;excluded.clear();removed.clear();drafts.clear();selected.clear();
      for(const rec of originals)selected.set(rec.id,{...rec,original:true});
      feedback.replaceChildren();draw();
    });
    scope.setAttribute("aria-label","Target scope");
    const key=el("input",{value:r.work_key,placeholder:"Matched order or settlement reference",
      "aria-label":"Target reference",maxlength:512});
    const editArea=el("div"), removedArea=el("div"), found=el("div"), feedback=el("div",{"aria-live":"polite"});
    const browseArea=el("div"), browseButtons=new Map();
    const undoButton=button("Undo last draft change",()=>undo(), "secondary");
    function saveUndo(previousScope=scope.value) {
      undoStack.push({selected:new Map(selected),edits:edits.map(e=>({...e})),excluded:new Set(excluded),
        removed:new Map(removed),drafts:new Map(drafts),scope:previousScope,key:key.value});
      if(undoStack.length>30)undoStack.shift();
    }
    function replaceMap(target,source){target.clear();for(const [k,v] of source)target.set(k,v);}
    function undo() {
      const state=undoStack.pop();if(!state)return;
      replaceMap(selected,state.selected);edits.splice(0,edits.length,...state.edits);
      excluded.clear();for(const id of state.excluded)excluded.add(id);
      replaceMap(removed,state.removed);replaceMap(drafts,state.drafts);
      scope.value=state.scope;lastScope=state.scope;key.value=state.key;
      draw();feedback.replaceChildren(el("p",{class:"notice"},"Draft change undone."));
    }
    function refreshBrowseButtons() {
      for(const [id,b] of browseButtons) {
        b.disabled=selected.has(id);
        b.textContent=selected.has(id)?"In draft":removed.has(id)?"Restore source":"Add source";
      }
    }
    function restoreSource(id) {
      const saved=removed.get(id);if(!saved)return;
      saveUndo();selected.set(id,saved.record);
      edits.push(...saved.edits);if(saved.draft)drafts.set(id,saved.draft);
      removed.delete(id);draw();
    }
    function draw() {
      editArea.replaceChildren(...Array.from(selected.values()).map(rec=>{
        const fields=data.allowed_edits[scope.value]?.[rec.kind]||[];
        const previous=drafts.get(rec.id);
        const initial=previous&&fields.includes(previous.field)?previous.field:fields[0]||"";
        const field=select(fields.map(f=>[f,f]),initial,()=>{
          value.value=rec.data[field.value]||"";
          drafts.set(rec.id,{field:field.value,value:value.value});
        });
        field.setAttribute("aria-label","Field to correct");
        const value=el("input",{value:previous&&previous.field===initial?previous.value:rec.data[initial]||"",
          placeholder:"Corrected value","aria-label":"Corrected value"});
        value.addEventListener("input",()=>drafts.set(rec.id,{field:field.value,value:value.value}));
        const changes=edits.filter(e=>e.source_row_id===rec.id);
        const box=el("div",{class:"result-detail"},el("strong",{},rec.kind+" · "+
          (rec.data.record_id||"row "+rec.source_row)+" · source #"+rec.id),
          el("p",{class:"muted"},[rec.data.reference,rec.data.settlement_reference,
            rec.data.amount,rec.data.currency].filter(Boolean).join(" · ")),
          fields.length ? el("div",{class:"toolbar"},field,value,button("Add correction",()=>{
            if(!value.value.trim())return;
            saveUndo();const old=edits.findIndex(e=>e.source_row_id===rec.id&&e.field===field.value);
            const edit={source_row_id:rec.id,field:field.value,value:value.value};
            if(old>=0)edits[old]=edit;else edits.push(edit);
            excluded.delete(rec.id);draw();
          })) : el("p",{class:"muted"},"No editable fields for this source in this scope."));
        for(const e of changes)box.append(el("div",{class:"actions"},
          el("span",{},e.field+" → "+e.value),button("Remove correction",()=>{
            saveUndo();edits.splice(edits.indexOf(e),1);draw();},"secondary")));
        if(rec.original) {
          const same=Array.from(selected.values()).some(other=>other.id!==rec.id&&!excluded.has(other.id)&&
            other.kind===rec.kind&&other.data.record_id&&other.data.record_id===rec.data.record_id);
          const ex=el("input",{type:"checkbox"});ex.checked=excluded.has(rec.id);
          ex.disabled=!same&&!ex.checked;
          ex.addEventListener("change",()=>{
            saveUndo();
            if(ex.checked){excluded.add(rec.id);
              for(let i=edits.length-1;i>=0;i--)if(edits[i].source_row_id===rec.id)edits.splice(i,1);
            }else excluded.delete(rec.id);
            draw();
          });
          box.append(el("label",{class:"check"},ex,"Exclude duplicate of a retained source ID"));
          if(!same&&!excluded.has(rec.id))box.append(el("p",{class:"muted"},
            "Add a retained source with the same kind and ID before excluding this row."));
          if(excluded.has(rec.id))box.append(button("Restore excluded source",()=>{
            saveUndo();excluded.delete(rec.id);draw();},"secondary"));
        } else box.append(button("Remove source",()=>{
          saveUndo();removed.set(rec.id,{record:rec,edits:changes.map(e=>({...e})),draft:drafts.get(rec.id)});
          selected.delete(rec.id);drafts.delete(rec.id);
          for(let i=edits.length-1;i>=0;i--)if(edits[i].source_row_id===rec.id)edits.splice(i,1);
          draw();
        },"secondary"));
        return box;
      }));
      removedArea.replaceChildren(...Array.from(removed.entries()).map(([id,saved])=>
        el("div",{class:"actions"},el("span",{},"Removed · "+(saved.record.data.record_id||id)),
          button("Restore source",()=>restoreSource(id),"secondary"))));
      undoButton.disabled=!undoStack.length;refreshBrowseButtons();
    }
    function addSource(row) {
      if(selected.has(row.id))return;
      if(removed.has(row.id)){restoreSource(row.id);return;}
      saveUndo();selected.set(row.id,{...row,source_row:row.row_number});draw();
      feedback.replaceChildren(el("p",{class:"notice"},"Source added to the draft. Inspect its fields before correcting it."));
    }
    async function similarSources() {
      if(scope.value!==r.scope)throw Error("Similarity search uses the original case scope. Select "+r.scope+" first.");
      found.replaceChildren(el("p",{class:"muted"},"Searching this run for similar source rows…"));
      try {
        const data=await api("/cases/"+id+"/suggestions?limit=20");
        found.replaceChildren(el("p",{class:"muted"},data.notice),
          ...data.rows.map(row=>el("div",{class:"result-detail"},
            el("strong",{},row.kind+" · "+(row.data.record_id||"row "+row.row_number)),
            el("p",{},"Shared with "+row.compared_to+": "+row.shared.join(", ")),
            el("p",{class:"muted"},"Differences: "+(row.differences.join(", ")||"none in compared fields")),
            el("details",{},el("summary",{},"Inspect source fields"),el("pre",{class:"detail"},pretty(row.data))),
            row.invalid ? el("p",{class:"notice error"},"Source needs correction: "+row.invalid) :
              button("Add to draft",()=>addSource(row),"secondary"))));
        if(!data.rows.length)found.append(el("p",{class:"notice"},
          "No corroborated candidates found. Browse all sources below to inspect the run."));
      } catch(e) {found.replaceChildren();throw e;}
    }
    const find=el("input",{placeholder:"ID, reference, amount, currency or date","aria-label":"Find source"});
    const kind=select([["","All source types"],["internal","Internal"],["processor","Processor"],["bank","Bank"]],"",()=>{});
    kind.setAttribute("aria-label","Source type");
    let currentQuery="",currentKind="",browseSerial=0;
    async function browse(offset,query=currentQuery,type=currentKind) {
      const serial=++browseSerial;
      const p=new URLSearchParams({offset:String(offset),limit:"30",q:query,kind:type});
      const page=await api("/cases/"+id+"/source-browser?"+p);
      if(serial!==browseSerial)return;
      currentQuery=query;currentKind=type;browseButtons.clear();
      const list=el("div",{class:"source-list"});
      for(const row of page.rows) {
        const b=button("Add source",()=>addSource(row),"secondary");browseButtons.set(row.id,b);
        list.append(el("div",{class:"result-detail"},
          el("div",{class:"actions"},el("strong",{},row.kind+" · "+(row.data.record_id||"row "+row.row_number)),b),
          el("p",{class:"muted"},[row.data.reference,row.data.settlement_reference,row.data.amount,
            row.data.currency,row.data.timestamp].filter(Boolean).join(" · ")),
          row.invalid ? el("p",{class:"notice error"},row.invalid) : null,
          el("details",{},el("summary",{},"Inspect fields"),el("pre",{class:"detail"},pretty(row.data)))));
      }
      browseArea.replaceChildren(list,el("div",{class:"pager"},
        button("Previous sources",act(()=>browse(Math.max(0,offset-30)),feedback),"secondary",{disabled:offset===0}),
        el("span",{},page.total?fmt(offset+1)+"–"+fmt(Math.min(offset+30,page.total))+" of "+fmt(page.total):"No sources"),
        button("Next sources",act(()=>browse(offset+30),feedback),"secondary",{disabled:offset+30>=page.total})));
      refreshBrowseButtons();
    }
    const browseForm=el("form",{class:"toolbar",onSubmit:act(async e=>{
      e.preventDefault();await browse(0,find.value,kind.value);
    },feedback)},find,kind,el("button",{type:"submit",class:"secondary"},"Find source"),
      button("Browse all sources",act(async()=>{
        find.value="";kind.value="";await browse(0,"","");
      },feedback),"secondary"),button("Find similar sources",act(similarSources,feedback),"secondary"));
    draw();
    const restricted=(evidence.records||[]).filter(rec=>rec.invalid &&
      (rec.invalid_code==="SOURCE_ROW_INVALID_TIMESTAMP" || /timestamp/i.test(rec.invalid)));
    const timestampNotice=restricted.some(rec=>!(data.allowed_edits[r.scope]?.[rec.kind]||[]).includes("timestamp"))
      ? el("p",{class:"notice"},"This case contains an invalid timestamp that cannot be edited in this scope. Obtain a corrected source file and create a new run.") : null;
    proposalPanel=panel(el("h2",{},"Propose a validated resolution"),timestampNotice,
      el("p",{class:"muted"},"Correct evidence or link a source by changing its reference. Only duplicate source IDs may be excluded."),
      controls,detailError,
      el("div",{class:"fields"},el("label",{},"Target scope",scope),el("label",{},"Target reference",key)),
      el("h3",{},"Source browser"),browseForm,browseArea,found,
      el("div",{class:"panel-head"},el("h3",{},"Draft sources"),undoButton),editArea,removedArea,
      el("div",{class:"actions"},button("Check proposed resolution",act(async()=>{
        feedback.replaceChildren();requireDetails();
        const result=await post("/cases/"+id+"/validate",{...base(),target_scope:scope.value,
          target_key:key.value,edits,exclude_ids:[...excluded]});
        feedback.append(el("p",{class:"notice"},"Draft currently validates as "+result.outcome+
          " · "+result.reason_code+". Submission checks it again."));
      },feedback),"secondary"),button("Validate and submit for approval",act(async()=>{
        feedback.replaceChildren();requireDetails();
        await send("propose",{target_scope:scope.value,target_key:key.value,edits,exclude_ids:[...excluded]});
      },feedback),"primary")),feedback);
  } else if(c.state==="awaiting_approval") {
    proposalPanel=panel(el("h2",{},"Proposed resolution"),
      el("p",{},"Proposed by "+c.proposer+" · "+c.validation.outcome),
      el("details",{},el("summary",{},"Corrections and validation"),el("pre",{class:"detail"},
        pretty({proposal:c.proposal,validation:c.validation}))));
    actions.append(button("Approve resolution",act(()=>send("approve")),"primary"),
      button("Return for investigation",act(()=>send("return")),"secondary"));
    const parent=el("input",{type:"number",min:1,placeholder:"Approved case ID","aria-label":"Approved case ID"});
    actions.append(button("Link to approved case",act(()=>send("link",{parent_id:Number(parent.value)})),"secondary"),parent);
  } else if(c.state==="resolved") {
    proposalPanel=panel(el("h2",{},"Resolution"),
      el("p",{},"Validated outcome · "+(c.validation?.outcome||"")),
      el("details",{},el("summary",{},"Approved evidence"),el("pre",{class:"detail"},pretty(c.validation))));
    if(c.linked_to) actionPanel.append(link("Open parent resolution #"+c.linked_to,"#case/"+c.linked_to,"button"));
    else actions.append(button("Reopen case",act(()=>send("reopen")),"secondary danger"));
    actionPanel.append(el("p",{class:"notice"},"Reopening releases this case’s local allocations. No external ledger is changed."));
  }
  const history=panel(el("h2",{},"Investigation history"),data.events.length ?
    table(["Event","Actor","Time","Reason"],data.events.map(e=>[
      e.event,e.actor,when(e.created),e.detail.reason||""
    ])) : el("p",{class:"muted"},"No actions recorded yet."));
  return [heading("Exception #"+id,r.scope+" · "+r.work_key+" · "+r.outcome),
    el("div",{class:"actions"},badge(c.state),link("Back to exceptions","#exceptions?run="+r.run_id,"button"),
      link("View run","#run/"+r.run_id,"button")),
    original,proposalPanel,actionPanel,history];
}
