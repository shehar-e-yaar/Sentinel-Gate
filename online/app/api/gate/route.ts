import {env} from "cloudflare:workers";
import {getChatGPTUser} from "../../chatgpt-auth";
import {z} from "zod";

export const dynamic="force-dynamic";
const respond=(value:unknown,status=200)=>Response.json(value,{status,headers:{"Cache-Control":"private, no-store"}});
const fail=(error:string,status=400)=>respond({error},status);
const word=z.string().trim().min(1).max(48);
const id=z.string().uuid();
const pass=z.object({visitor:word,host:z.string().trim().max(48),purpose:z.string().trim().max(96),
 starts:z.number().int().positive(),ends:z.number().int().positive()});
async function hash(s:string){
 const result=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(s));
 return [...new Uint8Array(result)].map(n=>n.toString(16).padStart(2,"0")).join("");
}
export async function POST(req:Request){
 if(req.headers.get("X-Sentinel")!=="team"||!req.headers.get("content-type")?.includes("application/json"))return fail("Request rejected",403);
 const user=await getChatGPTUser();
 if(!user)return fail("Sign in again",401);
 const db=env.DB;
 if(!db)return fail("Storage unavailable",503);
 const parsedBody=z.object({action:z.string(),room:z.string().optional(),invite:z.string().optional()}).passthrough().safeParse(await req.json().catch(()=>null));
 if(!parsedBody.success)return fail("Invalid request");
 const body=parsedBody.data;
 const uid=user.userId, now=Date.now(), action=body.action;
 if(action==="open"){
   let room=await db.prepare("SELECT id FROM rooms WHERE owner=?").bind(uid).first<{id:string}>();
   if(!room){
     await db.prepare("INSERT OR IGNORE INTO rooms(id,owner) VALUES(?,?)").bind(crypto.randomUUID(),uid).run();
     room=await db.prepare("SELECT id FROM rooms WHERE owner=?").bind(uid).first<{id:string}>();
   }
   if(!room)return fail("Please reload.",503);
   if(body.invite){
     if(!id.safeParse(body.invite).success)return fail("Invalid invitation.");
     const incoming=await db.prepare("SELECT id FROM rooms WHERE invite=? AND expires>?").bind(await hash(body.invite),now).first<{id:string}>();
     if(!incoming)return fail("Invitation expired. Ask the host for a new link.");
     if(incoming.id!==room.id)await db.prepare("INSERT OR IGNORE INTO members(room,user) VALUES(?,?)").bind(incoming.id,uid).run();
     body.room=incoming.id;
   }
   const groups=(await db.prepare("SELECT room FROM members WHERE user=?").bind(uid).all<{room:string}>()).results.map(r=>r.room);
   return respond({own:room.id,groups,room:body.room&&groups.includes(body.room)?body.room:room.id});
 }
 const room=body.room;
 if(!id.safeParse(room).success)return fail("Select your group.");
 const auth=await db.prepare("SELECT owner=? AS admin FROM rooms WHERE id=? AND (owner=? OR EXISTS(SELECT 1 FROM members WHERE room=? AND user=?))")
   .bind(uid,room,uid,room,uid).first<{admin:number}>();
 if(!auth)return fail("You need an invitation to this group.",403);
 if(action==="invite"){
   if(!auth.admin)return fail("Only the host can invite members.",403);
   const invite=crypto.randomUUID();
   await db.prepare("UPDATE rooms SET invite=?,expires=? WHERE id=?").bind(await hash(invite),now+86400000,room).run();
   return respond({invite});
 }
 if(action==="state"){
   const since=Math.min(now, Math.max(now-93600000,Number(body.since)||now-86400000));
   const [events,totals,passes]=await db.batch<Record<string,unknown>>([
     db.prepare("SELECT id,person,stamp,method,result,reason FROM events WHERE room=? ORDER BY id DESC LIMIT 50").bind(room),
     db.prepare("SELECT result,count(*) AS n FROM events WHERE room=? AND stamp>=? GROUP BY result").bind(room,since),
     db.prepare("SELECT id,visitor,host,purpose,starts,ends,state FROM passes WHERE room=? ORDER BY created DESC").bind(room)
   ]);
   return respond({events:events.results,totals:Object.fromEntries(totals.results.map(x=>[x.result,x.n])),passes:passes.results});
 }
 if(action==="history"){
   const before=Number(body.before);
   if(!Number.isSafeInteger(before))return fail("Invalid page.");
   return respond((await db.prepare("SELECT id,person,stamp,method,result,reason FROM events WHERE room=? AND id<? ORDER BY id DESC LIMIT 50").bind(room,before).all()).results);
 }
 if(action==="issue"){
   const parsed=pass.safeParse(body);
   if(!parsed.success)return fail("Enter a name and both visit times.");
   const {starts,ends,visitor,host,purpose}=parsed.data;
   if(ends<=now||starts>=ends||ends>253402300799000)return fail("Check the start and end of the visit.");
   const payload="TEAM-"+crypto.randomUUID();
   await db.prepare("INSERT INTO passes(id,room,token,visitor,host,purpose,starts,ends,state,created) VALUES(?,?,?,?,?,?,?,?,'Active',?)")
      .bind(crypto.randomUUID(),room,await hash(payload),visitor,host,purpose,starts,ends,now).run();
   return respond({payload});
 }
 if(action==="revoke"){
   if(!id.safeParse(body.id).success)return fail("Invalid pass.");
   const r=await db.prepare("UPDATE passes SET state='Revoked' WHERE room=? AND id=? AND state='Active' AND ends>?").bind(room,body.id,now).run();
   return r.meta.changes?respond({ok:true}):fail("This pass is no longer valid.");
 }
 if(action==="face"||action==="scan"){
   let name="Unknown",granted=false,reason="Face not recognized";
   if(action==="face"){
     if(body.person!==null){
       const parsed=word.safeParse(body.person);
       if(!parsed.success)return fail("Invalid display name");
       name=parsed.data;granted=true;reason="Matched on this browser";
     }
   }else{
     if(typeof body.code!=="string"||body.code.length>4096)return fail("Use a Sentinel team pass.");
     const token=await hash(body.code);
     const accepted=await db.prepare("UPDATE passes SET state='Used' WHERE room=? AND token=? AND starts<=? AND ends>? AND state='Active' RETURNING visitor")
       .bind(room,token,now,now).first<{visitor:string}>();
     if(accepted){name=accepted.visitor;granted=true;reason="Visitor pass accepted";}
     else{
       const existing=await db.prepare("SELECT visitor,state,starts FROM passes WHERE room=? AND token=?").bind(room,token).first<{visitor:string,state:string,starts:number}>();
       name=existing?.visitor||"Visitor";
       reason=!existing?"Unknown visitor pass":existing.state==="Used"?"Pass already used":existing.state==="Revoked"?"Pass revoked":existing.starts>now?"Visit has not started":"Pass expired";
     }
   }
   await db.prepare("INSERT INTO events(room,person,stamp,method,result,reason) VALUES(?,?,?,?,?,?)")
    .bind(room,name,now,action==="face"?"Face":"QR",granted?"Granted":"Denied",reason).run();
   return respond({name,granted,reason});
 }
 return fail("Unknown action");
}
