<script setup lang="ts">
import {computed,nextTick,onUnmounted,ref,watch} from 'vue';
import {onBeforeRouteLeave} from 'vue-router';
import {api,CommunityError} from './api';
import {useCommunity} from './store';

type Kind='disputes'|'requests'|'grants';
type Row={id:string;case_id:string;title:string;case_version:number;state:string;reason:string|null;viewer_is_requester:boolean;expires_at:string|null;created_at:string;support_id:string|null;support_name:string|null;support_role:string|null;support_status:string|null;case_state:string};
type Permission='read'|'resolve'|'files'|'resolve_files';
type Attempt={path:string;payload:{request_id:string;expected_version:number;reason:string;case_id?:string;approve?:boolean;permission?:Permission};action:'request'|'approve'|'reject'};
const session=useCommunity();
const tab=ref<Kind>('disputes'),rows=ref<Row[]>([]),next=ref<string|null>(null),selected=ref<Row>();
const reason=ref(''),requestedScope=ref<Permission>('read'),allowRead=ref(false),allowResolve=ref(false),allowFiles=ref(false);
const loading=ref(false),busy=ref(false),error=ref(''),notice=ref(''),attempt=ref<Attempt>();
let generation=0,active=true;
const identity=computed(()=>session.status+':'+session.memberId);
const allowed=computed(()=>session.status==='member'&&session.role==='moderator');
const frozen=computed(()=>busy.value||loading.value||!!attempt.value);
const dirty=computed(()=>!!attempt.value||!!reason.value.trim()||allowRead.value||allowResolve.value||allowFiles.value);
const permission=computed<Permission>(()=>allowResolve.value?(allowFiles.value?'resolve_files':'resolve'):(allowFiles.value?'files':'read'));
const displayRows=computed(()=>{
 if(tab.value!=='grants')return rows.value.map(row=>({...row,grants:[] as Row[]}));
 const grouped=new Map<string,Row&{grants:Row[]}>();
 for(const row of rows.value){let group=grouped.get(row.case_id);if(!group){group={...row,grants:[]};grouped.set(row.case_id,group)}group.grants.push(row)}
 return [...grouped.values()];
});
const titles:Record<Kind,string>={disputes:'待介入争议',requests:'待审批申请',grants:'我的有效授权'};
const permissions:Record<Permission,string>={read:'只读私有内容（无处置、无文件下载）',resolve:'读取与处置争议（无文件下载）',files:'读取与附件下载（无处置）',resolve_files:'读取、处置争议与附件下载'};
function date(value:string|null){return value?new Date(value).toLocaleString('zh-CN'):'—'}
function scope(value:string){return permissions[value as Permission]||'未知范围，请重新核对'}
function mayApprove(row:Row){return !row.viewer_is_requester&&row.case_state==='disputed'&&!!row.support_id&&row.support_role==='moderator'&&row.support_status==='active'}
function clearForm(){selected.value=undefined;reason.value='';requestedScope.value='read';allowRead.value=false;allowResolve.value=false;allowFiles.value=false;attempt.value=undefined}
function clearAll(){generation++;rows.value=[];next.value=null;clearForm();loading.value=false;busy.value=false;error.value='';notice.value=''}
function fail(e:unknown){error.value=e instanceof Error?e.message:'操作未完成，请重试。';if(e instanceof CommunityError&&(e.status===401||e.code==='identity_changed'))void session.restore()}
async function load(more=false){
 if(!allowed.value||loading.value)return;const seq=++generation,who=identity.value,kind=tab.value;loading.value=true;error.value='';
 try{const result=await api<{items:Row[];next:string|null}>('support/'+(kind==='requests'?'access-requests':kind)+(more&&next.value?'?before='+encodeURIComponent(next.value):''));
  if(!active||seq!==generation||who!==identity.value||kind!==tab.value)return;
  if(more){const known=new Set(rows.value.map(r=>r.id));rows.value=[...rows.value,...result.items.filter(r=>!known.has(r.id))]}else rows.value=result.items;
  next.value=result.next;
 }catch(e){if(active&&seq===generation&&who===identity.value)fail(e)}finally{if(active&&seq===generation)loading.value=false}
}
function changeTab(kind:Kind){
 if(kind===tab.value||busy.value)return;
 if(dirty.value&&!confirm('还有未提交的说明或未确认的操作，切换会放弃这些输入。继续？'))return;
 clearForm();generation++;loading.value=false;tab.value=kind;rows.value=[];next.value=null;notice.value='';void load();
}
function choose(row:Row){
 if(frozen.value)return;
 if(row.case_state!=='disputed'||(tab.value==='requests'&&!mayApprove(row))){error.value='申请人或协作状态已变化，当前不能继续。请刷新核对。';return}
 if(dirty.value&&!confirm('重新选择会放弃当前填写。请按新记录的版本重新核对，继续？'))return;
 clearForm();selected.value={...row};notice.value='';error.value='';
 void nextTick(()=>document.getElementById('support-form-heading')?.focus());
}
function closeEditor(){if(!frozen.value&&(!dirty.value||leave()))clearForm()}
async function execute(operation:Attempt){
 if(!allowed.value||busy.value)return;
 const who=identity.value;attempt.value=operation;busy.value=true;error.value='';notice.value='';
 try{const result=await api<{replayed:boolean}>(operation.path,'POST',operation.payload);
  if(!active||who!==identity.value)return;
  clearForm();await load();
  if(!active||who!==identity.value)return;
  notice.value=result.replayed?'已确认上次操作，没有重复提交；是否仍有权限请以最新授权列表为准。':operation.action==='request'?'申请已提交，等待另一位独立管理员审批；尚未获得私有访问权限。':operation.action==='approve'?'审批已记录。被授权人需在“我的有效授权”中查看当前范围和到期时间。':'已拒绝申请，没有授予访问权限。';
 }catch(e){if(!active||who!==identity.value)return;if(e instanceof CommunityError&&e.status<500)attempt.value=undefined;fail(e);
  if(e instanceof CommunityError&&e.status===409)error.value+=' 可能已有待审申请、记录已处理或协作版本变化。先刷新列表并重新选择记录；不会自动改用新版本。';
  else if(attempt.value)error.value+=' 结果尚未确认，请用下方按钮重试同一次操作，原始填写已锁定。';
 }finally{if(active&&who===identity.value)busy.value=false}
}
function requestAccess(){
 const row=selected.value;if(!row||!reason.value.trim()||frozen.value)return;
 if(!confirm('仅提交介入申请，另一位独立管理员审批前不能读取私有内容。继续？'))return;
 void execute({path:'support/access-requests',payload:{request_id:crypto.randomUUID(),expected_version:row.case_version,case_id:row.case_id,
  reason:'申请范围：'+scope(requestedScope.value)+'。\n申请原因：'+reason.value.trim()},action:'request'});
}
function decide(approve:boolean){
 const row=selected.value;if(!row||!mayApprove(row)||!reason.value.trim()||frozen.value||(approve&&!allowRead.value))return;
 const range=approve?scope(permission.value):'拒绝，不授予任何权限';
 if(!confirm(range+'。接收人：'+row.support_name+'（'+row.support_id+'）。审批对象为协作 '+row.case_id+'，当前版本 '+row.case_version+'。确认记录本次决定？'))return;
 void execute({path:'support/access-requests/'+row.id+'/decisions',payload:{request_id:crypto.randomUUID(),expected_version:row.case_version,
  approve,permission:approve?permission.value:'read',reason:reason.value.trim()},action:approve?'approve':'reject'});
}
function retry(){if(attempt.value)void execute(attempt.value)}
function leave(){return !(dirty.value||busy.value)||confirm('还有未提交的说明或未确认的操作。离开会放弃草稿，但不会撤销已经提交的申请或审批。继续？')}
onBeforeRouteLeave(leave);
function unload(event:BeforeUnloadEvent){if(dirty.value||busy.value){event.preventDefault();event.returnValue=''}}
window.addEventListener('beforeunload',unload);
watch([identity,()=>session.role],()=>{clearAll();if(allowed.value)void load()},{immediate:true});
onUnmounted(()=>{active=false;generation++;window.removeEventListener('beforeunload',unload)});
</script>

