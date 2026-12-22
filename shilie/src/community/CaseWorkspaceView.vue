<script setup lang="ts">
import {computed,onUnmounted,ref,watch} from "vue";
import {onBeforeRouteLeave,onBeforeRouteUpdate,useRoute} from "vue-router";
import {api,CommunityError,downloadCommunityFile} from "./api";
import {useCommunity} from "./store";
import PlainText from "./PlainText.vue";

type Delivery={id:string;body:string;ordinal:number;state:string;agreement_id:string;created_at:string};
type Case={id:string;request_id:string;title:string;summary:string;request_visibility:string;state:string;version:number;viewer_role:"requester"|"helper"|"support";
 agreement:{id:string;deliverables:string;acceptance_criteria:string;excluded_scope:string;deadline_at:string|null;max_revisions:number};
 requester_name:string;helper_name:string;acceptances:number;private_context?:string;revision_count:number;current_delivery:Delivery|null;
 pending_termination:{id:string;reason:string;viewer_is_author:boolean;expires_at:string}|null;dispute:{id:string;reason:string;created_at:string}|null;can_resolve:boolean};
type HelpFile={can_download?:boolean;id:string;filename:string;media_type:string;bytes:number;scan_state:"pending"|"clean"|"rejected"|"unscanned";delivery_id:string|null;uploader_id:string;created_at:string};
type Message={id:string;body:string;author_name:string;created_at:string};
type Event={id:string;kind:string;reason:string;new_version:number;created_at:string};
type Clear="message"|"delivery"|"revision"|"issue"|"response"|"acceptance"|"resolution"|"none";
type Attempt={path:string;payload:Record<string,unknown>;clear:Clear};
const route=useRoute(),session=useCommunity(),id=computed(()=>String(route.params.id));
const item=ref<Case>(),enabled=ref<boolean|null>(null),loading=ref(false),busy=ref(false),error=ref(""),notice=ref(""),attempt=ref<Attempt>();
const messages=ref<Message[]>([]),deliveries=ref<Delivery[]>([]),events=ref<Event[]>([]),messageNext=ref<string|null>(null),deliveryNext=ref<string|null>(null),eventNext=ref<string|null>(null);
const files=ref<HelpFile[]>([]),release=ref("clean"),selectedFileIds=ref<string[]>([]),uploading=ref(false),fileInput=ref<HTMLInputElement>();
const messageBody=ref(""),deliveryBody=ref(""),revisionReason=ref(""),issueReason=ref(""),responseReason=ref(""),resolutionReason=ref("");
const verified=ref(false),withinScope=ref(false),issueKind=ref("termination-requests"),responseKind=ref("termination-rejections"),resolutionOutcome=ref("resume");
const frozen=computed(()=>busy.value||!!attempt.value),participant=computed(()=>item.value?.viewer_role!=="support");
const dirty=computed(()=>[messageBody.value,deliveryBody.value,revisionReason.value,issueReason.value,responseReason.value,resolutionReason.value].some(Boolean)||verified.value||withinScope.value||selectedFileIds.value.length>0||!!attempt.value);
const oldDeliveries=computed(()=>deliveries.value.filter(d=>d.id!==item.value?.current_delivery?.id));
const stateLabels:Record<string,string>={awaiting_acceptance:"等待帮助者确认",active:"协作中",submitted:"待验收",accepted:"已验收",cancelled:"已结束",disputed:"争议处理中"};
const eventLabels:Record<string,string>={selected:"已选定帮助者",agreement_accepted:"双方确认约定",message_sent:"发送协作消息",delivery_submitted:"提交交付版本",revision_requested:"提出约定内修改",delivery_accepted:"确认验收",termination_requested:"提出共同终止",termination_confirm:"另一方确认终止",termination_reject:"拒绝终止，继续协作",termination_withdraw:"撤回终止请求",dispute_opened:"发起争议",dispute_resume:"经授权恢复协作",dispute_cancel:"经授权结束协作"};
let generation=0,active=true,draftOwner="",loadedMember="";
const date=(value:string)=>new Date(value).toLocaleString("zh-CN");
function changed(){if(!draftOwner&&session.memberId)draftOwner=session.memberId}
function clearDrafts(){messageBody.value="";deliveryBody.value="";revisionReason.value="";issueReason.value="";responseReason.value="";resolutionReason.value="";verified.value=false;withinScope.value=false;attempt.value=undefined;draftOwner=""}
function clearPrivate(){item.value=undefined;messages.value=[];deliveries.value=[];events.value=[];files.value=[];selectedFileIds.value=[];messageNext.value=null;deliveryNext.value=null;eventNext.value=null;loadedMember=""}
function fail(e:unknown){error.value=e instanceof Error?e.message:"暂时无法完成，请重试。";if(e instanceof CommunityError&&(e.status===401||e.code==="identity_changed"))void session.restore()}
async function load(){
 const seq=++generation,member=session.memberId,target=id.value;loading.value=true;error.value="";
 if(loadedMember!==member||item.value?.id!==target)clearPrivate();
 try{
  const status=await api<{enabled:boolean}>("collaboration-status");if(seq!==generation)return;enabled.value=status.enabled;
  if(!status.enabled){clearPrivate();return}
  const detail=await api<{item:Case}>("cases/"+encodeURIComponent(target));
  if(!active||seq!==generation||member!==session.memberId||target!==id.value)return;
  if(item.value?.current_delivery?.id!==detail.item.current_delivery?.id){verified.value=false;withinScope.value=false}
  item.value=detail.item;loadedMember=member;
  const [chat,history,log,documents]=await Promise.all([api<{items:Message[];next:string|null}>("cases/"+target+"/messages"),api<{items:Delivery[];next:string|null}>("cases/"+target+"/deliveries"),api<{items:Event[];next:string|null}>("cases/"+target+"/events"),api<{items:HelpFile[];release:string}>("cases/"+target+"/files")]);
  if(!active||seq!==generation||member!==session.memberId||target!==id.value)return;
  messages.value=chat.items;messageNext.value=chat.next;deliveries.value=history.items;deliveryNext.value=history.next;events.value=log.items;eventNext.value=log.next;files.value=documents.items;release.value=documents.release;selectedFileIds.value=selectedFileIds.value.filter(key=>documents.items.some(f=>f.id===key&&!f.delivery_id));
 }catch(e){if(active&&seq===generation&&member===session.memberId){if(e instanceof CommunityError&&[401,403,404].includes(e.status))clearPrivate();fail(e)}}
 finally{if(seq===generation)loading.value=false}
}
async function more(kind:"messages"|"deliveries"|"events"){
 if(loading.value||busy.value)return;
 const token=kind==="messages"?messageNext.value:kind==="deliveries"?deliveryNext.value:eventNext.value;if(!token)return;
 const seq=generation,member=session.memberId;loading.value=true;error.value="";
 try{
  const result=await api<{items:any[];next:string|null}>("cases/"+id.value+"/"+kind+"?before="+encodeURIComponent(token));
  if(!active||seq!==generation||member!==session.memberId)return;
  const append=<T extends {id:string}>(old:T[])=>[...old,...result.items.filter(x=>!old.some(y=>y.id===x.id))];
  if(kind==="messages"){messages.value=append(messages.value);messageNext.value=result.next}
  else if(kind==="deliveries"){deliveries.value=append(deliveries.value);deliveryNext.value=result.next}
  else{events.value=append(events.value);eventNext.value=result.next}
 }catch(e){if(seq===generation&&member===session.memberId)fail(e)}finally{if(seq===generation)loading.value=false}
}
function clearSubmitted(kind:Clear){
 if(kind==="message")messageBody.value="";else if(kind==="delivery"){deliveryBody.value="";selectedFileIds.value=[]}
 else if(kind==="revision"){revisionReason.value="";withinScope.value=false}
 else if(kind==="issue")issueReason.value="";else if(kind==="response")responseReason.value="";
 else if(kind==="acceptance")verified.value=false;else if(kind==="resolution")resolutionReason.value="";
 if(!dirty.value)draftOwner="";
}
async function act(suffix:string,payload:Record<string,unknown>,clear:Clear="none",support=false){
 if(busy.value||session.status!=="member")return;
 const c=item.value;if(!c&&!attempt.value)return;
 const operation=attempt.value||{path:(support?"support/":"")+"cases/"+id.value+"/"+suffix,payload:{request_id:crypto.randomUUID(),expected_version:c!.version,...payload},clear};
 const target=id.value,member=session.memberId;draftOwner=member;attempt.value=operation;busy.value=true;error.value="";notice.value="";
 try{
  await api(operation.path,"POST",operation.payload);
  if(!active||target!==id.value||member!==session.memberId)return;
  attempt.value=undefined;clearSubmitted(operation.clear);notice.value="操作已确认。正在读取最新协作状态。";
  await load();notice.value="操作已确认，当前状态："+(stateLabels[item.value?.state||""]||"请刷新核对")+"。";
 }catch(e){
  if(!active||target!==id.value||member!==session.memberId)return;
  if(e instanceof CommunityError&&e.status<500)attempt.value=undefined;
  fail(e);
 }finally{busy.value=false}
}
function retry(){if(attempt.value)void act("",{})}
function fileSize(bytes:number){return bytes<1024?bytes+" B":(bytes/1024).toFixed(bytes<10240?1:0)+" KB"}
function fileState(file:HelpFile){return file.scan_state==="clean"?"已通过安全检查":file.scan_state==="unscanned"?"未做病毒扫描（仅结构校验）":file.scan_state==="rejected"?"安全检查未通过，已隔离":"等待安全检查"}
function usable(file:HelpFile){return file.scan_state==="clean"||(file.scan_state==="unscanned"&&release.value==="structural")}
function toggleFile(key:string){selectedFileIds.value=selectedFileIds.value.includes(key)?selectedFileIds.value.filter(x=>x!==key):[...selectedFileIds.value,key]}
async function uploadFile(){
 if(uploading.value||session.status!=="member")return;
 const picker=fileInput.value,chosen=picker?.files?.[0];if(!chosen)return;
 if(chosen.size>1048576){error.value="每个附件上限为 1 MiB。";return}
 uploading.value=true;error.value="";notice.value="";
 try{
  const content=await new Promise<string>((resolve,reject)=>{const reader=new FileReader();
   reader.onload=()=>resolve(String(reader.result||"").replace(/^data:[^,]*,/,""));
   reader.onerror=()=>reject(new Error("无法读取所选文件。"));reader.readAsDataURL(chosen)});
  await api("cases/"+id.value+"/files","POST",{request_id:crypto.randomUUID(),filename:chosen.name,content});
  if(picker)picker.value="";
  await load();notice.value="附件已加入本次协作，交付时可以选择引用。";
 }catch(e){fail(e)}finally{uploading.value=false}
}
async function downloadFile(file:HelpFile){
 try{const blob=await downloadCommunityFile("cases/"+id.value+"/files/"+encodeURIComponent(file.id));
  const url=URL.createObjectURL(blob),link=document.createElement("a");
  link.href=url;link.download=file.filename;link.click();setTimeout(()=>URL.revokeObjectURL(url),4000);
 }catch(e){fail(e)}
}
async function removeFile(file:HelpFile){
 if(!confirm("移除附件「"+file.filename+"」？只影响尚未被交付引用的文件。"))return;
 try{await api("cases/"+id.value+"/files/"+encodeURIComponent(file.id)+"/remove","POST",{});
  await load();notice.value="附件已移除。"}catch(e){fail(e)}
}
function confirmAgreement(){const c=item.value;if(c&&confirm("确认接受这份约定并开始免费协作？"))void act("agreement-acceptances",{agreement_id:c.agreement.id})}
function cancelSelection(){const c=item.value;if(c)void act(c.viewer_role==="helper"?"decline":"cancel-selection",{reason:issueReason.value},"issue")}
function sendMessage(){void act("messages",{body:messageBody.value},"message")}
function deliver(){const c=item.value;if(c)void act("deliveries",{agreement_id:c.agreement.id,body:deliveryBody.value,file_ids:selectedFileIds.value},"delivery")}
function revise(){const d=item.value?.current_delivery;if(d&&withinScope.value)void act("revision-requests",{delivery_id:d.id,reason:revisionReason.value,within_scope_confirmed:true},"revision")}
function acceptDelivery(){const c=item.value,d=c?.current_delivery;if(c&&d&&verified.value&&confirm("确认已按约定核对第 "+d.ordinal+" 版交付并结束本次协作？此操作不涉及付款。"))void act("acceptance",{agreement_id:c.agreement.id,delivery_id:d.id,verified:true},"acceptance")}
function raiseIssue(){if(issueKind.value==="disputes"&&!confirm("发起争议会暂停交付与验收，等待有授权的人员处理。继续？"))return;void act(issueKind.value,{reason:issueReason.value},"issue")}
function respond(){const t=item.value?.pending_termination;if(!t)return;const kind=t.viewer_is_author?"termination-withdrawals":responseKind.value;if(kind==="termination-confirmations"&&!confirm("双方确认后将结束协作并保留历史，不会重新招募。继续？"))return;void act(kind,{termination_request_id:t.id,reason:responseReason.value},"response")}
function resolve(){if(confirm(resolutionOutcome.value==="resume"?"恢复到协作中，帮助者必须重新提交交付，继续？":"结束这次协作并保留历史，不自动重新招募，继续？"))void act("resolutions",{outcome:resolutionOutcome.value,reason:resolutionReason.value},"resolution",true)}
function mayLeave(){if(busy.value){error.value="正在确认操作结果，请稍候。";return false}if(dirty.value&&!confirm("还有未提交的输入或未确认的操作，离开会放弃。继续？"))return false;if(dirty.value)clearDrafts();return true}
onBeforeRouteLeave(mayLeave);onBeforeRouteUpdate(mayLeave);
function unload(e:BeforeUnloadEvent){if(dirty.value||busy.value){e.preventDefault();e.returnValue=""}}
window.addEventListener("beforeunload",unload);onUnmounted(()=>{active=false;generation++;window.removeEventListener("beforeunload",unload)});
watch(id,()=>{clearPrivate();notice.value="";void load()},{immediate:true});
watch(()=>session.memberId,(member,old)=>{if(member&&draftOwner&&member!==draftOwner){clearDrafts();notice.value="已切换成员，上一位成员的输入已清除。"}if(member!==old){clearPrivate();void load()}});
watch(()=>session.logoutEpoch,()=>{clearDrafts();clearPrivate();void load()});
</script>

