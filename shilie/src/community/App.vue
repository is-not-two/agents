<script setup lang="ts">
import {computed,nextTick,onMounted,onUnmounted,ref,watch} from "vue";
import {useRoute,useRouter} from "vue-router";
import {api,CommunityError,keywords,sourceOrderEvidence,type Topic,type Answer,type StoredAttachment} from "./api";
import {useCommunity} from "./store";
import InviteMembers from "./InviteMembers.vue";
import PlainText from "./PlainText.vue";
import GroundedSummary from "./GroundedSummary.vue";
import AttachmentUpload from "./AttachmentUpload.vue";
const route=useRoute(),router=useRouter(),session=useCommunity();
const citationChanged=ref(false);
const busy=ref(false),acting=ref(false),error=ref(""),notice=ref(""),search=ref(""),token=ref("");
const rows=ref<Topic[]>([]),topic=ref<Topic>(),cursor=ref<string|null>(null),mine=ref<Topic[]>([]);
const publicTipCount=ref<number|null>(null);
type ReviewRow=Topic&{decision:string;scoreInput:number|undefined;rationale:string;publicRationale:boolean;authorFeedback:string};
const queue=ref<ReviewRow[]>([]);
function reviewScanLabel(state:StoredAttachment['scan_state']){
 switch(state){
  case 'pending': return '待扫描';
  case 'clean': return '扫描通过';
  case 'rejected': return '扫描未通过';
  default: return '扫描状态未知';
 }
}
const privateNext=ref<string|null>(null),privatePages=ref<(string|null)[]>([null]),privateIndex=ref(0);
let privatePageName="";
function resetPrivatePages(){privatePages.value=[null];privateIndex.value=0;privateNext.value=null}
const reviewDirty=computed(()=>queue.value.some(x=>x.decision||x.scoreInput!==undefined||x.rationale||x.publicRationale||x.authorFeedback));
const uploadingPosts=ref(new Set<string>()),selectedUploadPosts=ref(new Set<string>());
function attachmentStatus(id:string,value:{busy:boolean;dirty:boolean}){
 if(value.busy)uploadingPosts.value.add(id);else uploadingPosts.value.delete(id);
 if(value.dirty)selectedUploadPosts.value.add(id);else selectedUploadPosts.value.delete(id)
}
function attachmentChange(id:string,value:{postVersion:number;postState:string;file?:StoredAttachment;files?:StoredAttachment[];removedId?:string}){
 const row=mine.value.find(item=>item.id===id);if(!row)return;
 row.version=value.postVersion;row.state=value.postState;
 if(value.files)row.attachment_status=value.files;
 if(value.file){row.attachment_status??=[];if(!row.attachment_status.some(f=>f.id===value.file!.id))row.attachment_status.push(value.file)}
 if(value.removedId)row.attachment_status=row.attachment_status?.filter(f=>f.id!==value.removedId)
}
function allowBatchChange(){
 if(uploadingPosts.value.size){notice.value="附件正在处理，请完成后再切换页面。";return false}
 if(selectedUploadPosts.value.size&&!confirm("有尚未上传的文件。离开会清空文件选择，已保存附件不受影响。继续？"))return false;
 return name.value!=="review"||!reviewDirty.value||confirm("这批有尚未提交的审核填写。离开会清空这些填写，已提交的审核不受影响。继续？")
}
const editOrigin=ref<Topic>();
const draft=ref({title:"",body:""}),requestId=ref<string>(),question=ref(""),terms=ref(""),answer=ref<Answer>();
const autoTerms=computed(()=>{try{return question.value.trim()?keywords(question.value,""):[]}catch{return []}});
const name=computed(()=>String(route.name||"feed"));
const draftDirty=computed(()=>name.value==="write"?!!(draft.value.title||draft.value.body):
 name.value==="edit"&&!!editOrigin.value&&(draft.value.title!==editOrigin.value.title||draft.value.body!==(editOrigin.value.body||"")));
const removeLeaveGuard=router.beforeEach(()=>allowBatchChange()&&(!draftDirty.value||
 confirm("这篇投稿有未提交的修改。留在此页可继续编辑；确定离开并放弃修改？")));