<template>
 <section aria-labelledby="support-access-heading">
  <h2 id="support-access-heading">申请、审批与限时访问</h2>
  <p class="muted">支持人员先申请，由另一位与协作无关的管理员审批。管理员身份本身不能读取私有协作，读取也不等于能处置或下载文件。</p>
  <p v-if="!allowed" class="muted">只有社区管理员可以使用支持授权管理。</p>
  <template v-else>
   <nav class="support-tabs" aria-label="支持授权队列"><button v-for="kind in (['disputes','requests','grants'] as Kind[])" :key="kind" type="button" class="quiet" :class="{active:tab===kind}" :aria-pressed="tab===kind" :disabled="busy" @click="changeTab(kind)">{{titles[kind]}}</button></nav>
   <p v-if="error" role="alert" class="error">{{error}}</p><p v-if="notice" role="status" class="notice">{{notice}}</p>
   <div v-if="attempt" class="notice"><p>上次结果尚未确认。不会换请求编号或重复增加授权。</p><button type="button" :disabled="busy" @click="retry">{{busy?'确认中…':'重试确认上次操作'}}</button></div>
   <div class="support-list-heading"><h3>{{titles[tab]}}</h3><button type="button" class="quiet" :disabled="loading||frozen" @click="load()">刷新队列</button></div>
   <p class="muted" v-if="tab==='disputes'">这里只显示有资格申请介入的争议摘要，不含私有背景、沟通或附件。申请后不会自动打开协作。</p>
   <p class="muted" v-else-if="tab==='requests'">先读申请原因，再明确批准范围。同一协作的参与者和申请人本人不能审批；记录已过期或状态已变化时，服务器会拒绝。</p>
   <p class="muted" v-else>这里只列服务器返回的当前有效授权；过期后刷新会移除。到期时间以服务器实时校验为准，旧页面上的入口不保证仍有权限。同一协作的多条授权合并展示，每条独立到期。此处不是历史授权记录。</p>
   <p v-if="loading&&!rows.length" role="status">正在读取队列…</p>
   <p v-else-if="!rows.length&&!error" class="support-empty">{{tab==='grants'?'当前没有有效授权；可先从待介入争议提交申请。':tab==='requests'?'当前没有待审批申请。':'当前没有需要介入的争议。'}}</p>
   <ul class="support-list">
    <li v-for="row in displayRows" :key="tab==='grants'?row.case_id:row.id" class="support-row" :data-case-id="row.case_id" :data-record-id="row.id">
     <div><h3>{{row.title}}</h3><p class="support-meta">协作 {{row.case_id}} · 版本 {{row.case_version}}<br>{{date(row.created_at)}}<span v-if="tab==='requests'"> · {{row.viewer_is_requester?'我发起的，不能自批':'其他支持人员发起'}}</span></p><p v-if="row.support_id" class="support-meta support-recipient">授权接收人：{{row.support_name}}（{{row.support_id}}）</p><p v-if="row.case_state!=='disputed'&&tab!=='grants'" class="muted">协作已不在争议状态，不能按此记录继续授权。</p><p v-if="row.reason" class="support-reason">{{row.reason}}</p><ul v-if="tab==='grants'" class="support-grant-scopes"><li v-for="grant in row.grants" :key="grant.id"><strong>{{scope(grant.state)}}</strong><br><span class="muted">到期：{{date(grant.expires_at)}}</span></li></ul></div>
     <RouterLink v-if="tab==='grants'" class="quiet" :to="{name:'case-detail',params:{id:row.case_id},query:{from:'support'}}">进入授权协作</RouterLink>
     <span v-else-if="tab==='requests'&&row.viewer_is_requester" class="muted">等待独立审批</span>
     <button v-else type="button" class="quiet" :disabled="frozen||row.case_state!=='disputed'||(tab==='requests'&&!mayApprove(row))" @click="choose(row)">{{tab==='disputes'?'申请介入':'核对并审批'}}</button>
    </li>
   </ul>
   <button v-if="next" type="button" class="quiet" :disabled="loading||frozen" @click="load(true)">读取更多记录</button>
   <section v-if="selected" class="support-editor" aria-labelledby="support-form-heading">
    <h3 id="support-form-heading" tabindex="-1">{{tab==='disputes'?'申请介入':'审批申请'}}：{{selected.title}}</h3><p class="support-meta">协作 {{selected.case_id}}，按版本 {{selected.case_version}} 核对。刷新队列不会自动更换这份草稿的版本。</p>
    <p v-if="selected.support_id" class="support-meta">授权接收人：{{selected.support_name}}（{{selected.support_id}}）</p><p v-if="selected.reason" class="support-reason">申请说明：{{selected.reason}}</p>
    <form class="editor" @submit.prevent="tab==='disputes'?requestAccess():decide(true)">
     <fieldset :disabled="frozen">
      <template v-if="tab==='disputes'"><label for="support-request-scope">希望申请的范围</label><select id="support-request-scope" v-model="requestedScope"><option v-for="(text,key) in permissions" :key="key" :value="key">{{text}}</option></select><label for="support-reason">申请原因</label></template>
      <template v-else><h4>本次允许的权限</h4><label class="check"><input v-model="allowRead" type="checkbox">允许查看本协作的私有内容</label><label class="check"><input v-model="allowResolve" type="checkbox">额外允许处置争议（恢复或结束协作）</label><label class="check"><input v-model="allowFiles" type="checkbox">单独允许下载本协作附件</label><p class="muted">下载和处置互相独立，均不默认授予。授权为服务器配置的限时权限，不会永久有效。</p><label for="support-reason">审批依据</label></template>
      <textarea id="support-reason" v-model="reason" required :maxlength="tab==='disputes'?1700:2000" rows="4" placeholder="说明为何需要介入、依据和范围，不要粘贴与处理无关的隐私。"></textarea>
     </fieldset>
     <div class="support-actions"><button :disabled="frozen||!reason.trim()||(tab==='requests'&&!allowRead)">{{tab==='disputes'?'提交介入申请':'批准所选权限'}}</button><button v-if="tab==='requests'" type="button" class="quiet" :disabled="frozen||!reason.trim()" @click="decide(false)">拒绝申请</button><button type="button" class="quiet" :disabled="frozen" @click="closeEditor">收起填写</button></div>
    </form>
   </section>
  </template>
 </section>
