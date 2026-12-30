"use strict";
const $=id=>document.getElementById(id);
const code=new URLSearchParams(location.hash.slice(1)).get("pair");
history.replaceState(null,"","/");
let key=sessionStorage.getItem("reviewKey"), current="", busy=false, timer, stopped=false, queued=null;
function idle(title,description){
  $("snapshot").removeAttribute("src");
  current="";
  $("idle").hidden=false;
  $("request").hidden=true;
  $("status").textContent=title;
  $("detail").textContent=description;
}
async function send(body,token){
  const response=await fetch("/review",{method:"POST",headers:{"Content-Type":"application/json","X-Review-Key":token},
    body:JSON.stringify(body),signal:AbortSignal.timeout(4500)});
  if([401,403].includes(response.status)){
    stopped=true;
    sessionStorage.removeItem("reviewKey");
    throw Error("Pair again from the laptop.");
  }
  if(response.status===409){$("note").textContent="That request has ended.";return null;}
  if(!response.ok)throw Error("Connection interrupted");
  return response.json();
}
function render(s){
  $("link").textContent="Connected";
  $("mode").hidden=false;
  $("mode").textContent="Physical gate · "+s.phase+" · Approval moves the gate";
  const v=s.visitor;
  if(!v){
    idle("No visitors waiting","Keep this page open and the laptop on Live gate in Face mode.");
    return;
  }
  if(current!==v.id){
    current=v.id;
    $("snapshot").src=v.image;
    $("note").textContent="";
    $("time").textContent=new Date(v.stamp*1000).toLocaleTimeString([],{hour:"2-digit",minute:"2-digit"});
  }
  $("request").hidden=false;
  $("idle").hidden=true;
  $("remaining").value=v.seconds;
  $("expires").textContent=v.approved?"Checking the visitor is still present…":"Request expires in "+Math.ceil(v.seconds)+" seconds";
  $("approve").disabled=$("deny").disabled=!!v.approved;
}
async function poll(decision){
  if(stopped||document.hidden)return;
  if(busy){
    if(decision&&current&&!queued){
      queued={decision,id:current};
      $("approve").disabled=$("deny").disabled=true;
    }
    return;
  }
  clearTimeout(timer);
  busy=true;
  try{
    if(decision)$("approve").disabled=$("deny").disabled=true;
    const result=await send(decision?{decision,id:current}:{},key);
    if(document.hidden)return;
    if(result){
      render(result);
      if(decision)$("note").textContent=decision==="approve"?"Approval sent. Check gate status above.":"Entry denied.";
    }else idle("Request ended","Waiting for the next visitor.");
  }catch(e){
    $("link").textContent=stopped?"Disconnected":"Reconnecting";
    idle("Connection unavailable",stopped?e.message:"Check your Wi-Fi and the laptop dashboard.");
    $("mode").hidden=true;
    $("note").textContent="";
  }finally{
    busy=false;
    const next=queued;
    queued=null;
    if(!stopped&&!document.hidden){
      if(next&&current===next.id)poll(next.decision);
      else timer=setTimeout(()=>poll(),850);
    }
  }
}
$("approve").onclick=()=>poll("approve");
$("deny").onclick=()=>poll("deny");
async function start(){
  try{
    if(code){
      key=(await send({pair:true},code)).key;
      sessionStorage.setItem("reviewKey",key);
    }
    if(!key)throw Error();
    await poll();
  }catch{
    $("link").textContent="Unpaired";
    idle("Scan a new pairing code","On your laptop, open Live gate and choose Pair phone.");
  }
}
document.addEventListener("visibilitychange",()=>{
  if(document.hidden){clearTimeout(timer);idle("Paused","Return to check requests.");}
  else if(key&&!stopped)poll();
});
start();
