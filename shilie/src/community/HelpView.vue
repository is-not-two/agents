<script setup lang="ts">
import {computed,onUnmounted,reactive,ref,watch} from "vue";
import {onBeforeRouteLeave,onBeforeRouteUpdate,useRoute,useRouter} from "vue-router";
import {api,CommunityError} from "./api";
import {useCommunity} from "./store";
import PlainText from "./PlainText.vue";

type RequestItem={id:string;title:string;summary:string;private_context?:string;active_case_id?:string;category:string;service_kind:string;state:string;visibility:string;version:number;created_at:string;viewer_is_author:boolean};
type Application={reputation?:number|null;accepted_cases?:number;distinct_requests?:number;id:string;approach:string;estimate:string;state:string;version:number;applicant_name:string;viewer_is_applicant:boolean;created_at:string};
type Agreement={id:string;deliverables:string;acceptance_criteria:string;excluded_scope:string;deadline_at:string|null;max_revisions:number};
type Participation={id:string;title:string;state:string;visibility?:string;version:number;viewer_role?:string;created_at:string};
type Attempt={path:string;method:string;payload:Record<string,unknown>;destination:"request"|"case"|"reload"};
const route=useRoute(),router=useRouter(),session=useCommunity();
const editing=computed(()=>route.name==="help-edit");
const name=computed(()=>String(route.name)),creating=computed(()=>name.value==="help-new"),detail=computed(()=>name.value==="help-detail"),mine=computed(()=>name.value==="my-participation"),reviewing=computed(()=>name.value==="help-review");
const enabled=ref<boolean|null>(null),loading=ref(false),busy=ref(false),error=ref(""),notice=ref(""),edited=ref(false),attempt=ref<Attempt>();
const rows=ref<RequestItem[]>([]),next=ref<string|null>(null),item=ref<RequestItem>(),applications=ref<Application[]>([]),applicationNext=ref<string|null>(null);
const myCases=ref<Participation[]>([]),myRequests=ref<Participation[]>([]),caseNext=ref<string|null>(null),requestNext=ref<string|null>(null);
const draft=reactive({title:"",summary:"",private_context:"",category:"",service_kind:"diagnosis"}),application=reactive({approach:"",estimate:""});
const agreement=reactive({deliverables:"",acceptance_criteria:"",excluded_scope:"",max_revisions:2});
const selectedId=ref(""),publicConfirmed=ref(false),requesterConfirmed=ref(false),reason=ref("");
const reviewRows=ref<(RequestItem&{reason:string;publish:string})[]>([]);
const ownApplication=computed(()=>applications.value.find(a=>a.viewer_is_applicant));
const frozen=computed(()=>busy.value||!!attempt.value);
const dirty=computed(()=>edited.value||!!attempt.value);
const stateLabels:Record<string,string>={draft:"草稿",open:"招募中",assigned:"已选定帮助者",awaiting_acceptance:"等待帮助者确认",active:"协作中",submitted:"待验收",accepted:"已验收",cancelled:"已关闭",completed:"已完成",disputed:"争议处理中",pending:"待审核",public:"已公开",hidden:"不公开",selected:"已选定",not_selected:"暂未选中",withdrawn:"已撤回"};
const label=(state:string)=>stateLabels[state]||state;
let generation=0,active=true,draftOwner="";
function changed(){edited.value=true;if(!draftOwner&&session.memberId)draftOwner=session.memberId}
function clearForms(){Object.assign(draft,{title:"",summary:"",private_context:"",category:"",service_kind:"diagnosis"});Object.assign(application,{approach:"",estimate:""});Object.assign(agreement,{deliverables:"",acceptance_criteria:"",excluded_scope:"",max_revisions:2});selectedId.value="";publicConfirmed.value=false;requesterConfirmed.value=false;reason.value="";edited.value=false;draftOwner="";attempt.value=undefined}
function fail(e:unknown){error.value=e instanceof Error?e.message:"暂时无法完成，请重试。";if(e instanceof CommunityError&&(e.status===401||e.code==="identity_changed"))void session.restore()}
function date(value:string){return new Date(value).toLocaleString("zh-CN")}
async function load(){
 const seq=++generation;loading.value=true;error.value="";item.value=undefined;rows.value=[];applications.value=[];myCases.value=[];myRequests.value=[];reviewRows.value=[];
 next.value=null;applicationNext.value=null;caseNext.value=null;requestNext.value=null;
 try{
  const status=await api<{enabled:boolean}>("collaboration-status");if(seq!==generation)return;enabled.value=status.enabled;
  if(!status.enabled||creating.value)return;
  if(detail.value||editing.value){
   const data=await api<{item:RequestItem}>("help-requests/"+encodeURIComponent(String(route.params.id)));if(seq!==generation)return;item.value=data.item;
   if(editing.value){
    if(!data.item.viewer_is_author||!['draft','open'].includes(data.item.state)){item.value=undefined;throw Error("当前需求不能在这里修改，请回到协作空间处理。")}
    if(!edited.value)Object.assign(draft,{title:data.item.title,summary:data.item.summary,private_context:data.item.private_context||"",category:data.item.category,service_kind:data.item.service_kind});
   }else if(session.status==="member"){
    const list=await api<{items:Application[];next:string|null}>("help-requests/"+encodeURIComponent(data.item.id)+"/applications");if(seq!==generation)return;
    applications.value=list.items;applicationNext.value=list.next;
    if(!edited.value&&ownApplication.value)Object.assign(application,{approach:ownApplication.value.approach,estimate:ownApplication.value.estimate});
   }
  }else if(mine.value){
   const [cases,requests]=await Promise.all([api<{items:Participation[];next:string|null}>("my/participation?kind=cases"),api<{items:Participation[];next:string|null}>("my/participation?kind=requests")]);
   if(seq===generation){myCases.value=cases.items;caseNext.value=cases.next;myRequests.value=requests.items;requestNext.value=requests.next}
  }else if(reviewing.value){
   const data=await api<{items:RequestItem[];next:string|null}>("help-reviews");if(seq===generation){reviewRows.value=data.items.map(x=>({...x,reason:"",publish:""}));next.value=data.next}
  }else{
   const data=await api<{items:RequestItem[];next:string|null}>("help-requests");if(seq===generation){rows.value=data.items;next.value=data.next}
  }
 }catch(e){if(active&&seq===generation)fail(e)}finally{if(seq===generation)loading.value=false}
}
async function more(kind:"requests"|"cases"|"applications"|"feed"|"reviews"){
 if(loading.value||frozen.value)return;
 const token={requests:requestNext.value,cases:caseNext.value,applications:applicationNext.value,feed:next.value,reviews:next.value}[kind];if(!token)return;
 const path=kind==="requests"||kind==="cases"?"my/participation?kind="+kind+"&before=":kind==="applications"?"help-requests/"+String(route.params.id)+"/applications?before=":kind==="reviews"?"help-reviews?before=":"help-requests?before=";
 const seq=generation;loading.value=true;
 try{
  const data=await api<{items:any[];next:string|null}>(path+encodeURIComponent(token));if(seq!==generation)return;
  const add=<T extends {id:string}>(old:T[],fresh:T[])=>[...old,...fresh.filter(x=>!old.some(y=>y.id===x.id))];
  if(kind==="requests"){myRequests.value=add(myRequests.value,data.items);requestNext.value=data.next}
  else if(kind==="cases"){myCases.value=add(myCases.value,data.items);caseNext.value=data.next}
  else if(kind==="applications"){applications.value=add(applications.value,data.items);applicationNext.value=data.next}
  else if(kind==="reviews"){reviewRows.value=add(reviewRows.value,data.items.map(x=>({...x,reason:"",publish:""})));next.value=data.next}
  else{rows.value=add(rows.value,data.items);next.value=data.next}
 }catch(e){if(seq===generation)fail(e)}finally{if(seq===generation)loading.value=false}
}
async function act(path:string,payload:Record<string,unknown>,destination:Attempt["destination"]="reload",method="POST"){
 if(busy.value||session.status!=="member")return;
 const operation=attempt.value||{path,method,payload:{request_id:crypto.randomUUID(),...payload},destination};
 const member=session.memberId,page=route.fullPath;draftOwner=member;attempt.value=operation;busy.value=true;error.value="";notice.value="";
 try{
  const result=await api<{id:string;state:string;replayed:boolean}>(operation.path,operation.method,operation.payload);
  if(!active||member!==session.memberId||page!==route.fullPath)return;
  clearForms();busy.value=false;
  if(operation.destination!=="reload")await router.push({name:operation.destination==="request"?"help-detail":"case-detail",params:{id:result.id}});
  else{await load();notice.value="操作已确认，当前状态："+label(result.state)+"。"}
 }catch(e){
  if(!active||member!==session.memberId||page!==route.fullPath)return;
  if(e instanceof CommunityError&&e.status<500)attempt.value=undefined;
  fail(e);
 }finally{busy.value=false}
}
function retry(){if(attempt.value)void act(attempt.value.path,attempt.value.payload,attempt.value.destination,attempt.value.method)}
function create(){if(editing.value&&!item.value)return;void act(editing.value?"help-requests/"+item.value!.id:"help-requests",{...draft,mode:"free",...(editing.value?{expected_version:item.value!.version}:{})},"request",editing.value?"PATCH":"POST")}
function publish(){if(item.value&&publicConfirmed.value)void act("help-requests/"+item.value.id+"/publish",{expected_version:item.value.version,public_confirmed:true})}
function apply(){if(!item.value)return;const own=ownApplication.value;void act(own?"applications/"+own.id:"help-requests/"+item.value.id+"/applications",{...application,...(own?{expected_version:own.version}:{})},"reload",own?"PATCH":"POST")}
function withdraw(){const own=ownApplication.value;if(own&&confirm("撤回尚未选定的申请？"))void act("applications/"+own.id+"/withdraw",{expected_version:own.version})}
function select(){if(item.value&&requesterConfirmed.value)void act("help-requests/"+item.value.id+"/selection",{expected_version:item.value.version,application_id:selectedId.value,requester_confirmed:true,agreement:{...agreement,deadline_at:null}},"case")}
function review(row:typeof reviewRows.value[number]){void act("help-requests/"+row.id+"/review",{expected_version:row.version,publish:row.publish==="true",reason:row.reason})}
function close(){if(item.value)void act("help-requests/"+item.value.id+"/close",{expected_version:item.value.version,reason:reason.value})}
function refresh(){if(reviewing.value&&edited.value&&!confirm("重新读取会放弃未提交的复核填写，继续？"))return;void load()}
function mayLeave(){if(busy.value){error.value="正在确认操作结果，请稍候。";return false}if(dirty.value&&!confirm("还有未提交的输入或未确认的操作，离开将放弃。继续？"))return false;if(dirty.value)clearForms();return true}
onBeforeRouteLeave(mayLeave);onBeforeRouteUpdate(mayLeave);
function unload(e:BeforeUnloadEvent){if(dirty.value||busy.value){e.preventDefault();e.returnValue=""}}
window.addEventListener("beforeunload",unload);onUnmounted(()=>{active=false;generation++;window.removeEventListener("beforeunload",unload)});
watch(()=>route.fullPath,()=>{notice.value="";void load()},{immediate:true});
watch(()=>session.memberId,(id,old)=>{if(id&&draftOwner&&draftOwner!==id){clearForms();notice.value="已切换成员，上一位成员的输入已清除。"}if(id!==old)void load()});
watch(()=>session.logoutEpoch,()=>{clearForms();void load()});
watch([()=>route.query.from,()=>session.memberId,creating],([nonce,member,ready],_,cleanup)=>{
 if(!ready||!member||typeof nonce!=="string"||!/^[0-9a-f-]{36}$/.test(nonce)||dirty.value)return
 const channel=new BroadcastChannel("help-"+nonce)
 cleanup(()=>channel.close())
 channel.onmessage=({data})=>{
  if(dirty.value||session.memberId!==member||data?.member!==member||typeof data.title!=="string"||typeof data.summary!=="string")return
  draft.title=data.title.slice(0,120);draft.summary=data.summary.slice(0,8000)
  changed();notice.value="已载入 AI 草稿，尚未保存或发布。请先检查隐私和事实。"
  channel.close()
 }
 channel.postMessage(member)
 setTimeout(()=>channel.close(),30000)
},{immediate:true})
</script>