</template>

<style scoped>
.support-tabs,.support-list-heading,.support-actions{display:flex;gap:12px;align-items:center;flex-wrap:wrap}.support-tabs{margin:25px 0}.support-tabs .active{border-color:var(--accent);color:var(--accent);font-weight:700}.support-list-heading{justify-content:space-between;border-top:1px solid var(--line);padding-top:22px}.support-list{list-style:none;padding:0;margin:0}.support-row{display:flex;justify-content:space-between;align-items:flex-start;gap:24px;border-bottom:1px solid var(--line);padding:24px 0}.support-row>div{flex:1;min-width:0}.support-row>.quiet,.support-row>span{flex-shrink:0}.support-row h3{font-size:21px;margin:0;overflow-wrap:anywhere}.support-meta{font-size:14px;color:var(--muted);overflow-wrap:anywhere}.support-reason{white-space:pre-wrap;overflow-wrap:anywhere}.support-grant-scopes{list-style:none;padding:0}.support-grant-scopes li{padding:8px 0}.support-editor{border-top:2px solid var(--line);margin-top:30px;padding-top:24px;scroll-margin-top:24px}.support-editor label:not(.check){display:block;margin-top:18px}.support-editor fieldset{border:0;padding:0;margin:0;min-width:0}.support-editor .check{display:flex;align-items:flex-start;gap:12px;margin:13px 0}.support-editor .check input{margin-top:5px}.support-actions{margin-top:20px}.support-empty{padding:28px 0;color:var(--muted)}@media(max-width:680px){.support-row{display:block}.support-row>.quiet,.support-row>span{display:inline-flex;margin-top:12px}.support-tabs{gap:8px}.support-tabs button{font-size:15px;padding:9px 12px}.support-editor h3{overflow-wrap:anywhere}}
</style>