const clearDepartedDraft=router.afterEach((to,from,failure)=>{
 if(!failure&&to.fullPath!==from.fullPath&&["write","edit"].includes(String(from.name))){
  draft.value={title:"",body:""};requestId.value=undefined;editOrigin.value=undefined
 }
});
function unloadDraft(event:BeforeUnloadEvent){if(draftDirty.value||reviewDirty.value||uploadingPosts.value.size||selectedUploadPosts.value.size){event.preventDefault();event.returnValue=""}}
const titles:Record<string,string>={feed:"工作技巧",write:"分享一个实用方法",edit:"修改并重新送审",mine:"我的投稿",review:"审核工作台",ask:"问 AI",topic:"原帖",questions:"问大家","question-new":"向大家提问","question-detail":"问题详情","question-review":"问题复核","question-reply-review":"回复复核","help-requests":"求助与协作","help-new":"发起求助或协作","help-edit":"修改需求","help-detail":"帮助详情","case-detail":"私有协作","my-participation":"我的协作与需求","help-review":"需求复核","notifications":"协作通知","admin-members":"成员治理","admin-content-policy":"关键词规则","support-access":"支持授权"};
const unread=ref(0);
async function refreshUnread(){
 if(session.status!=="member"){unread.value=0;return}
 try{unread.value=(await api<{unread:number}>("notifications")).unread}catch{/* keep the last count; the page itself reports read errors */}
}
const currentQuery=computed(()=>String(route.query.q||""));
const communityEmpty=computed(()=>name.value==="feed"&&!busy.value&&!error.value&&!currentQuery.value&&publicTipCount.value===0);
const feedSubtitle=computed(()=>communityEmpty.value?"交流区还在筹备，公开技巧尚未开放。":busy.value&&publicTipCount.value===null?"正在确认公开内容…":"找到一个能照着做的方法，再核对它是否适合你的工作。");
const guestLocked=computed(()=>(name.value==="mine"||name.value==="review")&&session.status==="guest"&&!session.message);
const back=computed(()=>({name:"feed",query:currentQuery.value?{q:currentQuery.value}:{}}));
function link(row:{id?:string;post_id?:string;version?:number},rating=false){return {name:"topic",params:{id:row.id||row.post_id},query:{...(currentQuery.value?{q:currentQuery.value}:{}),...(rating?{section:"rating"}:{}),...(row.post_id&&row.version?{v:String(row.version)}:{})}}}
function focusRating(){document.getElementById("rating")?.focus()}
function fail(e:unknown){if(e instanceof CommunityError&&e.code==="identity_changed")void session.restore();if(e instanceof CommunityError&&e.status===401){session.status="guest";session.message="请重新登录交流区。";mine.value=[];queue.value=[];answer.value=undefined}error.value=e instanceof Error?e.message:"操作失败，请重试。"}
let sequence=0;
const retryMore=ref(false);
async function retryRead(){
 if(busy.value||acting.value||!allowBatchChange())return;
 if(name.value==="feed"&&retryMore.value)await more();else await load();
}
async function load(){
 retryMore.value=false;
 if(privatePageName!==name.value){privatePageName=name.value;resetPrivatePages()}
 privateNext.value=null;
 const id=++sequence;citationChanged.value=false;error.value="";notice.value="";busy.value=true;topic.value=undefined;answer.value=undefined;
 try{
  if(name.value==="feed"){
   rows.value=[];cursor.value=null;search.value=currentQuery.value;
   const data=await api<{items:Topic[];next?:string}>(search.value?"search?q="+encodeURIComponent(search.value):"topics");
   if(id!==sequence)return;rows.value=data.items;cursor.value=data.next||null;
   if(!search.value)publicTipCount.value=data.items.length;
  }else if(name.value==="topic"){
   const data=await api<{item:Topic}>("topics?topic="+encodeURIComponent(String(route.params.id))+(route.query.v!==undefined?"&expected_version="+encodeURIComponent(String(route.query.v)):""));
   if(id!==sequence)return;topic.value=data.item;await nextTick();
   if(route.query.section==="rating"){const h=document.getElementById("rating");h?.focus();h?.scrollIntoView({block:"start"})}
  }else if(name.value==="edit"){
   editOrigin.value=undefined;draft.value={title:"",body:""};requestId.value=undefined;
   const data=await api<{item:Topic}>("draft?post="+encodeURIComponent(String(route.params.id)));
   if(id!==sequence)return;editOrigin.value=data.item;draft.value={title:data.item.title,body:data.item.body||""};
  }else if(name.value==="mine"){
   mine.value=[];const anchor=privatePages.value[privateIndex.value];
   const data=await api<{items:Topic[];next:string|null}>("mine"+(anchor?"?before="+encodeURIComponent(anchor):""));
   if(id!==sequence)return;mine.value=data.items;privateNext.value=data.next;
  }else if(name.value==="review"){
   queue.value=[];const anchor=privatePages.value[privateIndex.value];
   const data=await api<{items:Topic[];next:string|null}>("reviews"+(anchor?"?after="+encodeURIComponent(anchor):""));if(id!==sequence)return;
   privateNext.value=data.next;
   queue.value=data.items.map(x=>({...x,decision:"",scoreInput:undefined,rationale:"",publicRationale:false,authorFeedback:""}));
  }
  }catch(e){
   if(id===sequence){
    const enteredProtected=["mine","review"].includes(name.value);
    if(enteredProtected&&e instanceof CommunityError&&e.status===401&&session.status!=="member"){
     session.status="guest";session.message="";mine.value=[];queue.value=[];error.value="";
    }else{
     fail(e);if(name.value==="topic"&&route.query.v!==undefined&&e instanceof CommunityError&&e.status===409){citationChanged.value=true;error.value="这条引用来自旧版本。请重新检索；不会把新版正文当作原引用。"}
    }
   }
  }
 finally{if(id===sequence)busy.value=false}
}
watch(()=>route.fullPath,load,{immediate:true});
async function privatePage(direction:"next"|"previous"|"first"){
 if(busy.value||acting.value||!allowBatchChange())return;
 if(direction==="next"){
  if(!privateNext.value)return;
  privatePages.value=privatePages.value.slice(0,privateIndex.value+1);
  privatePages.value.push(privateNext.value);privateIndex.value++;
 }else if(direction==="previous")privateIndex.value=Math.max(0,privateIndex.value-1);
 else {privatePages.value=[null];privateIndex.value=0}
 await load();await nextTick();document.getElementById("batch-heading")?.focus();
}
function refreshIdentity(){session.restore();session.checkWorkspace()}
onMounted(()=>{refreshIdentity();void refreshUnread();window.addEventListener("focus",refreshIdentity);window.addEventListener("beforeunload",unloadDraft);window.addEventListener("community-notifications-changed",refreshUnread)});
onUnmounted(()=>{window.removeEventListener("focus",refreshIdentity);window.removeEventListener("beforeunload",unloadDraft);window.removeEventListener("community-notifications-changed",refreshUnread);removeLeaveGuard();clearDepartedDraft()});
watch(()=>session.status,value=>{if(value==="guest"){mine.value=[];queue.value=[];answer.value=undefined;uploadingPosts.value.clear();selectedUploadPosts.value.clear();resetPrivatePages()}if(value==="member")void refreshUnread();else unread.value=0});
watch(()=>route.name,()=>{if(["notifications","case-detail","help-detail"].includes(String(route.name)))void refreshUnread()});
async function workspaceLogin(){if(!allowBatchChange()||!confirm("将以站长（工作台所有者）身份进入，可审核投稿、管理成员和规则。只是浏览不需要进入。继续？")){return}acting.value=true;error.value="";try{await session.workspaceLogin();resetPrivatePages();mine.value=[];queue.value=[];answer.value=undefined;if(["mine","review","edit"].includes(name.value))await load();notice.value="已以站长身份进入；仅浏览公开内容不需要登录。"}catch(e){fail(e)}finally{acting.value=false}}

