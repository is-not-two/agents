<script setup lang="ts">
import {computed,nextTick,onUnmounted,ref,watch} from "vue";
import {onBeforeRouteLeave,onBeforeRouteUpdate,useRoute,useRouter} from "vue-router";
import {api,CommunityError} from "./api";
import {useCommunity} from "./store";
import PlainText from "./PlainText.vue";
import {useQuestionDiscussion,type DiscussionQuestion} from "./useQuestionDiscussion";

type Question=DiscussionQuestion&{title?:string;body?:string;excerpt?:string;created_at:string;question_id?:string};
type Submission={request_id:string;body:string;title:string};
type ReviewRow=Question&{decision:""|"publish"|"hide";reason:string};
type ReviewSubmission={targetId:string;endpoint:string;data:{question_id?:string;reply_id?:string;expected_version:number;publish:boolean;reason:string;request_id:string}};
const route=useRoute(),router=useRouter(),session=useCommunity();
const loading=ref(false),sending=ref(false),enabled=ref<boolean|null>(null),error=ref(""),rows=ref<Question[]>([]),item=ref<Question>();
const next=ref<string|null>(null),body=ref(""),title=ref(""),requestId=ref(""),uncertain=ref(false),lastPayload=ref<Submission>();
const reviewRows=ref<ReviewRow[]>([]),reviewAttempt=ref<ReviewSubmission>(),reviewNotice=ref("");
const composing=computed(()=>route.name==="question-new"),detail=computed(()=>route.name==="question-detail");
const replyReviewing=computed(()=>route.name==="question-reply-review");
const reviewing=computed(()=>route.name==="question-review"||replyReviewing.value);
const reviewEndpoint=computed(()=>replyReviewing.value?"question-reply-reviews":"question-reviews");
const {replies,replyBody,replyLoading,replySending,replyError,replyNotice,replyNext,replyUncertain,reopenReason,
 resolutionSending,resolutionAttempt,discussionBusy,discussionDirty,replyChanged,sendReply,loadReplies,
 mutate,refreshDiscussion,retryResolution,editReplyAfterUncertain,clearDiscussionDraft}=useQuestionDiscussion(computed(()=>detail.value?String(route.params.id):""),item,()=>load());
