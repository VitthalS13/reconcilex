"use strict";
let authUser=null, authMode="required", csrfToken=null, loginVisible=false;
function can(roles) {return authMode==="disabled" || !!authUser && roles.includes(authUser.role);}
function identityInput(attrs={}) {
  return el("input",{...attrs,...(authUser?{value:authUser.username,readonly:true}:{})});
}
function setIdentity(data) {
  authMode=data.mode; authUser=data.user||null; csrfToken=data.csrf||null;
  loginVisible=false; document.body.classList.remove("signed-out");
  const status=$("#auth-status");
  status.replaceChildren();
  if(authUser) status.append(el("span",{class:"badge neutral"},authUser.username+" · "+authUser.role),
    button("Sign out",async()=>{
      try {await api("/auth/logout",{method:"POST"}); authUser=null;csrfToken=null;showLogin();}
      catch(e){error(e);}
    }));
  $(".side-note").replaceChildren(authMode==="disabled"?"Development bypass":"Local workspace",
    el("small",{},authMode==="disabled"?"Authentication disabled":"Authenticated access"));
}
function showLogin() {
  loginVisible=true; authUser=null; csrfToken=null; routeVersion++;
  if(timer)clearTimeout(timer);
  document.body.classList.add("signed-out");
  $("#auth-status").replaceChildren();
  const name=el("input",{name:"username",autocomplete:"username",required:true,maxlength:64});
  const password=el("input",{name:"password",type:"password",autocomplete:"current-password",required:true,maxlength:128});
  const feedback=el("div",{"aria-live":"polite"});
  const submit=el("button",{type:"submit",class:"primary"},"Sign in");
  const form=el("form",{class:"login-form",onSubmit:async e=>{
    e.preventDefault();submit.disabled=true;feedback.replaceChildren();
    try {
      const res=await fetch("/api/auth/login",{method:"POST",headers:{"Content-Type":"application/json","X-ReconcileX-Client":"studio"},
        body:JSON.stringify({username:name.value,password:password.value})});
      const data=await res.json();password.value="";
      if(!res.ok)throw Error(data.detail||"Sign-in failed.");
      setIdentity(data);await route();
    } catch(err){feedback.replaceChildren(el("p",{class:"notice error",role:"alert"},err.message));}
    finally {submit.disabled=false;}
  }},el("h1",{},"Sign in to ReconcileX"),el("p",{class:"muted"},"Use your local workspace account."),
    el("label",{},"Username",name),el("label",{},"Password",password),feedback,submit);
  content.replaceChildren(panel(form));name.focus();
}
async function startAuth() {
  try {
    const response=await fetch("/api/auth/session",{cache:"no-store"});
    if(response.status===401){showLogin();return;}
    if(!response.ok)throw Error("Unable to check the session.");
    setIdentity(await response.json());await route();
  } catch(e){content.replaceChildren();error(e);}
}