async function find(){const q=search.value.trim();if(name.value==="feed"&&q===currentQuery.value)return load();await router.push({name:"feed",query:q?{q}:{}})}
async function more(){
 if(!cursor.value||busy.value)return;busy.value=true;error.value="";retryMore.value=false;const id=sequence;
 try{const data=await api<{items:Topic[];next?:string}>("topics?before="+encodeURIComponent(cursor.value));if(id!==sequence)return;rows.value.push(...data.items);cursor.value=data.next||null}catch(e){if(id===sequence){retryMore.value=true;fail(e)}}finally{if(id===sequence)busy.value=false}
}
async function login(){acting.value=true;error.value="";try{await session.login(token.value.trim());token.value="";resetPrivatePages();if(["mine","review","edit"].includes(name.value))await load();notice.value=session.message}catch(e){fail(e)}finally{acting.value=false}}
async function logout(){
 if(uploadingPosts.value.size){if(!confirm("已有附件可能提交成功。退出后请重新登录查看投稿确认；本机文件选择会清除。继续退出？"))return}
 else if(!allowBatchChange())return;
 acting.value=true;try{await session.logout();draft.value={title:"",body:""};editOrigin.value=undefined;mine.value=[];queue.value=[];answer.value=undefined;uploadingPosts.value.clear();selectedUploadPosts.value.clear();if(["mine","review","edit"].includes(name.value))await router.push("/")}catch(e){fail(e)}finally{acting.value=false}
}
async function submit(){
 acting.value=true;error.value="";requestId.value??=crypto.randomUUID();
 try{
  const editing=name.value==="edit";if(editing&&!editOrigin.value)throw Error("请先重新读取你的原稿。");
  await api(editing?"revise":"posts","POST",{request_id:requestId.value,...draft.value,...(editing?{post_id:editOrigin.value!.id,version:editOrigin.value!.version}:{})});
  draft.value={title:"",body:""};requestId.value=undefined;editOrigin.value=undefined;
  if(["write","edit"].includes(name.value)){await router.push("/mine");notice.value=editing?"改稿已保存，等待重新审核。":"已提交，等待审核。"}else notice.value="投稿已提交，等待审核。";
 }catch(e){fail(e)}finally{acting.value=false}
}
async function withdraw(row:Topic){
 if(uploadingPosts.value.size||busy.value)return;
 if(!confirm("撤回后，公开列表、搜索和原帖链接将不再提供此内容。确定撤回？"))return;
 acting.value=true;try{await api("withdraw","POST",{post_id:row.id,version:row.version});await load();notice.value="投稿已撤回。"}catch(e){fail(e)}finally{acting.value=false}
}
async function review(row:ReviewRow){
 acting.value=true;error.value="";
 try{
  if(!row.decision||!Number.isInteger(row.scoreInput)||row.scoreInput!<0||row.scoreInput!>100)throw Error("请选择审核决定，填写0–100的整数分数。");
  if(row.decision==="yes"&&row.scoreInput!<60)throw Error("公开发布至少需要60分。");
  if(row.decision==="no"&&!row.authorFeedback.trim())throw Error("请填写给投稿人的修改建议。");
  await api("reviews","POST",{post_id:row.id,version:row.version,publish:row.decision==="yes",score:row.scoreInput,rationale:row.rationale,public_rationale:row.publicRationale,author_feedback:row.authorFeedback});
  queue.value=queue.value.filter(x=>x.id!==row.id);notice.value=row.decision==="yes"?"已发布。":"已退回。";
 }catch(e){fail(e)}finally{acting.value=false}
}
const retryPending=ref(false);
let retryTimer:ReturnType<typeof setTimeout>|undefined;
function cancelWait(){clearTimeout(retryTimer);retryPending.value=false}
function scheduleRetry(){
 if(acting.value||retryPending.value||answer.value?.reason_code!=="model_busy")return;
 retryPending.value=true;
 retryTimer=setTimeout(()=>{
  retryPending.value=false;
  if(name.value==="ask"&&session.status==="member"&&!acting.value)void ask()
 },5000)
}
watch([question,terms,()=>route.fullPath,()=>session.status],cancelWait,{flush:"sync"});
watch([question,terms],()=>{
 if(answer.value||acting.value){answer.value=undefined;notice.value="问题或检索词已修改，请重新查找原文依据。"}
},{flush:"sync"});
onUnmounted(cancelWait);
async function ask(){
 cancelWait();
 if(acting.value)return;
 acting.value=true;error.value="";notice.value="";answer.value=undefined;
 const submittedQuestion=question.value,submittedTerms=terms.value;
 const id=sequence, current=()=>id===sequence&&name.value==="ask"&&session.status==="member"&&question.value===submittedQuestion&&terms.value===submittedTerms;
 let finished=false;
 try{
  const payload={question:submittedQuestion,keywords:keywords(submittedQuestion,submittedTerms)};
  void api<Answer>("ask","POST",{...payload,preview_only:true}).then(r=>{
   if(!finished&&current()&&r.evidence.length)answer.value=r
  }).catch(()=>{ /* Optional preview; final request reports errors. */ });
  const result=await api<Answer>("ask","POST",payload);
  if(current()){
   finished=true;answer.value=result;
   if(result.reason_code==="source_changed"){
    const refreshed=await api<Answer>("ask","POST",{...payload,preview_only:true});
    if(current()&&refreshed.evidence.length)answer.value={...refreshed,mode:"keyword",reason:"原引用已变化。以下是重新查到的公开原文，不是 AI 结论。"}
    else if(current())answer.value={mode:"no_evidence",reason:"原引用已失效。已重新检索，目前没有可展示的公开原文。",evidence:[]}
   }
  }
 }catch(e){if(current()||(e instanceof CommunityError&&e.status===401))fail(e)}finally{finished=true;acting.value=false}
}
function state(value?:string){return ({pending:"待审核",published:"已公开",rejected:"已退回",withdrawn:"已撤回"} as Record<string,string>)[value||""]||value}
function scoreClass(score?:number){return score==null?"unknown":score>=80?"high":score>=60?"pass":"low"}
</script>