const dirty=computed(()=>!!body.value||!!title.value||uncertain.value||!!reviewAttempt.value||reviewRows.value.some(x=>x.reason||x.decision)||discussionDirty.value);
let generation=0,draftOwner="",active=true;
function heading(q:Question){return q.title?.trim()||(q.body||q.excerpt||"问题").split("\n")[0].slice(0,80)}
function date(value:string){return new Date(value).toLocaleString("zh-CN",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"})}
function changed(){if(!uncertain.value)requestId.value="";if(!draftOwner&&session.memberId)draftOwner=session.memberId}
function clearDraft(){body.value="";title.value="";requestId.value="";lastPayload.value=undefined;uncertain.value=false;draftOwner=""}
function fail(e:unknown){error.value=e instanceof Error?e.message:"暂时无法完成，请重试。";if(e instanceof CommunityError&&(e.status===401||e.code==="identity_changed"))void session.restore()}
async function load(more=false){
 const id=++generation;loading.value=true;error.value="";
 if(!more){item.value=undefined;rows.value=[];reviewRows.value=[];next.value=null}
 try{
  const status=await api<{enabled:boolean}>("questions-status");if(id!==generation)return;
  enabled.value=status.enabled;if(!status.enabled||composing.value)return;
  if(reviewing.value){
   const result=await api<{items:Question[];next:string|null}>(reviewEndpoint.value+(more&&next.value?"?before="+encodeURIComponent(next.value):""));
   if(id===generation){const fresh=result.items.map(x=>({...x,decision:"" as const,reason:""}));reviewRows.value=more?[...reviewRows.value,...fresh.filter(x=>!reviewRows.value.some(old=>old.id===x.id))]:fresh;next.value=result.next}
  }else if(detail.value){
   const result=await api<{item:Question}>("questions/"+encodeURIComponent(String(route.params.id)));
   if(id===generation)item.value=result.item;
  }else{
   const result=await api<{items:Question[];next:string|null}>("questions"+(more&&next.value?"?before="+encodeURIComponent(next.value):""));
   if(id===generation){rows.value=more?[...rows.value,...result.items.filter(x=>!rows.value.some(old=>old.id===x.id))]:result.items;next.value=result.next}
  }
 }catch(e){if(id===generation)fail(e)}finally{if(id===generation)loading.value=false}
}
async function send(){
 if(sending.value||enabled.value!==true||session.status!=="member")return;
 if(!body.value.trim()){error.value="请先写下你的问题。";return}
 const member=session.memberId;draftOwner=member;sending.value=true;error.value="";
 const payload=uncertain.value&&lastPayload.value?lastPayload.value:{request_id:requestId.value||crypto.randomUUID(),body:body.value,title:title.value};
 requestId.value=payload.request_id;lastPayload.value=payload;
 try{
  const result=await api<{id:string;visibility:string;replayed:boolean}>("questions","POST",payload);
  if(!active||member!==session.memberId)return;
  clearDraft();sending.value=false;await router.push({name:"question-detail",params:{id:result.id},query:{sent:"1"}});
 }catch(e){
  if(!active||member!==session.memberId)return;
  uncertain.value=!(e instanceof CommunityError)||e.status>=500&&e.code!=="policy_unavailable";
  fail(e);
 }finally{sending.value=false}
}
function editAfterUncertain(){
 if(confirm("上次请求可能已经发送成功。放弃确认后修改并再次发送，可能出现重复问题。仍要编辑？")){uncertain.value=false;requestId.value="";lastPayload.value=undefined}
}
async function review(row:ReviewRow){
 if(sending.value)return;
 if(!reviewAttempt.value&&(!row.decision||!row.reason.trim())){error.value="请选择处理结果，并填写复核理由。";return}
 const member=session.memberId,path=route.fullPath;
 const payload=reviewAttempt.value||{targetId:row.id,endpoint:reviewEndpoint.value,data:{[replyReviewing.value?"reply_id":"question_id"]:row.id,expected_version:row.version,publish:row.decision==="publish",reason:row.reason,request_id:crypto.randomUUID()}};
 sending.value=true;error.value="";reviewNotice.value="";reviewAttempt.value=payload;
 try{
  await api(payload.endpoint,"POST",payload.data);
  if(!active||member!==session.memberId||path!==route.fullPath)return;
  reviewAttempt.value=undefined;reviewRows.value=reviewRows.value.filter(x=>x.id!==payload.targetId);
  reviewNotice.value=payload.data.publish?"已通过复核，现在可以公开查看。":"已设为不公开，作者仍能查看自己的内容。";
 }catch(e){
  if(!active||member!==session.memberId||path!==route.fullPath)return;
  if(e instanceof CommunityError&&e.status<500)reviewAttempt.value=undefined;
  fail(e);
 }finally{sending.value=false}
}
function retryRead(){if(!dirty.value||confirm("重新读取会放弃尚未提交的填写。继续？")){reviewAttempt.value=undefined;void load()}}
function mayLeave(){
 if(sending.value||discussionBusy.value){error.value="正在确认操作结果，请稍候。";return false}
 if(dirty.value&&!confirm("还有未提交的输入或未确认的操作，离开会放弃。继续？"))return false;
 if(dirty.value){clearDraft();clearDiscussionDraft();reviewAttempt.value=undefined}
 return true;
}
onBeforeRouteLeave(mayLeave);onBeforeRouteUpdate(mayLeave);
function beforeUnload(e:BeforeUnloadEvent){if(dirty.value||sending.value||discussionBusy.value){e.preventDefault();e.returnValue=""}}
window.addEventListener("beforeunload",beforeUnload);
onUnmounted(()=>{active=false;generation++;window.removeEventListener("beforeunload",beforeUnload)});
watch(()=>route.fullPath,()=>{void load()},{immediate:true});
watch(()=>session.memberId,(id,old)=>{
 if(id&&draftOwner&&id!==draftOwner){clearDraft();error.value="已切换成员，上一位成员的输入已清除。"}
 if(id!==old&&(detail.value||reviewing.value)){item.value=undefined;reviewRows.value=[];reviewAttempt.value=undefined;void load()}
});
watch(()=>session.logoutEpoch,()=>{clearDraft();item.value=undefined;reviewRows.value=[];reviewAttempt.value=undefined;void load()});
watch(()=>session.status,(status)=>{if(status!=="member"&&(detail.value||reviewing.value)){item.value=undefined;reviewRows.value=[];reviewAttempt.value=undefined;void load()}});
async function more(){if(!loading.value&&next.value){await load(true);await nextTick()}}
</script>

<template>
 <section class="questions-view" :aria-busy="loading||sending">
  <div class="question-tools"><RouterLink v-if="detail||composing||reviewing" class="quiet" :to="{name:'questions'}">← 返回大家的问题</RouterLink><RouterLink v-if="!composing&&!reviewing&&enabled" class="primary" :to="{name:'question-new'}">提个问题</RouterLink></div>
  <p v-if="error" class="error" role="alert">{{error}}</p>
  <p v-if="loading&&!rows.length&&!item" role="status">正在读取…</p>
  <div v-if="enabled===false" class="empty"><h2>免费提问暂未开放</h2><p>当前仍可浏览工作技巧。提问服务开放后，你可以在这里直接发送问题。</p><RouterLink to="/">浏览工作技巧</RouterLink></div>
  <template v-else-if="reviewing&&enabled">
   <p class="muted">这里只显示需要复核且不是你本人发送的{{replyReviewing?'回复':'问题'}}。请核对完整上下文，不只看命中的词语。</p>
   <p v-if="reviewNotice" class="notice" role="status">{{reviewNotice}}</p>
   <p v-if="reviewAttempt&&!sending" role="status">上次审核结果尚未确认，请重试原请求，不会重复审核。</p>
   <form v-for="row in reviewRows" :key="row.id" class="review-form" @submit.prevent="review(row)">
    <RouterLink v-if="replyReviewing&&row.question_id" :to="{name:'question-detail',params:{id:row.question_id}}">查看回复所对应的问题</RouterLink>
    <h2>{{heading(row)}}</h2><PlainText :text="row.body||''" /><p class="muted">{{date(row.created_at)}} · 版本 {{row.version}}</p>
    <label>复核结果<select v-model="row.decision" required :disabled="sending||!!reviewAttempt"><option value="">请选择</option><option value="publish">通过并公开</option><option value="hide">不公开</option></select></label>
    <label>复核理由<textarea v-model="row.reason" required maxlength="2000" rows="3" :disabled="sending||!!reviewAttempt"></textarea></label>
    <button :disabled="sending||!!reviewAttempt&&reviewAttempt.targetId!==row.id">{{sending?'正在提交…':reviewAttempt?'重试确认审核结果':'提交复核'}}</button>
   </form>
   <div v-if="!loading&&!reviewRows.length&&!error" class="empty"><h2>本批没有需要复核的{{replyReviewing?'回复':'问题'}}</h2><p>{{replyReviewing?'回复通过独立复核后公开。':'新问题正常通过检查后会直接公开，不会全部进入这里。'}}</p><button class="quiet" @click="load()">刷新首批</button></div>
   <button v-if="next" class="quiet" :disabled="loading||sending" @click="more">读取下一批</button>
  </template>
  <form v-else-if="composing&&enabled" class="editor question-editor" @submit.prevent="send">
   <p class="question-intro">把你卡住的地方说出来。不必先整理成完整方案。</p>
   <label for="question-body">你的问题<textarea id="question-body" v-model="body" required maxlength="20000" rows="9" :disabled="sending||uncertain" aria-describedby="question-help" placeholder="想做什么？哪里和预期不同？可以补充已经试过的方法。" @input="changed"></textarea></label>
   <p id="question-help" class="muted">正常内容检查通过后立即公开。请勿填写密码、客户名单或其他隐私资料。</p>
   <details><summary>补充标题（可选）</summary><label for="question-title" class="sr-only">问题标题</label><input id="question-title" v-model="title" maxlength="120" :disabled="sending||uncertain" @input="changed"></details>
   <p v-if="session.status!=='member'" class="muted">发送前请通过页面上方登录交流区，输入内容会保留。</p>
   <p v-if="uncertain" role="status">尚未确认上次请求是否成功。可以用同一发送编号重试，不会重复创建问题。</p>
   <div class="form-actions"><button :disabled="sending||session.status!=='member'">{{sending?'正在确认发送…':uncertain?'重试确认发送结果':'发送问题'}}</button><button v-if="uncertain" type="button" class="quiet" :disabled="sending" @click="editAfterUncertain">放弃确认并编辑</button></div>
  </form>
  <article v-else-if="detail&&item" class="reader question-detail">
   <p v-if="item.visibility==='pending'" class="notice" role="status">问题已收到，正在复核。目前尚未公开，仅你可查看。</p>
   <p v-else-if="item.visibility==='hidden'" class="notice" role="status">此问题已隐藏，目前仅你可查看。</p>
   <p v-else-if="route.query.sent==='1'" class="notice" role="status">问题已发送并公开。</p>
   <header><h1>{{heading(item)}}</h1><p class="muted">{{item.state==='resolved'?'已解决':'待帮助'}} · {{date(item.created_at)}}</p></header>
   <PlainText :text="item.body||''" />
   <section v-if="item.visibility==='public'" class="discussion" aria-label="问题讨论" :aria-busy="discussionBusy||replyLoading">
    <div class="discussion-heading"><h2>回复与进展</h2><button type="button" class="quiet" :disabled="discussionBusy||replyLoading" @click="refreshDiscussion">刷新讨论</button></div>
    <p v-if="replyError" class="error" role="alert">{{replyError}}</p>
    <p v-if="replyNotice" class="notice" role="status">{{replyNotice}}</p>
    <p v-if="resolutionAttempt" class="notice" role="status">上次操作的结果尚未确认，请先用原编号确认。<button type="button" class="quiet" :disabled="discussionBusy" @click="retryResolution">重试确认操作结果</button></p>
    <p v-if="replyLoading&&!replies.length" role="status">正在读取回复…</p>
    <p v-else-if="!replies.length&&!replyError" class="muted">还没有可查看的回复。</p>
    <article v-for="reply in replies" :key="reply.id" class="discussion-reply" :data-reply-id="reply.id">
     <header><span>{{reply.author_name}}</span><time :datetime="reply.created_at">{{date(reply.created_at)}}</time><strong v-if="item.accepted_reply_id===reply.id&&item.accepted_reply_version===reply.version" class="accepted">已采纳 · 版本 {{reply.version}}</strong></header>
     <p v-if="reply.visibility!=='public'" class="notice">{{reply.visibility==='pending'?'回复正在审核，仅你可查看。':'回复已隐藏，仅你可查看。'}}</p>
     <PlainText :text="reply.body" />
     <button v-if="session.status==='member'&&item.viewer_is_author&&item.state==='open'&&reply.visibility==='public'" type="button" class="quiet" :disabled="discussionBusy||replyUncertain||!!resolutionAttempt" @click="mutate('resolution',reply)">采纳这条回复并标记已解决</button>
    </article>
    <button v-if="replyNext" type="button" class="quiet" :disabled="replyLoading||discussionBusy" @click="loadReplies(true)">读取更多回复</button>
    <button v-if="replyError&&!resolutionAttempt" type="button" class="quiet" :disabled="replyLoading||discussionBusy" @click="refreshDiscussion">重新读取讨论</button>
    <form v-if="session.status==='member'&&item.viewer_is_author&&item.state==='resolved'" class="editor reopen-editor" @submit.prevent="mutate('reopen')">
     <label for="reopen-reason">还有哪里没有解决？<textarea id="reopen-reason" v-model="reopenReason" required maxlength="2000" rows="3" :disabled="discussionBusy||!!resolutionAttempt"></textarea></label>
     <button :disabled="discussionBusy||replyUncertain||!!resolutionAttempt">{{resolutionSending?'正在确认…':'说明原因并重新打开问题'}}</button>
    </form>
    <form class="editor reply-editor" @submit.prevent="sendReply">
     <label for="reply-body">写下你的回复<textarea id="reply-body" v-model="replyBody" required maxlength="8000" rows="5" :disabled="discussionBusy||replyUncertain||!!resolutionAttempt" @input="replyChanged"></textarea></label>
     <p class="muted">回复经过独立审核后公开。请勿写入密码或真实客户资料。</p>
     <p v-if="session.status!=='member'" class="muted">登录交流区后可以发送回复，当前输入会保留。</p>
     <p v-if="replyUncertain" role="status">尚未确认回复是否发送成功。重试使用原编号，不会重复创建。</p>
     <div class="form-actions"><button :disabled="discussionBusy||session.status!=='member'||!!resolutionAttempt">{{replySending?'正在确认发送…':replyUncertain?'重试确认回复结果':'发送回复'}}</button><button v-if="replyUncertain" type="button" class="quiet" :disabled="discussionBusy" @click="editReplyAfterUncertain">放弃确认并编辑回复</button></div>
    </form>
   </section>
  </article>
  <template v-else-if="!detail&&!composing&&enabled">
   <div class="list-heading"><span>大家的问题</span><span>状态 / 时间</span></div>
   <article v-for="row in rows" :key="row.id" class="question-row"><div><RouterLink class="topic-title" :to="{name:'question-detail',params:{id:row.id}}">{{heading(row)}}</RouterLink><p v-if="row.excerpt" class="excerpt">{{row.excerpt}}</p></div><p class="question-meta"><span>{{row.state==='resolved'?'已解决':'待帮助'}}</span><time :datetime="row.created_at">{{date(row.created_at)}}</time></p></article>
   <div v-if="!loading&&!rows.length&&!error" class="empty"><h2>还没有公开的问题</h2><p>遇到通用教程解释不了的情况？可以说说你卡在哪里。</p><RouterLink class="primary" :to="{name:'question-new'}">发送第一个问题</RouterLink></div>
   <div class="list-footer"><span>{{rows.length?'已显示 '+rows.length+' 个问题':''}}</span><button v-if="next" class="quiet" :disabled="loading" @click="more">{{loading?'正在读取…':'加载更多'}}</button></div>
  </template>
  <button v-if="error&&!sending&&!composing" type="button" class="quiet" :disabled="loading" @click="retryRead">重新读取</button>
 </section>
</template>

<style scoped>
.questions-view{max-width:920px;min-width:0}.question-tools{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;margin-bottom:28px}.question-tools:empty{display:none}.question-editor{gap:18px}.question-intro{margin:0;font-size:18px;line-height:1.8}.question-editor textarea{font-size:18px;line-height:1.8;min-height:240px;resize:vertical}.question-editor details input{margin-top:12px}.question-row{display:grid;grid-template-columns:minmax(0,1fr) 125px;gap:24px;align-items:start;border-bottom:1px solid var(--line);padding:24px 0}.question-row>div{min-width:0}.question-meta{margin:0;display:grid;gap:8px;text-align:right;color:var(--muted);font-size:15px}.question-meta span{color:#655149}.question-meta time{font-size:14px}.question-detail header{padding-top:10px}.question-detail .notice{font-size:16px}.question-editor .muted{margin:0}.form-actions button{white-space:normal}
.discussion{margin-top:38px;padding-top:26px;border-top:2px solid var(--line)}.discussion-heading{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}.discussion-heading h2{margin:0;font-size:24px}.discussion-reply{border-bottom:1px solid var(--line);padding:22px 0;overflow-wrap:anywhere}.discussion-reply header{display:flex;gap:12px;align-items:center;flex-wrap:wrap;color:var(--muted);font-size:14px}.discussion-reply .accepted{color:#3e6959}.reply-editor,.reopen-editor{margin-top:30px}.reply-editor textarea,.reopen-editor textarea{font-size:18px;line-height:1.8;resize:vertical}.discussion .notice button{margin-top:12px;display:block}
@media(max-width:680px){.question-row{grid-template-columns:minmax(0,1fr);gap:12px;padding:22px 0}.question-meta{display:flex;text-align:left;gap:16px;flex-wrap:wrap}.question-tools{margin-bottom:22px}.question-editor textarea{font-size:17px}.form-actions{align-items:stretch}.form-actions button{min-height:44px}}
</style>