<template>
 <section class="case-workspace" :aria-busy="loading||busy">
  <nav class="workspace-nav" aria-label="协作导航"><RouterLink v-if="item?.viewer_role==='support'||route.query.from==='support'" :to="{name:'support-access'}">← 返回支持授权</RouterLink><RouterLink v-else :to="{name:'my-participation'}">← 我的协作</RouterLink><RouterLink :to="{name:'help-requests'}">求助与协作</RouterLink></nav>
  <p v-if="error" class="error" role="alert">{{error}}</p><p v-if="notice" class="notice" role="status">{{notice}}</p>
  <p v-if="attempt&&!busy" class="notice" role="status">上次结果尚未确认。输入已保留，重试会使用原编号，不重复交付或验收。<button class="quiet" type="button" @click="retry">重试确认原操作</button></p>
  <p v-if="loading&&!item" role="status">正在读取协作…</p>
  <div v-if="enabled===false" class="empty"><h2>免费协作暂未开放</h2><p>当前不能读取或提交协作内容。</p></div>
  <template v-if="item">
   <header class="case-heading"><div><h1>{{item.title}}</h1><p class="muted">免费协作 · {{stateLabels[item.state]}} · {{item.viewer_role==='requester'?'你是发帖人':item.viewer_role==='helper'?'你是帮助者':'限时授权介入'}}</p></div><button class="quiet" type="button" :disabled="loading||busy" @click="load">刷新协作</button></header>
   <ol class="case-progress" aria-label="协作顺序"><li>选定帮助者</li><li :class="{current:item.state==='awaiting_acceptance'}">双方确认</li><li :class="{current:['active','submitted','disputed'].includes(item.state)}">协作与交付</li><li :class="{current:['accepted','cancelled'].includes(item.state)}">验收或结束</li></ol>
   <p v-if="item.request_visibility!=='public'" class="muted">原需求已停止公开，协作双方仍可在这里查看约定和记录。</p>
   <RouterLink v-else :to="{name:'help-detail',params:{id:item.request_id}}">查看公开需求</RouterLink>
   <section class="work-section agreement"><h2>双方确认的约定</h2><p class="muted">{{item.requester_name}} 与 {{item.helper_name}} · 已确认 {{item.acceptances}} / 2</p><dl><dt>交付内容</dt><dd><PlainText :text="item.agreement.deliverables"/></dd><dt>验收条件</dt><dd><PlainText :text="item.agreement.acceptance_criteria"/></dd><dt>不包含</dt><dd><PlainText :text="item.agreement.excluded_scope"/></dd><dt>修改次数</dt><dd>已用 {{item.revision_count}} / {{item.agreement.max_revisions}} 次。新增范围需另行约定，不能在这里暗改。</dd><dt>截止时间</dt><dd>{{item.agreement.deadline_at?date(item.agreement.deadline_at):'未设置固定截止时间'}}</dd></dl></section>
   <details v-if="item.private_context" class="private-context"><summary>私有补充背景</summary><PlainText :text="item.private_context"/></details>
   <template v-if="item.state==='awaiting_acceptance'"><p class="notice">尚未开始协作。帮助者需要确认同一份约定，发帖人不能代为确认。</p><button v-if="item.viewer_role==='helper'" type="button" :disabled="frozen" @click="confirmAgreement">确认该约定并开始免费协作</button><form class="editor work-section" @submit.prevent="cancelSelection"><fieldset :disabled="frozen" @input="changed"><label for="selection-reason">{{item.viewer_role==='helper'?'无法承接的原因':'撤回尚未确认选择的原因'}}<textarea id="selection-reason" v-model="issueReason" required maxlength="2000" rows="3"></textarea></label><button class="quiet">{{item.viewer_role==='helper'?'拒绝本次邀请':'撤回尚未确认的选择'}}</button></fieldset></form></template>
   <template v-else>
    <p v-if="item.state==='accepted'" class="notice" role="status">已验收第 {{item.current_delivery?.ordinal}} 版交付。历史记录只读；本次确认不涉及付款。</p>
    <p v-if="item.state==='cancelled'" class="notice">本次协作已结束，约定和合法交接记录保留只读。新增工作请另建需求。</p>
    <section v-if="item.dispute" class="work-section"><h2>争议处理中</h2><PlainText :text="item.dispute.reason"/><p class="muted">暂停交付、修改和验收。仅获本协作限时处置授权的人员可恢复或终止，审核员身份本身不赋予权限。</p></section>
    <section v-if="item.pending_termination" class="work-section"><h2>等待另一方确认终止</h2><PlainText :text="item.pending_termination.reason"/><p class="muted">截止 {{date(item.pending_termination.expires_at)}}。等待期间不能交付或验收；不会自动验收、付款或删除材料。</p>
     <form v-if="participant" class="editor" @submit.prevent="respond"><fieldset :disabled="frozen" @input="changed"><label v-if="!item.pending_termination.viewer_is_author" for="termination-response">你是否同意结束？<select id="termination-response" v-model="responseKind"><option value="termination-rejections">不同意，继续履行约定</option><option value="termination-confirmations">同意，结束本次协作</option></select></label><label for="termination-reason">{{item.pending_termination.viewer_is_author?'撤回终止请求的说明':'答复说明'}}<textarea id="termination-reason" v-model="responseReason" required maxlength="2000" rows="3"></textarea></label><button>{{item.pending_termination.viewer_is_author?'撤回终止请求':'提交对终止请求的答复'}}</button></fieldset></form>
    </section>
    <section v-if="item.current_delivery" class="work-section current-delivery"><h2>第 {{item.current_delivery.ordinal}} 版交付</h2><p class="muted">{{date(item.current_delivery.created_at)}} · {{item.current_delivery.state==='accepted'?'已验收':item.current_delivery.state==='superseded'?'已要求修改 / 历史版本':'当前交付'}}</p><PlainText :text="item.current_delivery.body"/>
     <template v-if="participant&&item.viewer_role==='requester'&&item.state==='submitted'&&!item.pending_termination">
      <form class="editor acceptance-form" @submit.prevent="acceptDelivery"><fieldset :disabled="frozen" @change="changed"><label class="check"><input v-model="verified" type="checkbox" required>我已按约定核对当前第 {{item.current_delivery.ordinal}} 版，确认结果可用</label><button>确认验收当前交付</button></fieldset></form>
      <details v-if="item.revision_count<item.agreement.max_revisions"><summary>还需要约定内的修改</summary><form class="editor" @submit.prevent="revise"><fieldset :disabled="frozen" @input="changed" @change="changed"><label for="revision-reason">哪里未达到约定？<textarea id="revision-reason" v-model="revisionReason" required maxlength="2000" rows="4"></textarea></label><label class="check"><input v-model="withinScope" type="checkbox" required>本次修改没有扩大已确认的范围</label><button class="quiet">提交本版修改意见</button></fieldset></form></details>
      <p v-else class="muted">已达到约定的修改次数。不要勉强验收，可通过下方协商终止或申请争议处理。</p>
     </template>
    </section>
   <section class="work-section"><h2>协作文档</h2><p class="muted">附件只在本协作双方之间可见，单个上限 1 MiB，最多 6 个。{{release==='structural'?'当前未接入病毒扫描：文件只做结构校验，下载时标记为未扫描。':'文件需通过本地安全检查后才能交付与下载。'}}</p><ul v-if="files.length" class="file-list"><li v-for="file in files" :key="file.id"><span class="file-name">{{file.filename}}</span><small>{{fileSize(file.bytes)}} · {{fileState(file)}}{{file.delivery_id?' · 已被交付引用':''}}</small><span class="file-actions"><button type="button" class="quiet" :disabled="!usable(file)||file.can_download===false" @click="downloadFile(file)">下载</button><button v-if="!file.delivery_id&&participant" type="button" class="quiet" :disabled="frozen" @click="removeFile(file)">移除</button></span></li></ul><p v-else class="muted">还没有附件。</p><form v-if="participant&&['active','submitted','disputed'].includes(item.state)" class="editor" @submit.prevent="uploadFile"><label for="case-file">添加附件（PNG / JPG / PDF / TXT / DOCX / XLSX，≤ 1 MiB）<input id="case-file" ref="fileInput" type="file" accept=".png,.jpg,.jpeg,.pdf,.txt,.docx,.xlsx"></label><button :disabled="frozen||uploading">{{uploading?'上传中…':'添加附件'}}</button></form></section>
    <form v-if="participant&&item.viewer_role==='helper'&&item.state==='active'&&!item.pending_termination" class="editor work-section" @submit.prevent="deliver"><fieldset :disabled="frozen" @input="changed"><h2>提交本次交付</h2><label for="delivery-body">交付内容与核对说明<textarea id="delivery-body" v-model="deliveryBody" required maxlength="12000" rows="7" placeholder="写清完成了什么、如何核对，以及仍存在的限制。"></textarea></label><p class="muted">可随本次交付引用已上传的附件；提交会冻结为新版本，不能覆盖历史交付。</p><p v-if="files.filter(usable).length" class="muted">可引用的附件（只并入本次交付，交付后不能移除）：</p><label v-for="file in files.filter(usable)" :key="file.id" class="check"><input type="checkbox" :checked="selectedFileIds.includes(file.id)" @change="toggleFile(file.id)">{{file.filename}}（{{fileSize(file.bytes)}}）</label><button>提交新版本交付</button></fieldset></form>
    <section class="work-section"><h2>协作消息</h2><p v-if="!messages.length&&!loading" class="muted">还没有消息。请只交接本次协作需要的信息，不发送密码。</p><article v-for="message in messages" :key="message.id" class="message-row"><header>{{message.author_name}} <time :datetime="message.created_at">{{date(message.created_at)}}</time></header><PlainText :text="message.body"/></article><button v-if="messageNext" type="button" class="quiet" :disabled="loading||busy" @click="more('messages')">读取后续消息</button>
     <form v-if="participant&&['active','submitted','disputed'].includes(item.state)" class="editor message-form" @submit.prevent="sendMessage"><fieldset :disabled="frozen" @input="changed"><label for="case-message">给对方的消息<textarea id="case-message" v-model="messageBody" required maxlength="8000" rows="4"></textarea></label><button>发送协作消息</button></fieldset></form>
    </section>
    <details class="work-section"><summary>查看历史交付（不覆盖旧版本）</summary><article v-for="delivery in oldDeliveries" :key="delivery.id" class="delivery-row"><h3>第 {{delivery.ordinal}} 版</h3><p class="muted">{{date(delivery.created_at)}} · {{delivery.state==='accepted'?'已验收':'历史版本'}}</p><PlainText :text="delivery.body"/></article><p v-if="!oldDeliveries.length" class="muted">本批没有其他交付版本。</p><button v-if="deliveryNext" type="button" class="quiet" :disabled="loading||busy" @click="more('deliveries')">更多历史交付</button></details>
    <details v-if="participant&&['active','submitted'].includes(item.state)&&!item.pending_termination" class="work-section"><summary>协作遇到问题：协商终止或申请介入</summary><form class="editor" @submit.prevent="raiseIssue"><fieldset :disabled="frozen" @input="changed"><label for="case-issue">希望如何处理？<select id="case-issue" v-model="issueKind"><option value="termination-requests">提议双方共同终止</option><option value="disputes">暂停工作，申请争议处理</option></select></label><label for="case-issue-reason">具体原因<textarea id="case-issue-reason" v-model="issueReason" required maxlength="2000" rows="4"></textarea></label><p class="muted">共同终止需要另一方确认。争议会暂停交付与验收，由限时授权人员处理，不等于自动判定谁对谁错。</p><button class="quiet">提交处理请求</button></fieldset></form></details>
    <form v-if="item.viewer_role==='support'&&item.can_resolve&&item.state==='disputed'" class="editor work-section" @submit.prevent="resolve"><fieldset :disabled="frozen" @input="changed"><h2>本协作的授权处置</h2><label for="resolution-outcome">处理结果<select id="resolution-outcome" v-model="resolutionOutcome"><option value="resume">恢复协作，要求重新交付</option><option value="cancel">结束协作，保留历史</option></select></label><label for="resolution-reason">处置依据<textarea id="resolution-reason" v-model="resolutionReason" required maxlength="2000" rows="4"></textarea></label><button>确认并记录处置</button></fieldset></form>
   </template>
   <details class="work-section"><summary>查看状态记录</summary><ol class="event-list"><li v-for="event in events" :key="event.id"><strong>{{eventLabels[event.kind]||event.kind}}</strong><small>{{date(event.created_at)}} · 版本 {{event.new_version}}</small><PlainText v-if="event.reason" :text="event.reason"/></li></ol><button v-if="eventNext" type="button" class="quiet" :disabled="loading||busy" @click="more('events')">更多状态记录</button></details>
  </template>
  <button v-if="error&&!busy" type="button" class="quiet" :disabled="loading" @click="load">重新读取协作</button>
 </section>
