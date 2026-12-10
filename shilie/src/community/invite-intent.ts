export interface InviteIntent { request_id:string; label:string; client_token:string }
type IntentStorage=Pick<Storage,"getItem"|"setItem"|"removeItem">;
const key="shilie.community.pending-invite.v1";
export function createInviteIntent(label:string,request_id:string=crypto.randomUUID()):InviteIntent{
 const bytes=crypto.getRandomValues(new Uint8Array(32));
 const client_token=btoa(String.fromCharCode(...bytes)).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"");
 return {request_id,label,client_token};
}
export function rememberInviteIntent(intent:InviteIntent,storage:IntentStorage=sessionStorage){
 // Credential material is deliberately memory-only. A restored intent needs recovery.
 storage.setItem(key,JSON.stringify({request_id:intent.request_id,label:intent.label}));
}
export function restoreInviteIntent(storage:IntentStorage=sessionStorage):InviteIntent|undefined{
 const raw=storage.getItem(key);if(!raw)return;
 let value:unknown;try{value=JSON.parse(raw)}catch{return}
 if(!value||typeof value!=="object")return;
 const v=value as Record<string,unknown>;
 if(typeof v.request_id!=="string"||!/^([a-f0-9]{8}-)([a-f0-9]{4}-){3}[a-f0-9]{12}$/i.test(v.request_id)||
    typeof v.label!=="string"||!v.label.trim()||v.label.length>80)return;
 return createInviteIntent(v.label,v.request_id);
}
export function forgetInviteIntent(storage:IntentStorage=sessionStorage){storage.removeItem(key)}