<template>
 <a class="skip" href="#main">跳到正文</a>
 <header class="topbar">
  <a class="brand" href="/#/workspace"><span class="seal">时</span><strong>时列</strong><span class="brand-sub">工作技巧交流区</span></a>
  <div class="account">
   <template v-if="session.status==='member'">
    <span id="sessionStatus" role="status">{{session.owner?'站长身份已登录 · 可审核':'已登录交流区'}}</span>
    <button class="quiet" :disabled="acting" @click="logout">退出</button>
   </template>
   <template v-else>
    <span id="sessionStatus" role="status">{{session.status==='checking'?'正在确认登录方式…':session.message||'游客浏览 · 无需登录'}}</span>
    <button v-if="session.workspaceAvailable" class="quiet" :disabled="acting" title="以工作台所有者身份进入，可审核投稿、管理成员和规则" @click="workspaceLogin">以站长身份进入</button>
    <a v-else-if="session.status==='guest'" class="quiet" href="/#/login" target="_blank" rel="noopener">登录工作台</a>
    <details class="login"><summary>有邀请凭据？</summary><form id="auth" @submit.prevent="login"><label>一次性邀请凭据<input :disabled="acting" v-model="token" type="password" required minlength="40" maxlength="128" autocomplete="off"></label><button :disabled="acting">登录交流区</button></form></details>
   </template>
  </div>
 </header>
 <div class="workspace">
  <aside>
    <p class="nav-label">工作方法</p>
    <nav aria-label="交流区导航">
     <RouterLink to="/" :class="{selected:name==='feed'||name==='topic'}">浏览技巧</RouterLink>
     <RouterLink v-if="publicTipCount!==0||name==='ask'" to="/ask" :class="{selected:name==='ask'}">问 AI</RouterLink>
     <RouterLink to="/questions" :class="{selected:['questions','question-new','question-detail'].includes(name)}">问大家</RouterLink>
     <RouterLink to="/help-requests" :class="{selected:['help-requests','help-new','help-edit','help-detail','case-detail','my-participation','help-review'].includes(name)}">求助与协作</RouterLink>
    <RouterLink v-if="session.status==='member'&&session.role==='moderator'" to="/question-review" :class="{selected:name==='question-review'}">问题复核</RouterLink>
    <RouterLink v-if="session.status==='member'&&session.role==='moderator'" to="/question-reply-review" :class="{selected:name==='question-reply-review'}">回复复核</RouterLink>
    <RouterLink v-if="session.status==='member'&&session.role==='moderator'" to="/admin/members" :class="{selected:name==='admin-members'}">成员治理</RouterLink>
    <RouterLink v-if="session.status==='member'&&session.role==='moderator'" to="/admin/content-policy" :class="{selected:name==='admin-content-policy'}">关键词规则</RouterLink>
    <RouterLink v-if="session.status==='member'&&session.role==='moderator'" to="/support/access" :class="{selected:name==='support-access'}">支持授权</RouterLink>
    <RouterLink v-if="session.status==='member'" to="/notifications" :class="{selected:name==='notifications'}">协作通知<span v-if="unread" aria-label="未读通知数">{{unread}}</span></RouterLink>
    <RouterLink to="/mine" :class="{selected:name==='mine'}">我的投稿</RouterLink>
    <RouterLink v-if="session.status==='member'&&session.role==='moderator'" to="/review" :class="{selected:name==='review'}">审核工作台</RouterLink>
   </nav>
   <div v-if="(name==='feed'&&(publicTipCount??0)>0)||name==='topic'" class="sidebar-note"><b>看方法，也看依据。</b><p>评分满分100，60分及格。分数不是成功率，请同时核对原始来源和适用条件。</p></div>
   <a class="back-workspace" href="/#/workspace">← 返回工作台</a>
  </aside>
  <main id="main">
   <InviteMembers v-if="name==='review' && session.status==='member' && session.owner" />
   <div class="breadcrumbs"><a href="/#/workspace">工作台</a><span>/</span><RouterLink to="/">技巧交流区</RouterLink><template v-if="name!=='feed'"><span>/</span><span>{{titles[name]}}</span></template></div>
   <header v-if="!['topic','question-detail','help-detail','case-detail'].includes(name)" class="page-title"><div><h1 id="batch-heading" tabindex="-1">{{titles[name]}}</h1><p v-if="name==='feed'">{{feedSubtitle}}</p><p v-else-if="name==='ask'">从已公开的技巧里找依据，引用可以回到原帖。</p><p v-else-if="name==='review'">按投稿时间从早到晚审核，每批最多20条；返回首批可读取新增或重新送审的内容。</p><p v-else-if="name==='write'">写清楚怎么做、适合谁，以及如何判断做对了。</p></div><RouterLink v-if="name==='feed'&&(publicTipCount??0)>0" class="primary" to="/write">＋ 写技巧</RouterLink><RouterLink v-else-if="name!=='feed'&&!['questions','question-new','help-requests','help-new','my-participation','help-review'].includes(name)" class="quiet" :to="back">← 返回主题列表</RouterLink></header>
   <p v-if="notice" class="notice" role="status">{{notice}}</p>
    <div v-if="error" class="error" role="alert"><p>{{error}}</p><button v-if="['feed','topic','mine','review'].includes(name)&&!citationChanged&&!( ['mine','review'].includes(name)&&session.status==='guest')" class="quiet" :disabled="busy||acting" @click="retryRead">{{retryMore?'重试加载更多':'重新读取'}}</button><RouterLink v-if="citationChanged" class="quiet" to="/ask">重新检索依据</RouterLink></div>
    <RouterView v-if="['questions','question-new','question-detail','question-review','question-reply-review','help-requests','help-new','help-edit','help-detail','case-detail','my-participation','help-review','notifications','admin-members','admin-content-policy','support-access'].includes(name)" />
    <template v-if="name==='feed'">
     <p v-if="busy&&!rows.length" role="status">正在读取公开技巧…</p>
     <section v-else-if="communityEmpty" class="empty community-wait" aria-label="交流区筹备说明">
      <p class="eyebrow">公开技巧尚未开放</p>
      <h2>交流区还在筹备，这里暂时没有公开的用户技巧。</h2>
      <p>不用官方示例、内部测试帖或空评分充数。你可以先回工作台，把一件想做的事拆成第一步；受邀成员仍可从右上角登录。</p>
      <a class="primary" href="/#/workspace">返回工作台，开始 AI 共创</a>
     </section>
     <template v-else-if="!busy&&!error">
      <form id="lookup" class="search" @submit.prevent="find"><label class="sr-only" for="query">搜索工作技巧</label><input id="query" v-model="search" type="search" maxlength="120" placeholder="搜索工具、任务或遇到的问题…"><button :disabled="busy">搜索</button></form>
      <div class="list-heading"><span>{{currentQuery?'搜索结果':'公开主题'}}</span><span>审核分 / 100</span></div>
      <section id="feed" :aria-busy="busy" aria-label="公开主题">
       <article v-for="row in rows" :key="row.id" class="topic-row"><div><RouterLink class="topic-title" :to="link(row)">{{row.title}}</RouterLink><p v-if="row.excerpt" class="excerpt">{{row.excerpt}}</p><p v-else class="row-hint">打开原帖，查看步骤与来源</p></div><RouterLink class="score" :class="scoreClass(row.score)" :to="link(row,true)" aria-label="查看审核分与公开依据">{{row.score??'—'}}</RouterLink></article>
      </section>
      <div v-if="!rows.length" class="empty"><h2>没有找到匹配的技巧</h2><p>换一个关键词，或返回浏览全部公开主题。</p><button @click="search='';find()">清除搜索，浏览全部</button></div>
      <div class="list-footer"><span>{{rows.length? '已显示 '+rows.length+' 条':''}}{{currentQuery&&rows.length===20?' · 搜索最多返回20条，请缩小关键词范围。':''}}</span><button v-if="cursor" id="more" :disabled="busy" @click="more">{{busy?'读取中…':'加载更多'}}</button></div>
     </template>
    </template>
   <template v-else-if="name==='topic'">
    <RouterLink class="quiet back-list" :to="back">← 返回主题列表</RouterLink>
    <p v-if="busy" role="status">正在读取原帖…</p>
    <article v-if="topic" class="reader"><header><p class="eyebrow">工作技巧 · 已公开</p><h1>{{topic.title}}</h1><a class="rating-jump" href="#rating" @click.prevent="focusRating()">审核分 {{topic.score}} / 100 · 查看依据 ↓</a></header><PlainText :text="topic.body||''"/>
     <section class="rating-section"><h2 id="rating" tabindex="-1">审核依据</h2><p>审核分：<strong :class="scoreClass(topic.score)">{{topic.score}} / 100</strong>。60分及格；评分不是成功率或安全保证。</p><template v-if="topic.review"><PlainText :text="topic.review.rationale"/><p class="muted">审核记录时间：{{new Date(topic.review.reviewed_at).toLocaleString('zh-CN')}}</p></template><p v-else>尚无与当前版本对应、获准公开的审核依据。请结合原始来源判断，不要只凭分数操作。</p></section>
     <section v-if="topic.files?.length"><h2>随帖附件</h2><ul><li v-for="file in topic.files" :key="file.id"><a :href="'/api/community/download?file='+encodeURIComponent(file.id)">{{file.filename}} · {{Math.ceil(file.bytes/1024)}} KB</a></li></ul></section>
    </article>
   </template>
   <form v-else-if="['write','edit'].includes(name)" v-show="name!=='edit'||session.status==='member'" id="draft" class="editor" @submit.prevent="submit">
    <p v-if="name==='edit'" class="muted">提交改稿后会重新审核；已公开的内容将暂时从列表和搜索中撤下。旧版本保留，旧分数不会沿用。</p><p v-if="name==='edit'&&editOrigin?.author_feedback" class="author-note">上次审核建议：{{editOrigin.author_feedback}}</p><label>技巧标题<input :disabled="acting||busy" v-model="draft.title" required maxlength="120" @input="requestId=undefined" placeholder="用什么工具，完成什么事？"></label>
    <label>方法正文<textarea :disabled="acting||busy" v-model="draft.body" required maxlength="20000" rows="14" @input="requestId=undefined" placeholder="适用条件&#10;&#10;操作步骤&#10;&#10;如何检查结果&#10;&#10;原始来源链接与注意事项"></textarea></label>
    <p class="muted">链接会在原帖中直接打开。提交文字后，可在“我的投稿”添加附件并查看待检状态。请勿粘贴密码、客户资料或其他隐私信息。</p><div class="form-actions"><button :disabled="acting||busy">{{acting?'提交中…':name==='edit'?'保存并重新送审':'提交审核'}}</button><RouterLink class="quiet" :to="name==='edit'?'/mine':'/'">取消，返回列表</RouterLink></div>
   </form>
   <section v-else-if="guestLocked" class="empty community-wait guest-gate" aria-label="成员登录提示">
    <p class="eyebrow">仅认证成员可用</p>
    <h2>{{name==='mine'?'登录后可查看自己的投稿':'登录后可进入审核工作台'}}</h2>
    <p>只是浏览公开技巧不用登录。受邀成员请从右上角用一次性邀请凭据登录；工作台所有者可选择“以站长身份进入”，进入后可审核和管理社区。</p>
    <a class="quiet" href="/">← 返回浏览技巧</a>
   </section>
   <template v-else-if="name==='mine'">
    <details v-if="session.status==='member'&&session.recoveryId"><summary>我的成员编号</summary><p><code>{{session.recoveryId}}</code></p><p>退出前可保存编号。需要重新登录时，通过原联系方式联系邀请人补发登录码。编号本身不能登录。</p></details>
    <p v-if="busy" role="status">正在读取投稿…</p>
    <div v-else-if="!mine.length&&!error" class="empty">
     <h2>{{privateIndex===0?'还没有投稿':'本批已无投稿'}}</h2>
     <RouterLink v-if="privateIndex===0" class="primary" to="/write">分享第一个方法</RouterLink>
     <p v-else>列表可能发生了变化，可以返回首批重新读取。</p>
    </div>
    <section id="mineRows">
     <article v-for="row in mine" :key="row.id" class="mine-row mine-with-attachments">
      <div class="mine-row-head"><div><RouterLink v-if="row.state==='published'" class="topic-title" :to="link(row)">{{row.title}}</RouterLink><strong v-else>{{row.title}}</strong><p class="muted">{{state(row.state)}}</p><p v-if="row.author_feedback" class="author-note">审核反馈：{{row.author_feedback}}</p></div>
       <div class="mine-actions"><RouterLink v-if="!row.attachment_status?.length&&['pending','rejected','published'].includes(row.state||'')" class="quiet" :to="{name:'edit',params:{id:row.id}}">修改并送审</RouterLink>
       <button v-if="['published','pending'].includes(row.state||'')" class="quiet" :disabled="acting||busy||uploadingPosts.size>0" @click="withdraw(row)">撤回投稿</button></div>
      </div>
      <AttachmentUpload :post-id="row.id" :version="row.version" :state="row.state" :files="row.attachment_status||[]" :disabled="acting||busy" @status="attachmentStatus(row.id,$event)" @changed="attachmentChange(row.id,$event)" @failed="fail"/>
     </article>
    </section>
   </template>
   <section v-else-if="name==='review'" id="queue">
    <p v-if="busy" role="status">正在读取待审投稿…</p>
    <div v-else-if="!queue.length&&!error" class="empty"><h2>本批没有待审核投稿</h2><p>这里只显示你有权审核、且不是由你提交的待审内容。可以查看下一批，或刷新首批。</p></div>
    <form v-for="row in queue" :key="row.id" class="review-form" @submit.prevent="review(row)">
     <h2>{{row.title}}</h2><PlainText :text="row.body||''"/>
     <section class="review-files" :aria-labelledby="'review-files-'+row.id">
      <h3 :id="'review-files-'+row.id">投稿附件</h3>
      <p v-if="!Array.isArray(row.attachment_status)">未取得附件清单，请刷新后再核对。</p>
      <p v-else-if="!row.attachment_status.length">此版本没有附件。</p>
      <template v-else>
       <ul role="list">
        <li v-for="file in row.attachment_status" :key="file.id">
         <bdi>{{file.filename}}</bdi>
         <span>{{file.bytes}} 字节 · {{reviewScanLabel(file.scan_state)}}</span>
        </li>
       </ul>
       <p>这里仅列文件信息，不提供预览或下载。扫描结果不代表内容已核实。</p>
      </template>
     </section>
     <div class="review-fields">
      <label>审核决定<select v-model="row.decision" required><option value="" disabled>请选择，不会自动发布</option><option value="yes">发布</option><option value="no">退回</option></select></label>
      <label>审核分<input v-model.number="row.scoreInput" type="number" min="0" max="100" step="1" required></label>
     </div>
     <label>审核依据<textarea name="rationale" v-model="row.rationale" rows="3" required maxlength="2000"></textarea></label>
     <label>给投稿人的反馈（仅投稿人和审核员可见）<textarea name="author_feedback" v-model="row.authorFeedback" rows="3" maxlength="2000" :required="row.decision==='no'"></textarea></label>
     <label class="check"><input v-model="row.publicRationale" type="checkbox">我确认这段审核依据可对所有读者公开</label>
     <button :disabled="acting">确认审核</button>
    </form>
   </section>
   <form v-else-if="name==='ask'" id="ask" class="editor" @submit.prevent="ask"><label>你想完成什么？<textarea v-model="question" required maxlength="240" rows="3" placeholder="描述任务，也可以说明手头使用的工具。"></textarea></label><details><summary>调整检索词（可选）</summary><p v-if="autoTerms.length" class="muted">自动提取：{{autoTerms.join("、")}}</p><label>手动检索词（留空则自动，最多5个，用逗号分隔）<input v-model="terms" maxlength="204" :disabled="acting"></label><button v-if="autoTerms.length&&!terms" class="quiet" type="button" :disabled="acting" @click="terms=autoTerms.join('，')">用自动词开始编辑</button><button v-if="terms" class="quiet" type="button" :disabled="acting" @click="terms=''">恢复自动选词</button></details><p class="muted">仅将你的问题和候选公开帖片段发送给配置的模型，不读取私有知识库。</p><button :disabled="acting">{{acting?'正在查找并整理依据…':'查找并总结'}}</button><section v-if="answer" id="answer" aria-live="polite"><h2>{{answer.mode==='keyword_preview'?(acting?'先看关键词原文 · AI 正在整理':'关键词原文') :answer.mode==='ai_summary'?'AI 总结 · 附原文依据':answer.mode==='ai_evidence'?'AI 选出的相关原文':answer.mode==='no_evidence'?'没有足够的公开依据':'关键词参考（未生成 AI 结果）'}}</h2><p v-if="answer.reason" class="muted">{{answer.reason}}</p><template v-if="answer.reason_code==='model_busy'&&!acting"><button v-if="!retryPending" type="button" class="quiet" @click="scheduleRetry">5 秒后再试一次 AI</button><button v-else type="button" class="quiet" @click="cancelWait">取消等待</button><span class="muted"> 等待期间仍可查看下方原文，不会连续重试。</span></template><p v-if="answer.mode==='no_evidence'&&answer.reason_code!=='empty_corpus'">换个说法或调整检索词。没有依据时不会编造答案。</p><GroundedSummary :answer="answer" :source-link="link"/><blockquote v-for="(item,i) in answer.evidence" :key="i" v-show="!sourceOrderEvidence(answer,i)"><p v-if="answer.summary?.length" class="muted">原文 [{{i+1}}]</p><PlainText :text="item.quote"/><RouterLink :to="link(item)">查看《{{item.title}}》 →</RouterLink></blockquote></section></form>
    <nav v-if="session.status==='member'&&(name==='mine'||name==='review')" id="pageControls" class="batch-controls" :aria-label="name==='mine'?'投稿分页':'审核分页'">
    <p role="status">第 {{privateIndex+1}} 批 · 每批最多 {{name==='mine'?30:20}} 条</p>
    <div><button class="quiet" :disabled="busy||acting" @click="privatePage('first')">{{privateIndex===0?'刷新本批':'返回首批'}}</button><button class="quiet" :disabled="busy||acting||privateIndex===0" @click="privatePage('previous')">上一批</button><button class="quiet" :disabled="busy||acting||!privateNext" @click="privatePage('next')">下一批</button></div>
   </nav>
  </main>
 </div>
</template>

<style scoped>
.review-files{border-block-start:1px solid var(--line);padding-block-start:14px}
.review-files h3{font-size:1.1rem;margin:0}
.review-files p,.review-files li span{color:var(--muted);font-size:1rem}
.review-files p{margin:.4rem 0 0}
.review-files ul{list-style:none;padding:0;margin:.25rem 0 0}
.review-files li{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:baseline;gap:.25rem 1rem;padding:.55rem 0;border-block-end:1px solid var(--line)}
.review-files bdi{overflow-wrap:anywhere}
.review-files li span{font-variant-numeric:tabular-nums}
@media(max-width:680px){.review-files li{grid-template-columns:minmax(0,1fr);gap:0}}
.community-wait{margin-top:6px;padding:42px 0 46px}
.community-wait .eyebrow{color:var(--accent);font-weight:650;letter-spacing:.04em;margin-bottom:12px}
.community-wait h2{max-width:22em;font-size:clamp(24px,2.6vw,34px);line-height:1.35;letter-spacing:-.01em;margin-bottom:15px}
.community-wait p:not(.eyebrow){max-width:38em;line-height:1.85;margin-bottom:24px}
.community-wait .primary{margin-top:2px}
</style>
