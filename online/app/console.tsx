"use client";
import {useCallback,useEffect,useRef,useState} from "react";
import {Camera,Clock3,QrCode,Volume2,VolumeX,LogOut,Users,DoorOpen,DoorClosed,Plus,Copy,Check,Download,X} from "lucide-react";
import QRCode from "qrcode";
import Reader from "./camera";

type EventRow={id:number;person:string;method:string;result:string;stamp:number;reason:string};
type Pass={id:string;visitor:string;host:string;purpose:string;starts:number;ends:number;state:string};
type Snapshot={events:EventRow[];passes:Pass[];totals:Record<string,number>};
type Spaces={own:string;room:string;groups:string[]};
const empty:Snapshot={events:[],passes:[],totals:{}};
const message=(e:unknown)=>e instanceof Error?e.message:"Try again.";
const visitDate=(t:number)=>new Date(t).toLocaleString("en-GB",{day:"numeric",month:"short",year:"numeric",hour:"2-digit",minute:"2-digit"});
const local=(n:number)=>new Date(n-new Date(n).getTimezoneOffset()*60000).toISOString().slice(0,16);
const state=(p:Pass,now:number)=>p.state!=="Active"?p.state:now>=p.ends?"Expired":now<p.starts?"Scheduled":"Active";
async function request(body:Record<string,unknown>){
 const res=await fetch("/api/gate",{method:"POST",headers:{"Content-Type":"application/json","X-Sentinel":"team"},body:JSON.stringify(body)});
 if(res.status===401){location.reload();throw Error("Sign in again.")}
 const data=await res.json() as any;
 if(!res.ok)throw Error(data.error||"Could not reach your group.");
 return data;
}
function Tag({value}:{value:string}){
 return <span className={"tag "+(["Active","Granted"].includes(value)?"good":["Revoked","Denied"].includes(value)?"bad":value==="Scheduled"?"wait":"")}>{value}</span>
}
function History({rows,full=false}:{rows:EventRow[];full?:boolean}){
 if(!rows.length)return <div className="empty">Your group’s online face and visitor checks will appear here.</div>
 return <table><thead><tr><th>Person</th><th>Method</th><th>Decision</th>{full&&<th>Detail</th>}<th>Time</th></tr></thead>
 <tbody>{rows.map(r=><tr key={r.id}><td>{r.person}</td><td>{r.method}</td><td><Tag value={r.result}/></td>{full&&<td>{r.reason}</td>}<td>{visitDate(r.stamp)}</td></tr>)}</tbody></table>
}
const logo=<div className="brand"><img src="/sentinel.svg" width="38" height="38" alt=""/>Sentinel</div>;
export default function Console({user,login,logout}:{user:string;login:string;logout:string}){
 const [spaces,setSpaces]=useState<Spaces|null>(null),[error,setError]=useState(""),[joining,setJoining]=useState(false);
 const [invite,setInvite]=useState(""),[copied,setCopied]=useState(false);
 const [page,setPage]=useState("Live gate"),[voice,setVoice]=useState(true);
 const [data,setData]=useState<Snapshot>(empty),[extra,setExtra]=useState<EventRow[]>([]),[end,setEnd]=useState(false);
 const [profiles,setProfiles]=useState<{name:string;vector:Float32Array}[]>([]);
 const [notice,setNotice]=useState(""),[until,setUntil]=useState(0),[now,setNow]=useState(0);
 const [saving,setSaving]=useState(false),[ticket,setTicket]=useState<{image:string;name:string;from:number;to:number}|null>(null);
 const room=spaces?.room||"", mine=room===spaces?.own;
 const selected=useRef(""), seq=useRef(0), pending=useRef(false);
 const pick=useCallback(async(id:string,token="")=>{
    selected.current="";setError("");setSpaces(null);setInvite("");setData(empty);setExtra([]);setEnd(false);setProfiles([]);setNotice("");setUntil(0);setPage("Live gate");
    try{
      const s:Spaces=await request({action:"open",room:id,invite:token});
      selected.current=s.room;setSpaces(s);
      sessionStorage.removeItem("sentinelInvite");
      localStorage.setItem("sentinelSpace:"+user,s.room);
    }catch(e){setError(message(e))}
 },[user]);
 useEffect(()=>{
    const token=new URLSearchParams(location.hash.slice(1)).get("join");
    if(token){sessionStorage.setItem("sentinelInvite",token);window.history.replaceState(null,"","/")}
    const invitation=sessionStorage.getItem("sentinelInvite")||"";
    setJoining(!!invitation);
    if(user)pick(localStorage.getItem("sentinelSpace:"+user)||"",invitation);
    setNow(Date.now());const tick=setInterval(()=>setNow(Date.now()),500);
    return ()=>clearInterval(tick);
 },[user,pick]);
 const refresh=useCallback(async()=>{
    if(!room)return;
    const n=++seq.current;
    try{
      const next:Snapshot=await request({action:"state",room,since:new Date().setHours(0,0,0,0)});
      if(selected.current!==room||seq.current!==n)return;
      setData(next);
    }catch(e){setError(message(e))}
 },[room]);
 useEffect(()=>{refresh();const task=setInterval(()=>{if(!document.hidden)refresh()},6000);return()=>clearInterval(task)},[refresh]);
 const say=useCallback((text:string)=>{
   if(voice&&"speechSynthesis" in window){window.speechSynthesis.cancel();window.speechSynthesis.speak(new SpeechSynthesisUtterance(text))}
 },[voice]);
 const check=useCallback(async(input:Record<string,unknown>)=>{
   if(pending.current||Date.now()<until)return;
   pending.current=true;setError("");
   try{
     const r=await request({...input,room});
     if(selected.current!==room)return;
     const text=r.granted?"Welcome, "+r.name+". Access granted.":r.reason;
     setNotice(text);say(r.granted?text:"Access denied. "+text);
     setUntil(Date.now()+(r.granted?8400:0));await refresh();
   }catch(e){setError(message(e))}finally{pending.current=false}
 },[room,until,say,refresh]);
 useEffect(()=>{if(!notice)return;const t=setTimeout(()=>setNotice(""),3600);return()=>clearTimeout(t)},[notice]);
 useEffect(()=>{
   if(!until)return;
   const t=setTimeout(()=>{setUntil(0);say("Gate closed.")},Math.max(0,until-Date.now()));
   return()=>clearTimeout(t)
 },[until,say]);
 async function share(){
   try{
     const {invite:token}=await request({action:"invite",room});
     setInvite(location.origin+"/#join="+token);setCopied(false);
   }catch(e){setError(message(e))}
 }
 async function save(form:HTMLFormElement){
   if(saving)return;setSaving(true);setError("");
   const f=new FormData(form),from=new Date(String(f.get("from"))).getTime(),to=new Date(String(f.get("to"))).getTime();
   try{
     const {payload}=await request({action:"issue",room,visitor:f.get("visitor"),host:f.get("host"),purpose:f.get("purpose"),starts:from,ends:to});
     const image=await QRCode.toDataURL(payload,{margin:4,width:560,errorCorrectionLevel:"M"});
     setTicket({image,name:String(f.get("visitor")),from,to});form.reset();await refresh();
   }catch(e){setError(message(e))}finally{setSaving(false)}
 }
 if(!user||!spaces)return <main className="entry">
   <section className="art">{logo}<span>Team workspace &nbsp; / &nbsp; Online</span></section>
   <section className="entrypanel"><div><div className="eyebrow">SENTINEL GATE</div>
   <h1>{user?error?"Unable to join":"Opening console…":joining?"Join your group":"Team sign in"}</h1>
   <p>{error||"Check a face, issue a QR pass and review your group’s activity from any laptop."}</p>
   {!user?<a href={login} target="_top" className="primary full">Sign in with ChatGPT</a>:error?<button className="primary full" onClick={()=>pick("")}>Open my own gate</button>:null}
   <p className="muted">Online checks use a virtual gate. Your camera stays on your device.</p>
   <a href="https://shehar-e-yaar.github.io/Sentinel-Gate/" className="source">Arduino setup and local access</a></div></section>
 </main>;
 const left=until-now, busy=left>0,phase=left>7400?"Granted":left>6700?"Opening":left>700?"Open":left>0?"Closing":"Closed";
 const history=[...data.events,...extra.filter(item=>!data.events.some(e=>e.id===item.id))];
 const pages=["Live gate","History","Visitor passes"],icons=[Camera,Clock3,QrCode];
 return <>
 <header><div className="wrap bar">{logo}
 <nav>{pages.map((p,i)=>{const Icon=icons[i];return <button key={p} className={p===page?"selected":""} onClick={()=>{setPage(p);setError("");refresh();setExtra([]);setEnd(false)}}><Icon/>{p}</button>})}</nav>
 <div className="actions"><button aria-label="Toggle announcements" onClick={()=>{if(voice)window.speechSynthesis?.cancel();setVoice(!voice)}}>{voice?<Volume2/>:<VolumeX/>}Voice {voice?"on":"off"}</button><a id="stop" target="_top" href={logout}><LogOut/>Sign out</a></div>
 </div></header>
 <main className="wrap">
 <div className="heading"><div><div className="eyebrow">ONLINE &nbsp; / &nbsp; GROUP {room.slice(0,6).toUpperCase()}</div><h1>{page==="Live gate"?"Gate overview":page==="History"?"Entry history":page}</h1></div>
 <div className="tools">
 {spaces.groups.length>0&&<select aria-label="Choose group" value={room} onChange={e=>pick(e.target.value)}><option value={spaces.own}>My gate</option>{spaces.groups.map(g=><option key={g} value={g}>Group {g.slice(0,6).toUpperCase()}</option>)}</select>}
 {mine&&<button className="secondary" onClick={share}><Users/>Invite group</button>}
 </div></div>
 {error&&<div role="alert">{error} <button onClick={()=>setError("")}>Dismiss</button></div>}
 {page==="Live gate"?<>
 <div className="columns">
 <Reader profiles={profiles} setProfiles={setProfiles} check={check} busy={busy} notice={notice}/>
 <aside>
 <article className="control"><div className="row"><h2>Gate status</h2><span className="tag good">Virtual gate</span></div>
 <div className="phase"><div className={"mark "+(busy?"good":"")}>{busy?<DoorOpen/>:<DoorClosed/>}</div><div><strong>{phase}</strong><div id="link">{phase==="Open"?"Closing in "+Math.ceil((left-700)/1000)+" s":"Online checks only"}</div></div></div>
 <div className="detail"><span>Face profiles in this tab</span><b>{profiles.length}</b></div>
 <div className="detail"><span>Active visitor passes</span><b>{data.passes.filter(p=>state(p,now)==="Active").length}</b></div></article>
 <article className="totals"><h2>Today’s activity</h2><div className="counts"><div><strong>{data.totals.Granted||0}</strong><span><b className="dot yes"/>Granted</span></div><div><strong>{data.totals.Denied||0}</strong><span><b className="dot no"/>Denied</span></div></div>
 <button className="primary full" onClick={()=>setPage("Visitor passes")}><Plus/>New visitor pass</button></article></aside>
 </div>
 <article className="tablebox"><div className="row"><h2>Recent activity</h2><button className="text" onClick={()=>{setPage("History");setExtra([]);setEnd(false)}}>View history</button></div><History rows={data.events.slice(0,6)}/></article>
 </>:page==="History"?<article className="tablebox"><div className="row"><h2>Group activity</h2><button className="text" onClick={()=>{refresh();setExtra([]);setEnd(false)}}>Refresh</button></div>
 <History rows={history} full/>{!end&&history.length>=50&&<button onClick={async()=>{try{const r=await request({room,action:"history",before:history.at(-1)?.id});setExtra([...extra,...r]);setEnd(r.length<50)}catch(e){setError(message(e))}}}>Load earlier activity</button>}</article>:
 <div className="passgrid">
 <article className="formcard"><h2>New visitor pass</h2><p>Valid for one online check in this group. Times are local to you.</p>
 <form onSubmit={e=>{e.preventDefault();save(e.currentTarget)}}>
 <label>Visitor name<input name="visitor" required maxLength={48} placeholder="Full name"/></label>
 <label>Host <small>Optional</small><input name="host" maxLength={48} placeholder="Person to visit"/></label>
 <label>Purpose <small>Optional</small><input name="purpose" maxLength={96} placeholder="Project exhibition"/></label>
 <label>Valid from<input type="datetime-local" name="from" required defaultValue={local(now)}/></label>
 <label>Valid until<input type="datetime-local" name="to" required defaultValue={local(now+1800000)}/></label>
 <button disabled={saving} className="primary full"><QrCode/>Create QR pass</button></form></article>
 <article className="tablebox"><div className="row"><h2>Visitor register</h2><button className="text" onClick={refresh}>Refresh</button></div>
 {!data.passes.length?<div className="empty">Create your first visitor pass to see it here.</div>:<table><thead><tr><th>Visitor</th><th>Visit window</th><th>Status</th><th/></tr></thead><tbody>
 {data.passes.map(p=><tr key={p.id}><td>{p.visitor}<small>{p.host&&"Host · "+p.host}</small><small>{p.purpose}</small></td><td>{visitDate(p.starts)}<small>Until {visitDate(p.ends)}</small></td><td><Tag value={state(p,now)}/></td>
 <td>{["Active","Scheduled"].includes(state(p,now))&&<button className="text" onClick={async()=>{if(!confirm("Revoke the pass for "+p.visitor+"?"))return;try{await request({room,action:"revoke",id:p.id});await refresh()}catch(e){setError(message(e))}}}>Revoke</button>}</td></tr>)}
 </tbody></table>}</article></div>}
 <footer>Sentinel · Online workspace <span>Shared activity · No Arduino connection</span></footer>
 </main>
 {(ticket||invite)&&<div className="back"><section className="modal" role="dialog" aria-modal="true" aria-label={ticket?"Visitor QR":"Group invite"}>
 <button className="close" aria-label="Close" onClick={()=>{setTicket(null);setInvite("")}}><X/></button>
 {ticket?<><div className="eyebrow">SINGLE USE · ONLINE</div><h2>{ticket.name}</h2><img className="qri" alt="Single-use QR pass" src={ticket.image}/><p>{visitDate(ticket.from)} – {visitDate(ticket.to)}</p><p>Save before closing. Use Scan QR in this group to check the pass.</p><a className="primary full" download="Sentinel-online-pass.png" href={ticket.image}><Download/>Save QR image</a></>:
 <><h2>Invite your group</h2><p>Anyone with this link can sign in and join your group for the next 24 hours. Members can view history and manage online passes.</p>
 <input aria-label="Invitation link" readOnly value={invite} onFocus={e=>e.target.select()}/><button className="primary full" onClick={async()=>{try{await navigator.clipboard.writeText(invite);setCopied(true)}catch{setError("Select the link and copy it manually.")}}}>{copied?<Check/>:<Copy/>}{copied?"Copied":"Copy invite link"}</button>
 <p>Creating a new link replaces the previous one. Existing members keep access.</p></>}
 </section></div>}
 </>;
}