</template>

<style scoped>
.case-workspace{max-width:980px;min-width:0}.workspace-nav{display:flex;gap:26px;flex-wrap:wrap;margin-bottom:24px}.case-heading{display:flex;gap:24px;justify-content:space-between;align-items:flex-start}.case-heading h1{font-size:36px;line-height:1.4;margin:14px 0;overflow-wrap:anywhere}.case-heading button{flex-shrink:0;margin-top:16px}.case-progress{display:flex;gap:12px 32px;flex-wrap:wrap;font-size:15px;color:var(--muted);padding:20px 0 20px 22px}.case-progress .current{font-weight:700;color:var(--ink)}.work-section{border-top:1px solid var(--line);padding-top:26px;margin-top:30px}.work-section h2{font-size:25px;margin:0 0 18px}.case-workspace fieldset{border:0;margin:0;padding:0;min-width:0;display:grid;gap:18px}.case-workspace label{display:grid;gap:8px;font-size:17px}.case-workspace textarea{font-size:18px;line-height:1.8;resize:vertical}.case-workspace .check{display:flex;align-items:flex-start;gap:10px;line-height:1.8}.check input{width:19px;min-width:19px;height:19px;margin-top:5px}.agreement dl{display:grid;grid-template-columns:100px minmax(0,1fr);gap:16px 24px}.agreement dt{color:var(--muted)}.agreement dd{margin:0}.agreement :deep(p){margin-top:0;margin-bottom:0}.private-context{margin-top:20px}.case-workspace summary{cursor:pointer;font-size:18px;line-height:1.8;margin-bottom:15px}.acceptance-form,.message-form{margin-top:24px}.message-row{border-bottom:1px solid var(--line);padding:20px 0;overflow-wrap:anywhere}.message-row header{display:flex;gap:15px;flex-wrap:wrap;font-size:14px;color:var(--muted)}.delivery-row{padding:20px 0;border-bottom:1px solid var(--line)}.event-list{padding-left:23px}.event-list li{padding:12px 0}.event-list small{display:block;color:var(--muted);font-size:14px;margin-top:5px}.notice button{display:block;margin-top:12px}
@media(max-width:680px){.case-heading{display:block}.case-heading h1{font-size:29px}.case-heading button{margin-top:0}.case-progress{gap:10px 25px}.agreement dl{grid-template-columns:1fr;gap:6px}.agreement dd{margin-bottom:16px}.case-workspace textarea{font-size:17px}.case-workspace button{min-height:44px;white-space:normal}}
.file-list{list-style:none;padding:0;margin:0 0 20px;display:grid;gap:12px}.file-list li{display:flex;gap:12px;flex-wrap:wrap;align-items:baseline;border-bottom:1px solid var(--line);padding-bottom:12px}.file-list .file-name{font-weight:600;overflow-wrap:anywhere}.file-list small{color:var(--muted);font-size:14px}.file-actions{display:flex;gap:10px;margin-left:auto}.file-actions button{min-height:36px}
</style>