<template>
 <section class="help-view" :aria-busy="loading||busy">
  <nav class="help-tabs" aria-label="工作互助"><RouterLink :to="{name:'help-requests'}">求助与协作</RouterLink><RouterLink :to="{name:'my-participation'}">我的协作与需求</RouterLink><RouterLink v-if="session.role==='moderator'" :to="{name:'help-review'}">需求复核</RouterLink></nav>
  <div class="help-toolbar"><RouterLink v-if="detail||creating||editing" :to="{name:'help-requests'}">← 返回求助与协作</RouterLink><RouterLink v-if="!creating&&!editing&&enabled" class="primary" :to="{name:'help-new'}">发起免费协作</RouterLink></div>
  <p v-if="error" class="error" role="alert">{{error}}</p><p v-if="notice" class="notice" role="status">{{notice}}</p>
  <p v-if="attempt&&!busy" class="notice" role="status">上次操作的结果尚未确认，表单已保留并冻结。<button type="button" class="quiet" @click="retry">重试确认原操作</button></p>
  <p v-if="loading" role="status">正在读取…</p>
  <div v-if="enabled===false" class="empty"><h2>免费协作暂未开放</h2><p>你仍可浏览技巧、向大家提问。此处不提供充值或收款。</p></div>
  <template v-else-if="enabled">
   <form v-if="creating||editing&&item" class="editor" @submit.prevent="create"><fieldset :disabled="frozen" @input="changed" @change="changed">
    <p class="muted">先保存草稿，核对脱敏摘要后再提交审核。首期为免费试协作，不承诺付款。</p>
    <p v-if="editing&&item?.state==='open'" class="notice">修改会暂时停止公开招募，重新审核后再公开。原申请者需要按新内容主动更新申请；已确认的协作不能在这里改约。</p>
    <label for="help-title">需要什么帮助？<input id="help-title" v-model="draft.title" required maxlength="120"></label>
    <label for="help-summary">公开说明<textarea id="help-summary" v-model="draft.summary" required maxlength="8000" rows="6" placeholder="想解决什么、哪里与预期不同、已尝试什么。不要放真实客户资料。"></textarea></label>
    <div class="form-columns"><label for="help-category">问题类别<input id="help-category" v-model="draft.category" required maxlength="40" placeholder="如：表格、设计、开发"></label><label for="help-kind">希望得到什么<select id="help-kind" v-model="draft.service_kind"><option value="diagnosis">定位原因</option><option value="guidance">操作指导</option><option value="delivery">成果交付</option></select></label></div>
    <label for="help-private">补充背景（私有，可选）<textarea id="help-private" v-model="draft.private_context" maxlength="12000" rows="4"></textarea></label><p class="muted">不随公开摘要展示。双方确认后，选定帮助者才可查看。请仍勿保存密码或不必要的隐私。</p>
    <button :disabled="session.status!=='member'">{{busy?'正在保存…':editing?'保存需求修改':'保存为草稿'}}</button><p v-if="session.status!=='member'" class="muted">登录交流区后可以保存，当前输入会保留。</p>
   </fieldset></form>
   <article v-else-if="detail&&item" class="reader">
    <header><h1>{{item.title}}</h1><p class="muted">免费试协作 · {{label(item.state)}} · {{label(item.visibility)}}</p></header><PlainText :text="item.summary" />
    <p v-if="item.viewer_is_author&&['draft','open'].includes(item.state)"><RouterLink :to="{name:'help-edit',params:{id:item.id}}">修改需求内容</RouterLink></p>
    <p><RouterLink v-if="item.active_case_id" class="primary" :to="{name:'case-detail',params:{id:item.active_case_id}}">进入我的协作</RouterLink></p>
    <details v-if="item.viewer_is_author&&item.private_context"><summary>仅自己可见的补充背景</summary><PlainText :text="item.private_context" /></details>
    <form v-if="item.viewer_is_author&&item.state==='draft'" class="editor section-rule" @submit.prevent="publish"><fieldset :disabled="frozen" @change="changed"><h2>核对后提交审核</h2><p>审核只检查上面的公开说明，不向审核员展示私有背景。</p><label class="check"><input v-model="publicConfirmed" type="checkbox" required>我已确认公开说明不含隐私，并同意公开招募</label><button>提交需求审核</button></fieldset></form>
    <p v-if="item.viewer_is_author&&item.visibility==='pending'&&item.state==='open'" class="notice">需求已提交，审核通过后公开招募。目前仅你能查看。</p>
    <template v-if="session.status==='member'&&item.state==='open'&&item.visibility==='public'">
     <section v-if="item.viewer_is_author" class="section-rule"><h2>申请帮助的人</h2><p class="muted">先选人、明确结果，再开始协作；不是让所有人先完成再比稿。</p>
      <p v-if="!applications.length" class="muted">暂时没有申请。</p>
      <article v-for="a in applications" :key="a.id" class="applicant-row"><h3>{{a.applicant_name}} <span v-if="!a.viewer_is_applicant" :style="{color:a.reputation==null?'#756b71':a.reputation>=80?'#186246':'#955009',float:'right',fontSize:'16px'}" title="其他有效用户验收通过，每位只计一次。3 位得 60 分，每增加一位加 5 分，上限 100。不是成功率。">{{a.reputation==null?'履约样本不足':'跨用户履约 '+a.reputation+'/100'}}</span> <small>{{label(a.state)}}</small></h3><p v-if="a.distinct_requests!=null" class="muted">{{a.distinct_requests ? "与你已结束的求助 "+a.distinct_requests+" 项，其中验收通过 "+a.accepted_cases+" 项（取消不等于差评）" : "首次合作 · 暂无双方履约记录"}}</p><PlainText :text="a.approach" /><p class="muted">{{a.estimate}}</p><button v-if="a.state==='active'" type="button" class="quiet" :disabled="frozen" @click="selectedId=a.id;changed()">{{selectedId===a.id?'已选中，请填写下方约定':'选择并填写约定'}}</button></article>
      <button v-if="applicationNext" type="button" class="quiet" :disabled="loading||frozen" @click="more('applications')">更多申请</button>
      <form v-if="selectedId" class="editor agreement-editor" @submit.prevent="select"><fieldset :disabled="frozen" @input="changed" @change="changed"><h2>这次约定解决什么</h2>
       <label for="agreement-deliverables">交付内容<textarea id="agreement-deliverables" v-model="agreement.deliverables" required maxlength="4000" rows="3"></textarea></label>
       <label for="agreement-criteria">怎样算完成<textarea id="agreement-criteria" v-model="agreement.acceptance_criteria" required maxlength="4000" rows="3"></textarea></label>
       <label for="agreement-excluded">不包含哪些工作<textarea id="agreement-excluded" v-model="agreement.excluded_scope" required maxlength="2000" rows="2"></textarea></label>
       <label for="agreement-revisions">约定内最多修改几次<input id="agreement-revisions" v-model.number="agreement.max_revisions" type="number" required min="0" max="20"></label>
       <label class="check"><input v-model="requesterConfirmed" type="checkbox" required>我确认这份约定。帮助者确认同一份内容后才开始</label><button>确认约定并邀请选定帮助者</button>
      </fieldset></form>
     </section>
     <form v-else class="editor section-rule" @submit.prevent="apply"><fieldset :disabled="frozen" @input="changed"><h2>{{ownApplication?'我的申请':'我可以帮忙'}}</h2><p v-if="ownApplication" class="muted">{{label(ownApplication.state)}}。申请内容仅自己和发帖人可见。</p>
      <label for="help-approach">你会怎样帮助？<textarea id="help-approach" v-model="application.approach" required maxlength="4000" rows="4"></textarea></label><label for="help-estimate">需要哪些条件、预计怎样安排？<input id="help-estimate" v-model="application.estimate" required maxlength="400"></label>
      <div class="form-actions"><button>{{ownApplication?'更新并重新申请':'申请提供帮助'}}</button><button v-if="ownApplication?.state==='active'" type="button" class="quiet" @click="withdraw">撤回申请</button></div>
     </fieldset></form>
    </template>
    <p v-if="session.status!=='member'&&item.state==='open'" class="muted">登录后可以申请帮助。申请不会公开给其他申请者。</p>
    <form v-if="item.viewer_is_author&&['draft','open'].includes(item.state)" class="editor section-rule" @submit.prevent="close"><fieldset :disabled="frozen" @input="changed"><details><summary>暂时不需要帮助了</summary><label for="help-close">关闭原因<textarea id="help-close" v-model="reason" required maxlength="2000" rows="2"></textarea></label><button class="quiet">关闭这条需求</button></details></fieldset></form>
   </article>
   <template v-else-if="mine"><h2>我参与的协作</h2><p v-if="!myCases.length&&!loading" class="muted">还没有选定的协作。</p><article v-for="c in myCases" :key="c.id" class="help-row"><RouterLink :to="{name:'case-detail',params:{id:c.id}}">{{c.title}}</RouterLink><span>{{label(c.state)}} · {{c.viewer_role==='requester'?'发帖人':'帮助者'}}</span></article><button v-if="caseNext" class="quiet" :disabled="loading||frozen" @click="more('cases')">更多协作</button><h2>我发起的需求与草稿</h2><p v-if="!myRequests.length&&!loading" class="muted">还没有需求或草稿。</p><article v-for="h in myRequests" :key="h.id" class="help-row"><RouterLink :to="{name:'help-detail',params:{id:h.id}}">{{h.title}}</RouterLink><span>{{label(h.state)}} · {{label(h.visibility||'')}}</span></article><button v-if="requestNext" class="quiet" :disabled="loading||frozen" @click="more('requests')">更多需求</button></template>
   <template v-else-if="reviewing"><p class="muted">只审核脱敏公开说明；不能因此读取私有背景或协作材料，不能审核自己的需求。</p><form v-for="row in reviewRows" :key="row.id" class="editor section-rule" @submit.prevent="review(row)"><fieldset :disabled="frozen" @input="changed" @change="changed"><h2>{{row.title}}</h2><PlainText :text="row.summary"/><label>复核结果<select v-model="row.publish" required><option value="">请选择</option><option value="true">通过并公开招募</option><option value="false">不公开</option></select></label><label>复核理由<textarea v-model="row.reason" required maxlength="2000" rows="3"></textarea></label><button>提交需求复核</button></fieldset></form><p v-if="!reviewRows.length&&!loading" class="muted">本批没有待审需求。</p><button v-if="next" class="quiet" :disabled="loading||frozen" @click="more('reviews')">下一批需求</button></template>
   <template v-else-if="!detail&&!editing"><p class="muted">先申请、再选定一个人，双方确认后才开始。当前只做免费协作，不提供悬赏支付。</p><article v-for="h in rows" :key="h.id" class="help-row"><div><RouterLink :to="{name:'help-detail',params:{id:h.id}}">{{h.title}}</RouterLink><p>{{h.summary.slice(0,160)}}</p><small>{{h.category}} · 免费试协作</small></div><span>{{label(h.state)}}</span></article><p v-if="!rows.length&&!loading&&!error" class="muted">还没有公开的求助或协作需求。</p><button v-if="next" class="quiet" :disabled="loading||frozen" @click="more('feed')">更多需求</button></template>
  </template>
  <button v-if="enabled&&!creating&&!busy" class="quiet refresh" type="button" :disabled="loading" @click="refresh">刷新当前页面</button>
 </section>
