"use client";
import {useEffect,useRef,useState} from "react";
import {ScanFace,QrCode,Camera,ImageUp,VideoOff} from "lucide-react";
import jsQR from "jsqr";

let library:Promise<any>|null=null;
function loadVision(){
 if(!library)library=new Promise<any>((resolve,reject)=>{
   const script=document.createElement("script");
   script.src="/vision/face-api.js";
   script.onload=()=>resolve((window as any).faceapi);
   script.onerror=()=>reject(new Error("Could not load the face models."));
   document.head.appendChild(script);
 }).then(async api=>{
   await Promise.all([api.nets.tinyFaceDetector,api.nets.faceLandmark68TinyNet,api.nets.faceRecognitionNet].map(net=>net.loadFromUri("/vision")));
   return api;
 }).catch(error=>{library=null;throw error});
 return library;
}
function qr(source:CanvasImageSource,w:number,h:number){
 const scaled=Math.min(1,1000/Math.max(w,h)), canvas=document.createElement("canvas");
 canvas.width=w*scaled;canvas.height=h*scaled;
 const ctx=canvas.getContext("2d")!;
 ctx.drawImage(source,0,0,canvas.width,canvas.height);
 const raw=ctx.getImageData(0,0,canvas.width,canvas.height);
 return jsQR(raw.data,raw.width,raw.height)?.data;
}
type Profile={name:string;vector:Float32Array};
type Props={profiles:Profile[];setProfiles:(v:Profile[])=>void;check:(v:Record<string,unknown>)=>Promise<void>;busy:boolean;notice:string};
export default function Reader({profiles,setProfiles,check,busy,notice}:Props){
 const [mode,setMode]=useState("Face"),[on,setOn]=useState(false),[loading,setLoading]=useState(false);
 const [hint,setHint]=useState(""),[name,setName]=useState(""),[enroll,setEnroll]=useState(false);
 const video=useRef<HTMLVideoElement>(null), stream=useRef<MediaStream|null>(null);
 const revision=useRef(0), active=useRef(false);
 function stop(){
   revision.current++;
   stream.current?.getTracks().forEach(t=>t.stop());stream.current=null;
   if(video.current)video.current.srcObject=null;
   setOn(false);setLoading(false);setHint("");
 }
 useEffect(()=>{
   const hide=()=>{if(document.hidden)stop()};
   document.addEventListener("visibilitychange",hide);
   return ()=>{document.removeEventListener("visibilitychange",hide);stop()};
 },[]);
 async function start(){
   const current=++revision.current;
   setLoading(true);setHint("Allow this browser to use your camera");
   try{
     const next=await navigator.mediaDevices.getUserMedia({video:{facingMode:mode==="Face"?"user":"environment"},audio:false});
     if(current!==revision.current){next.getTracks().forEach(t=>t.stop());return;}
     stream.current=next;video.current!.srcObject=next;await video.current!.play();
     if(current!==revision.current)return;
     setOn(true);setHint("Loading scanner…");
     if(mode==="Face")await loadVision();
     if(current===revision.current){setHint("");setLoading(false)}
   }catch{
     if(current===revision.current){stop();setHint("Could not start the camera or scanner. Check permission and retry.")}
   }
 }
 useEffect(()=>{
   if(!on||loading||busy||enroll)return;
   let gone=false, timer:number, last="",matches=0,empty=0;
   const loop=async()=>{
     if(gone)return;
     const v=video.current;
     try{
       if(!v||!v.videoWidth||active.current)return;
       if(mode==="Scan QR"){
         const code=qr(v,v.videoWidth,v.videoHeight);
         if(!code){empty++;if(empty>=3)last="";setHint("Hold the visitor QR code in view");return}
         empty=0;
         if(code===last)return;
         last=code;active.current=true;stop();
         try{await check({action:"scan",code})}finally{active.current=false}
         return;
       }
       if(!profiles.length){setHint("Add a face below to begin");return}
       const api=await loadVision();
       if(gone)return;
       const faces=await api.detectAllFaces(v,new api.TinyFaceDetectorOptions({inputSize:320})).withFaceLandmarks(true).withFaceDescriptors();
       if(gone)return;
       if(faces.length!==1){matches=0;setHint(faces.length?"One face at a time":"Look at the camera");return;}
       const nearest=profiles.map(p=>({name:p.name,d:api.euclideanDistance(p.vector,faces[0].descriptor)})).sort((a,b)=>a.d-b.d)[0];
       const match=nearest.d<0.48?nearest.name:"";
       matches=match===last?matches+1:1;last=match;
       setHint("Checking face…");
       if(matches>=5){active.current=true;stop();try{await check({action:"face",person:match||null})}finally{active.current=false}}
     }catch{if(!gone){stop();setHint("Scanner stopped. Please try again.")}}
     finally{if(!gone)timer=window.setTimeout(loop,180)}
   };
   loop();return ()=>{gone=true;clearTimeout(timer)};
 },[mode,on,loading,busy,enroll,profiles,check]);
 async function saveFace(){
   if(!video.current||!name.trim())return;
   const current=revision.current;setLoading(true);setHint("Capturing one face…");
   try{
     const api=await loadVision();
     const faces=await api.detectAllFaces(video.current,new api.TinyFaceDetectorOptions({inputSize:320})).withFaceLandmarks(true).withFaceDescriptors();
     if(current!==revision.current)return;
     if(faces.length!==1){setHint("Keep exactly one face in the frame");return;}
     setProfiles([...profiles.filter(p=>p.name!==name.trim()),{name:name.trim(),vector:faces[0].descriptor}]);
     setEnroll(false);setName("");stop();setHint("Face added. Start a face check when ready.");
   }catch{setHint("Face capture failed. Try more light.")}finally{setLoading(false)}
 }
 async function upload(file:File){
   stop();if(file.size>10000000){setHint("Choose a QR image under 10 MB.");return;}
   try{
     const bitmap=await createImageBitmap(file);
     const code=qr(bitmap,bitmap.width,bitmap.height);bitmap.close();
     if(!code){setHint("No QR code found in this image.");return;}
     await check({action:"scan",code});
   }catch{setHint("Use a clear PNG or JPEG of the visitor pass.")}
 }
 return <article className="feed">
  <div className="feedbar"><h2>Live camera</h2><div className="switch">{["Face","Scan QR"].map(m=><button key={m} className={m===mode?"selected":""} onClick={()=>{stop();setEnroll(false);setMode(m)}}>{m==="Face"?<ScanFace/>:<QrCode/>}{m}</button>)}</div></div>
  <div className="screen">
   <video ref={video} muted playsInline hidden={!on} className={mode==="Face"?"mirror":""}/>
   {!on&&<div className="standby"><Camera size={38}/><strong>{mode==="Face"?"Face check":"Visitor QR scan"}</strong>
   <button className="primary" disabled={busy||loading} onClick={()=>{if(!profiles.length&&mode==="Face")setEnroll(true);start()}}>{loading?"Starting…":mode==="Face"&&!profiles.length?"Set up my face":"Start camera"}</button></div>}
   {on&&<button className="livebadge" onClick={stop}><VideoOff/>Stop camera</button>}
   {on&&mode==="Scan QR"&&<div className="target"/>}
   <div role="status" className="caption">{notice||hint||(enroll?"Look straight at the camera":mode==="Face"?"Face profiles stay in this tab":"Scan or upload an online pass")}</div>
  </div>
  <div className="readerbar">
   {mode==="Face"?enroll?<form onSubmit={e=>{e.preventDefault();saveFace()}}><input placeholder="Display name" aria-label="Display name" value={name} required maxLength={48} onChange={e=>setName(e.target.value)}/><button className="primary" disabled={!on||loading||!name.trim()}>Save face</button><button onClick={()=>{setEnroll(false);stop()}} type="button">Cancel</button></form>:<>
    <button className="secondary" disabled={busy||loading} onClick={()=>{setEnroll(true);if(!on)start()}}>Add face</button>
    {profiles.length>0&&<button onClick={()=>{stop();setProfiles([])}}>Clear faces ({profiles.length})</button>}
    <small>Use your own face. Only the check result and display name are shared.</small></>:
    <label className="secondary upload"><ImageUp/>Upload QR image<input type="file" accept="image/png,image/jpeg,image/webp" disabled={busy} onChange={e=>{const f=e.target.files?.[0];e.target.value="";if(f)upload(f)}}/></label>}
  </div>
 </article>
}
