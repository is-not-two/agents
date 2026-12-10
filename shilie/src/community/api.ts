export interface StoredAttachment {id:string;filename:string;bytes:number;scan_state:"pending"|"clean"|"rejected"}
export interface Topic {attachment_status?:StoredAttachment[];id:string;title:string;score:number;body?:string;excerpt?:string;version:number;state?:string;author_feedback?:string;review?:{score:number;rationale:string;reviewed_at:string}|null;files?:{id:string;filename:string;bytes:number}[]}
export interface Evidence {post_id:string;version:number;quote:string;title:string}
export interface Answer {mode:string;reason?:string;reason_code?:string;summary?:{text:string;citations:number[];presentation?:"source_order"}[];evidence:Evidence[]}
export function sourceOrderEvidence(answer:Answer,index:number):boolean{
 return answer.mode==="ai_summary"&&!!answer.summary?.some(point=>point.presentation==="source_order"&&point.citations.includes(index));
}
export class CommunityError extends Error {constructor(public status:number,message:string,public code?:string){super(message)}}
// 私有协作附件下载：鉴权走同一份会话 Cookie，正文以二进制返回，不解析 JSON。
export async function downloadCommunityFile(path:string):Promise<Blob>{
 const r=await fetch("/api/community/"+path,{credentials:"same-origin",cache:"no-store"});
 if(!r.ok){
  const payload=await r.json().catch(()=>null);
  const code=typeof payload?.code==="string"?payload.code:payload?.detail?.code;
  const message=({401:"请先登录交流区。",403:"当前身份没有下载该附件的权限。",404:"附件不存在或已删除。",423:"附件尚未通过安全检查，暂不能下载。",429:"操作太频繁，请稍后再试。"} as Record<number,string>)[r.status]||"下载失败，请刷新后重试。";
  throw new CommunityError(r.status,message,code);
 }
 return await r.blob();
}
let expectedMember="";
export function bindCommunityMember(member:string){expectedMember=/^[0-9a-f-]{36}$/i.test(member)?member:""}
export async function api<T>(path:string,method="GET",data?:unknown):Promise<T>{
 const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),path==="ask"?35000:12000);
 try {
  const headers:Record<string,string>=data?{"Content-Type":"application/json"}:{};
  if(expectedMember&&path!=="session"&&path!=="workspace-session")headers["X-Community-Member"]=expectedMember;
  const r=await fetch("/api/community/"+path,{method,credentials:"same-origin",cache:"no-store",signal:controller.signal,headers,body:data?JSON.stringify(data):undefined});
  if(r.status===429){
   const raw=r.headers.get("Retry-After");
   if(raw && /^[1-9][0-9]{0,4}$/.test(raw))throw new CommunityError(429,`请求过于频繁，请在 ${Number(raw)} 秒后重试。`);
  }
  if(!r.ok){
   const payload=await r.json().catch(()=>null);
   const rawCode=typeof payload?.code==="string"?payload.code:payload?.detail?.code;
   const messages:Record<string,string>={
    content_blocked:"内容包含不允许发布的信息，请修改后发送。输入内容仍保留。",
    invalid_content:"请检查正文长度和字符，输入内容仍保留。",
    policy_unavailable:"提问检查暂不可用，请保留内容稍后重试。",
    request_conflict:"该发送编号已经用于其他内容，请先核对已发送的问题。",
    session_expired:"交流区登录已失效，请重新登录。输入内容仍保留。",
    identity_changed:"交流区成员已变化，正在重新核对身份。不会把这次输入发送给另一位成员。",
   };
   const code=typeof rawCode==="string"&&Object.hasOwn(messages,rawCode)?rawCode:undefined;
   throw new CommunityError(r.status,code?messages[code]:({401:"请先登录交流区，输入内容会保留。",403:"当前身份没有此操作权限。",404:"内容不存在，或已被撤回。",409:"内容已变化，请刷新后再操作。",413:"每个附件最多1 MiB。",415:"文件类型或内容格式不符合要求。",422:"请检查必填项、字数和分数范围。",429:"操作频繁，请稍后再试。",507:"附件空间不足，请联系管理员处理。"} as Record<number,string>)[r.status]||"暂时无法完成请求，请重试。",code);
  }
  return r.status===204?{} as T:await r.json();
 }catch(e){if(e instanceof CommunityError)throw e;throw new Error("连接失败或等待超时，输入内容已保留，请重试。")}
 finally {clearTimeout(timer)}
}
export function keywords(question:string,manual:string):string[]{
 if(manual.trim()){const items=[...new Set(manual.split(/[,，、]/).map(x=>x.trim()).filter(Boolean))];if(!items.length||items.length>5||items.some(x=>Array.from(x).length>40))throw Error("请填写1到5个关键词，每个最多40字。");return items}
 const ignore=new Set("如何 怎么 怎样 可以 请问 帮我 我想 进行 一个 什么 哪些 有没有 能不能 是否 使用 办法 方法 需要".split(" "));
 const Segmenter=(Intl as any).Segmenter;
 for(const filler of "今天 遇到 问题 请教 一下 大家 类似 经验 帮忙 看一下 想问 我要 出来 想要 请教一下".split(" "))ignore.add(filler);
 for(const filler of "手上 相同 不同 请 总结 http https www com cn please can could how what why this that the and for with from have want help need use using".split(" "))ignore.add(filler);
 const words=Segmenter?[...new Segmenter("zh",{granularity:"word"}).segment(question)].filter(x=>x.isWordLike).map(x=>x.segment as string):question.match(/[\p{L}\p{N}]+/gu)||[];
 const seen=new Set<string>();
 const named=question.match(/[A-Za-z][A-Za-z0-9_-]{1,39}/g)||[];
 const result=[...named,...(question.match(/豆包|飞书|钉钉/gu)||[]),...words].filter(x=>{
  const key=x.toLowerCase();if(x.length<=1||x.length>40||ignore.has(key)||seen.has(key))return false;seen.add(key);return true
 }).slice(0,5);
 if(result.length)return result;
 const first=question.match(/[\p{L}\p{N}]{1,40}/u);if(first)return [first[0]];
 throw Error("请描述想解决的工作问题。");
}