</template>

<style scoped>
.help-view{max-width:920px;min-width:0}.help-tabs{display:flex;gap:24px;flex-wrap:wrap;border-bottom:1px solid var(--line);padding-bottom:16px;margin-bottom:24px}.help-tabs a{padding:5px 0;color:var(--muted)}.help-tabs a.router-link-exact-active{color:var(--ink);font-weight:700}.help-toolbar{display:flex;justify-content:space-between;align-items:center;gap:20px;margin-bottom:24px;flex-wrap:wrap}.help-toolbar:empty{display:none}.help-view fieldset{border:0;padding:0;margin:0;min-width:0;display:grid;gap:20px}.help-view label{display:grid;gap:8px;font-size:17px}.help-view textarea{font-size:18px;line-height:1.8;resize:vertical}.form-columns{display:grid;grid-template-columns:1fr 1fr;gap:20px}.help-view .check{display:flex;align-items:flex-start;gap:10px;line-height:1.8}.check input{width:19px;min-width:19px;height:19px;margin-top:5px}.section-rule{border-top:1px solid var(--line);padding-top:26px;margin-top:30px}.help-row{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:24px;padding:24px 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}.help-row a{font-size:21px;font-weight:650;line-height:1.6}.help-row p{font-size:16px;color:var(--muted);margin:10px 0}.help-row span,.help-row small{font-size:14px;color:var(--muted)}.applicant-row{border-bottom:1px solid var(--line);padding:18px 0}.applicant-row h3{font-size:19px}.applicant-row small{font-size:14px;font-weight:400;color:var(--muted);margin-left:12px}.agreement-editor{margin-top:30px}.case-progress{display:flex;flex-wrap:wrap;gap:12px 32px;padding:15px 0 15px 22px;font-size:15px;color:var(--muted)}.case-progress .current{font-weight:700;color:var(--ink)}.help-view .refresh{margin-top:26px}.help-view .notice button{display:block;margin-top:12px}.help-view .reader h3{font-size:19px}.help-view .reader header h1{overflow-wrap:anywhere}
@media(max-width:680px){.help-tabs{gap:12px 20px;font-size:15px}.form-columns{grid-template-columns:1fr}.help-row{grid-template-columns:1fr;gap:12px}.help-row a{font-size:19px}.help-toolbar{align-items:stretch}.help-view textarea{font-size:17px}.help-view button{white-space:normal;min-height:44px}}
</style>
