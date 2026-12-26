async function settlementLinksView() {
  const batches=await allBatches();
  function batchSelect(kind) {
    return select([["","Select "+kind+" batch"],...batches.filter(b=>b.kind===kind).map(b=>
      [String(b.id),"#"+b.id+" "+b.filename])],"");
  }
  const processor=batchSelect("processor"), bank=batchSelect("bank");
  const currency=el("input",{value:"USD",required:true,pattern:"[A-Z]{3}",maxlength:3});
  currency.addEventListener("input",()=>{currency.value=currency.value.toUpperCase();});
  const units=el("input",{type:"number",min:0,max:3,step:1,required:true,value:"2"});
  const links=el("textarea",{rows:8,required:true},JSON.stringify([
    {processor_id:"P1",bank_id:"B1",amount:"60.00"},
    {processor_id:"P1",bank_id:"B2",amount:"40.00"},
    {processor_id:"P2",bank_id:"B2",amount:"25.00"}
  ],null,2));
  const reference=el("input",{maxlength:255,placeholder:"Exact settlement reference"});
  const pairs=el("textarea",{rows:3,placeholder:'Optional JSON pairs, for example [{"processor_id":"P1","bank_id":"B1"}]'});
  const suggestions=el("div");
  const result=el("div"), proposal=el("div");
  let revision=0;
  const clearProposal=()=>{revision++;proposal.replaceChildren();result.replaceChildren();};
  for(const field of [processor,bank,currency,units,links]) field.addEventListener("input",clearProposal);
  for(const field of [processor,bank,currency,units,reference,pairs]) field.addEventListener("input",()=>{
    revision++; suggestions.replaceChildren();
  });
  const suggestButton=button("Suggest allocation",act(async()=>{
    suggestions.replaceChildren();
    if(!processor.value || !bank.value || !reference.value.trim() || !currency.checkValidity() || !units.checkValidity())
      throw Error("Select both batches and enter a valid reference, currency and precision.");
    let allowed=null;
    if(pairs.value.trim()) {
      try {allowed=JSON.parse(pairs.value);} catch {throw Error("Allowed pairs must be valid JSON.");}
    }
    const current=revision;
    suggestButton.disabled=true;
    try {
      const data=await post("/settlement-links/suggest",{processor_batch:Number(processor.value),
        bank_batch:Number(bank.value),reference:reference.value.trim(),currency:currency.value.toUpperCase(),
        minor_units:Number(units.value),allowed_pairs:allowed});
      if(current!==revision)return;
      const use=data.links.length ? button("Copy draft to explicit links",()=>{
        links.value=JSON.stringify(data.links,null,2); clearProposal();
      },"secondary") : null;
      suggestions.replaceChildren(el("p",{role:"status"},"Result · "+data.status),
        el("p",{},"Processor "+data.processor_total+" · Bank "+data.bank_total+" · Matched "+data.matched_total+" "+data.currency),
        el("p",{class:"notice"},data.notice+(data.status==="ambiguous"?" Multiple allocations are possible.":"")),
        ...(data.links.length ? [table(["Processor","Bank","Amount"],data.links.map(l=>[l.processor_id,l.bank_id,l.amount]))] : []),...(use ? [use] : []));
    } finally {suggestButton.disabled=false;}
  },suggestions),"secondary",{disabled:!can(["analyst","admin"])});
  const submit=el("button",{type:"submit",class:"primary"},"Validate links");
  const form=el("form",{onSubmit:act(async e=>{
    e.preventDefault();
    result.replaceChildren();clearProposal();
    if(!processor.value || !bank.value) throw Error("Select both source batches.");
    let parsed;
    try {parsed=JSON.parse(links.value);} catch {throw Error("Links must be valid JSON.");}
    const current=revision;
    submit.disabled=true;
    try {
      const mapping={processor_batch:Number(processor.value),
        bank_batch:Number(bank.value),currency:currency.value.toUpperCase(),minor_units:Number(units.value),links:parsed};
      const data=await post("/settlement-links/validate",mapping);
      if(current!==revision)return;
      result.replaceChildren(el("p",{role:"status"},data.balanced?"Selected links balance":"Selected links do not balance"),
        el("p",{},"Linked total · "+data.linked_total+" "+data.currency),
        table(["Source","ID","Linked","Expected"],data.records.map(r=>[r.kind,r.id,r.linked,r.expected??"—"])),
        ...(data.issues.length ? [table(["Source","ID","Issue"],data.issues.map(i=>[i.kind,i.id,i.reason]))] : []));
      if(data.balanced && can(["analyst","admin"])) proposal.replaceChildren(settlementSubmission(mapping));
    } finally {submit.disabled=false;}
  },result)},el("div",{class:"fields"},el("label",{},"Processor batch",processor),
    el("label",{},"Bank batch",bank),el("label",{},"Currency",currency),el("label",{},"Decimal places",units)),
    el("details",{},el("summary",{},"Suggest links for a settlement reference"),
      el("p",{class:"muted"},"Checks up to 40 records per batch. Optional allowed pairs restrict the search."),
      el("label",{},"Settlement reference",reference),el("label",{},"Allowed pairs (JSON, optional)",pairs),
      suggestButton,suggestions),
    el("label",{},"Explicit links (JSON)",links),el("div",{class:"actions"},submit),result);
  return [heading("Settlement links","Validate explicit processor-to-bank allocations for selected records."),
    panel(el("p",{class:"notice"},"This preview checks the supplied links and amounts for referenced records only. It does not approve or store allocations. Replace the example IDs with IDs from your batches."),form),proposal,
    link("Settlement reviews","#settlement-reviews","button")];
}
