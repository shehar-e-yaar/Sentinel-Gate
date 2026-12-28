"use strict";
const $ = id => document.getElementById(id);
const icons = {
  camera:"M4 6h3l2-3h6l2 3h3a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2ZM16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
  history:"M3 11a9 9 0 1 1 2 7M3 4v7h6m3-4v6l4 2",
  qr:"M3 3h6v6H3zM15 3h6v6h-6zM3 15h6v6H3zM15 15h2v2h-2zM21 14v4m-2 3h2m-7 0h1",
  sound:"M3 9h4l5-4v14l-5-4H3zM16 8q4 4 0 8m3-11q7 7 0 14",
  mute:"M3 9h4l5-4v14l-5-4H3zM16 9l6 6m0-6-6 6",
  power:"M12 2v10M6 5a9 9 0 1 0 12 0",
  plus:"M12 4v16M4 12h16",
  face:"M3 8V5a2 2 0 0 1 2-2h3m8 0h3a2 2 0 0 1 2 2v3M3 16v3a2 2 0 0 0 2 2h3m8 0h3a2 2 0 0 0 2-2v-3M8 9v1m8-1v1m-7 5q3 3 6 0",
  gate:"M3 21V4h3v17H3Zm15 0V4h3v17h-3ZM6 9q6-6 12 0M6 18h12M10 7v11m4-11v11"
};
function icon(node,name){
  node.innerHTML='<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+icons[name]+'"/></svg>';
}
document.querySelectorAll("[data-icon]").forEach(i=>icon(i,i.dataset.icon));
const key=sessionStorage.getItem("gateKey");
if(!key)location.replace("/");
let page="live", mode="face", finished=false, voice=true, frameUrl="", epoch=0, lastRows="", activeRequest=0;
const clock=d=>d.toLocaleTimeString("en-GB",{hour12:false});
const dateText=t=>new Date(t*1000).toLocaleString("en-GB",{day:"numeric",month:"short",year:"numeric",hour:"2-digit",minute:"2-digit"});
function tick(){
  const now=new Date();
  $("time").textContent=clock(now);
  $("day").textContent=now.toLocaleDateString("en-GB",{weekday:"long",day:"numeric",month:"long"});
}
tick();setInterval(tick,1000);
function error(msg,id="error"){$(id).textContent=msg;$(id).hidden=!msg;}
async function api(path,body){
  const options={headers:{"X-Gate-Key":key}};
  if(body!==undefined){
    options.method="POST"; options.headers["Content-Type"]="application/json"; options.body=JSON.stringify(body);
  }
  const res=await fetch("/api/"+path,options);
  if(res.status===401){sessionStorage.removeItem("gateKey");location.replace("/");throw new Error("Sign in again.");}
  if(!res.ok){
    const msg=await res.json().catch(()=>({}));
    throw new Error(msg.error||"Console unavailable. Open the admin sign-in page again.");
  }
  return res.json();
}
function element(tag,value,cls){
  const el=document.createElement(tag);
  if(value!==undefined)el.textContent=value;
  if(cls)el.className=cls;
  return el;
}
function tag(value){
  const type=["Granted","Active"].includes(value)?"good":["Revoked","Denied"].includes(value)?"bad":["Unconfirmed","Scheduled"].includes(value)?"wait":"";
  return element("span",value,"tag "+type);
}
function table(box,headings,rows,empty,append=false){
  if(!append){
    box.replaceChildren();
    if(!rows.length){box.append(element("div",empty,"empty"));return;}
    const t=element("table"), h=t.createTHead().insertRow();
    headings.forEach(v=>h.append(element("th",v)));
    t.createTBody();box.append(t);
  }
  const body=box.querySelector("tbody");
  for(const values of rows){
    const row=body.insertRow();
    for(const value of values)row.insertCell().append(value);
  }
}
function events(box,rows,full=false,append=false){
  const headings=["Person","Method","Decision",...(full?["Detail"]:[]),"Time"];
  table(box,headings,rows.map(r=>{
    const date=new Date(r.stamp*1000);
    const when=element("time",clock(date));
    if(full||date.toDateString()!==new Date().toDateString())when.append(element("small",date.toLocaleDateString("en-GB")));
    return [r.person,r.method,tag(r.result),...(full?[r.reason]:[]),when];
  }),"Face, keypad and visitor activity will appear here.",append);
}
let before=0;
async function loadHistory(append=false){
  const rows=await api("history?before="+(append?before:0));
  if(page!=="history")return;
  events($("events"),rows,true,append);
  before=rows.at(-1)?.id||0;
  $("morewrap").hidden=rows.length<50;
}
let revoking, configured=false;
async function loadPasses(){
  const data=await api("passes");
  if(page!=="passes")return;
  configured=data.configured;
  $("setup").hidden=configured;
  $("issue").elements.confirm.required=!configured;
  $("passwordLabel").textContent="Admin password";
  table($("register"),["Visitor","Visit window","Status",""],data.passes.map(p=>{
    const visitor=element("div",p.visitor);
    if(p.host)visitor.append(element("small","Host · "+p.host));
    if(p.purpose)visitor.append(element("small",p.purpose));
    const when=element("div",dateText(p.starts));when.append(element("small","Until "+dateText(p.ends)));
    const action=element("div");
    if(["Active","Scheduled"].includes(p.state)){
      const b=element("button","Revoke","text");
      b.onclick=()=>{
        revoking=p.id;$("revname").textContent=p.visitor+" will no longer be able to use this pass.";
        $("revoke").reset();error("","reverror");$("revokeDialog").showModal();
      };
      action.append(b);
    }
    return [visitor,when,tag(p.state),action];
  }),"Your scheduled, used and revoked passes will appear here.");
}
function localDate(ms){
  const d=new Date(ms);
  return new Date(ms-d.getTimezoneOffset()*60000).toISOString().slice(0,16);
}
function dates(){
  const now=Date.now();
  $("start").value=localDate(now);$("end").value=localDate(now+1800000);
}
$("issue").onsubmit=async e=>{
  e.preventDefault();
  const form=e.target, submit=form.querySelector("button"), d=Object.fromEntries(new FormData(form));
  if(!configured&&d.password!==d.confirm){error("The passwords do not match.","formerror");return;}
  error("","formerror");submit.disabled=true;
  try{
    const pass=await api("issue",{visitor:d.visitor,host:d.host,purpose:d.purpose,password:d.password,
      starts:new Date(d.start).getTime()/1000,ends:new Date(d.end).getTime()/1000});
    $("guest").textContent=pass.visitor;
    $("qrImage").src=pass.image;$("save").href=pass.image;
    $("save").download="Sentinel-visitor-"+pass.id+".png";
    $("valid").textContent=dateText(pass.starts)+" – "+dateText(pass.ends);
    form.reset();dates();$("passDialog").showModal();await loadPasses();
  }catch(err){error(err.message,"formerror");}finally{submit.disabled=false;}
};
$("done").onclick=()=>$("passDialog").close();
$("passDialog").onclose=()=>{$("qrImage").removeAttribute("src");$("save").removeAttribute("href");};
$("cancel").onclick=()=>$("revokeDialog").close();
$("revokeDialog").onclose=()=>$("revoke").reset();
$("revoke").onsubmit=async e=>{
  e.preventDefault();
  try{
    await api("revoke",{id:revoking,password:e.target.elements.password.value});
    $("revokeDialog").close();await loadPasses();
  }catch(err){error(err.message,"reverror");}
};
function showState(s){
  $("phase").textContent=s.phase;
  const connected=s.link==="Connected";
  $("mark").classList.toggle("good",connected);
  $("link").textContent=s.remaining?"Closing in "+Math.ceil(s.remaining)+" s":s.link;
  $("port").textContent=s.port||"Offline";$("port").className="tag"+(connected?" good":"");
  $("keypad").textContent=!connected?"—":s.keypad?"Locked · "+Math.ceil(s.keypad)+" s":"Ready";
  $("profiles").textContent=s.profiles;
  $("granted").textContent=s.totals.Granted||0;
  $("denied").textContent=s.totals.Denied||0;
  $("camera").textContent=s.camera;
  $("hint").textContent=s.hint||(mode==="face"?"Look at the camera":"Show a visitor QR code");
  voice=s.voice;
  $("voice").disabled=!s.voiceAvailable;
  $("voice").querySelector("span").textContent=s.voiceAvailable?(voice?"Voice on":"Voice off"):"Voice unavailable";
  icon($("voice").querySelector("i"),voice&&s.voiceAvailable?"sound":"mute");
  $("livebadge").hidden=s.camera!=="Live"||$("picture").hidden;
  $("target").hidden=mode!=="qr"||$("livebadge").hidden;
  if(s.camera!=="Live")$("picture").hidden=true;
  const serial=JSON.stringify(s.recent);
  if(lastRows!==serial){events($("recent"),s.recent);lastRows=serial;}
}
function selectedMode(){return page==="live"&&!document.hidden?mode:"pause";}
let timer;
async function poll(){
  clearTimeout(timer);
  if(finished)return;
  const id=++activeRequest;
  try{
    const s=await api("state",{mode:selectedMode()});
    if(id!==activeRequest||finished)return;
    showState(s);error("");
  }catch(err){
    if(finished)return;
    error("Dashboard disconnected. Restart the project if it does not reconnect.");
    $("phase").textContent="Offline";$("picture").hidden=true;$("livebadge").hidden=true;
    $("link").textContent="Connection lost";$("port").textContent="Offline";
  }
  if(id===activeRequest&&!finished)timer=setTimeout(poll,document.hidden?1500:450);
}
async function pictures(){
  if(finished)return;
  const rev=epoch;
  if(selectedMode()!=="pause"){
    try{
      const res=await fetch("/api/frame",{headers:{"X-Gate-Key":key}});
      if(res.status===200){
        const img=await res.blob();
        if(rev===epoch&&!finished){
          if(frameUrl)URL.revokeObjectURL(frameUrl);
          frameUrl=URL.createObjectURL(img);$("picture").src=frameUrl;$("picture").hidden=false;
        }
      }
    }catch{ $("picture").hidden=true; }
  }
  if(!finished)setTimeout(pictures,selectedMode()==="pause"?250:65);
}
function refreshView(){
  epoch++;$("picture").hidden=true;$("livebadge").hidden=true;$("target").hidden=true;
  document.querySelectorAll("[data-mode]").forEach(b=>b.classList.toggle("selected",b.dataset.mode===mode));
  poll();
}
async function navigate(next){
  page=next;
  for(const p of ["live","history","passes"])$(p).hidden=p!==page;
  document.querySelectorAll("[data-page]").forEach(b=>b.classList.toggle("selected",b.dataset.page===page));
  $("title").textContent={live:"Gate overview",history:"Entry history",passes:"Visitor passes"}[page];
  $("foot").textContent=page==="live"?"Camera frames stay on this laptop":"Camera paused · Keypad remains available";
  $("issue").reset();error("","formerror");
  refreshView();
  if(page==="history")await loadHistory();
  if(page==="passes"){dates();await loadPasses();}
}
function safe(fn){return ()=>fn().catch(e=>error(e.message));}
document.querySelectorAll("[data-page]").forEach(b=>b.onclick=safe(()=>navigate(b.dataset.page)));
document.querySelectorAll("[data-mode]").forEach(b=>b.onclick=()=>{mode=b.dataset.mode;refreshView();});
$("create").onclick=safe(()=>navigate("passes"));
$("all").onclick=safe(()=>navigate("history"));
$("reload").onclick=safe(loadPasses);
$("refresh").onclick=safe(()=>loadHistory());
$("more").onclick=safe(()=>loadHistory(true));
$("voice").onclick=safe(async()=>{await api("voice",{enabled:!voice});poll();});
async function stop(){
  if(finished)return;
  finished=true;
  try{await api("stop",{});}catch{
    finished=false;
    error("Sign-out could not be confirmed. Retry when connected.");
    poll();pictures();return;
  }
  sessionStorage.removeItem("gateKey");$("picture").removeAttribute("src");$("picture").hidden=true;
  location.replace("/");
}
$("stop").onclick=stop;
document.addEventListener("keydown",e=>{
  if(e.key.toLowerCase()==="q"&&!e.ctrlKey&&!e.altKey&&!e.metaKey&&!e.target.matches("input")&&!document.querySelector("dialog[open]"))stop();
});
document.addEventListener("visibilitychange",refreshView);
window.addEventListener("pagehide",()=>{
  clearTimeout(timer);
  if(!finished)fetch("/api/leave",{method:"POST",keepalive:true,headers:{"X-Gate-Key":key}}).catch(()=>{});
});
poll();pictures();
