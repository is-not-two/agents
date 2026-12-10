<script setup lang="ts">
import {computed,onUnmounted,ref,watch} from "vue";
import {api,CommunityError} from "./api";
import {useCommunity} from "./store";
import PlainText from "./PlainText.vue";
type Row={id:string;display_name:string;role:string;status:string;status_reason:string;version:number;
 sessions:number;created_at:string;last_action:string|null;last_action_at:string|null};
type Audit={id:string;actor_id:string;actor_name:string;target_id:string;target_name:string;action:string;
 before_state:{status:string;role:string;reason:string};after_state:{status:string;role:string;reason:string};
 reason:string;created_at:string};
const session=useCommunity();
const rows=ref<Row[]>([]),next=ref<string|null>(null),audits=ref<Audit[]>([]),auditNext=ref<string|null>(null);
const query=ref(""),loading=ref(false),busy=ref<string|null>(null),error=ref(""),notice=ref(""),denied=ref(false);
const target=ref<Row|null>(null),command=ref<"suspend"|"restore"|"set_role"|"revoke_sessions">("suspend");
const reason=ref(""),role=ref<"member"|"moderator">("member"),attempts=new Map<string,string>();
let active=true;
const labels:Record<string,string>={suspend:"停用账号",restore:"恢复账号",set_role:"调整角色",revoke_sessions:"踢下线"};
const member=computed(()=>session.status==="member");
function date(value:string|null){return value?new Date(value).toLocaleString("zh-CN"):"—"}
function fail(e:unknown){
 if(e instanceof CommunityError&&e.status===403){denied.value=true;error.value="当前账号不是社区管理员，无法使用成员治理。";return}
 error.value=e instanceof Error?e.message:"操作未完成，请重试。";
 if(e instanceof CommunityError&&(e.status===401||e.code==="identity_changed"))void session.restore();
}
async function load(){
 if(!member.value||loading.value)return;
 loading.value=true;error.value="";
 try{
  const data=await api<{items:Row[];next:string|null}>("admin/members?q="+encodeURIComponent(query.value));
  if(!active)return;
  rows.value=data.items;next.value=data.next;denied.value=false;
  await loadAudit();
 }catch(e){if(active)fail(e)}finally{if(active)loading.value=false}
}
async function loadAudit(){
 try{
  const data=await api<{items:Audit[];next:string|null}>("admin/audit");
  if(active){audits.value=data.items;auditNext.value=data.next}
 }catch{/* 审计读取失败不影响名单 */}
}
function pick(row:Row,kind:"suspend"|"restore"|"set_role"|"revoke_sessions"){
 target.value=row;command.value=kind;reason.value="";role.value=row.role==="moderator"?"member":"moderator";
 notice.value="";error.value="";
}
async function submit(){
 const row=target.value;if(!row||busy.value)return;
 if(command.value==="suspend"&&!reason.value.trim()){error.value="停用必须填写原因。";return}
 if(command.value==="set_role"&&!reason.value.trim()){error.value="调整角色必须填写原因。";return}
 const key=row.id+":"+command.value+":"+row.version;
 const requestId=attempts.get(key)||crypto.randomUUID();
 attempts.set(key,requestId);
 busy.value=row.id;error.value="";notice.value="";
 try{
  const body:Record<string,unknown>={request_id:requestId,expected_version:row.version,command:command.value,reason:reason.value.trim()};
  if(command.value==="set_role")body.role=role.value;
  const result=await api<{item:{status:string;role:string;sessions_revoked:number;version:number}}>(
   "admin/members/"+row.id+"/commands","POST",body);
  if(!active)return;
  attempts.delete(key);target.value=null;
  await load();
  const what=labels[command.value];
  notice.value=what+"已完成："+result.item.status+" · "+result.item.role+
   (result.item.sessions_revoked?`（吊销 ${result.item.sessions_revoked} 个会话）`:"");
 }catch(e){
  if(!active)return;
  if(e instanceof CommunityError&&e.status<500)attempts.delete(key);
  fail(e);
 }finally{if(active)busy.value=null}
}
watch(()=>session.status,value=>{if(value==="member")void load();else{rows.value=[];audits.value=[]}},{immediate:true});
onUnmounted(()=>{active=false});
</script>

<template>
 <section id="admin-members" aria-labelledby="admin-heading">
  <header class="list-heading"><h2 id="admin-heading">全部成员</h2><span>共 {{rows.length}} 位（最多显示 25）</span></header>
  <p class="muted">只有社区管理员能用。停用会立即吊销该账号的全部会话并禁止再登录；不能治理自己，也不能停用或降级最后一位管理员。每次操作都留痕可查。</p>
  <p v-if="denied" role="alert" class="error">{{error}}</p>
  <p v-else-if="error" role="alert" class="error">{{error}}</p>
  <p v-if="notice" class="notice" role="status">{{notice}}</p>
  <p v-if="!member" class="muted">登录交流区后可管理成员。</p>
  <template v-else>
   <form class="editor" @submit.prevent="load"><label for="admin-query">按名称查找<input id="admin-query" v-model="query" maxlength="80" placeholder="留空显示全部"></label><button :disabled="loading">{{loading?"读取中…":"查询"}}</button></form>
   <p v-if="loading&&!rows.length" role="status">正在读取成员…</p>
   <table v-else-if="rows.length" class="member-table">
    <thead><tr><th scope="col">成员</th><th scope="col">角色</th><th scope="col">状态</th><th scope="col">会话</th><th scope="col">最近治理</th><th scope="col">操作</th></tr></thead>
    <tbody>
     <tr v-for="row in rows" :key="row.id" :class="{suspended:row.status==='suspended'}">
      <td><strong>{{row.display_name}}</strong><small>{{row.id.slice(0,8)}}… · 加入 {{date(row.created_at)}}</small></td>
      <td>{{row.role==='moderator'?'管理员':'成员'}}</td>
      <td>{{row.status==='suspended'?'已停用':'正常'}}<small v-if="row.status_reason">{{row.status_reason}}</small></td>
      <td>{{row.sessions}}</td>
      <td><small>{{row.last_action?labels[row.last_action]||row.last_action:'—'}}<br>{{date(row.last_action_at)}}</small></td>
      <td class="member-actions">
       <button v-if="row.status==='active'" type="button" class="quiet" :disabled="busy===row.id" @click="pick(row,'suspend')">停用</button>
       <button v-else type="button" class="quiet" :disabled="busy===row.id" @click="pick(row,'restore')">恢复</button>
       <button type="button" class="quiet" :disabled="busy===row.id" @click="pick(row,'set_role')">{{row.role==='moderator'?'降为成员':'升为管理员'}}</button>
       <button type="button" class="quiet" :disabled="busy===row.id||row.sessions===0" @click="pick(row,'revoke_sessions')">踢下线</button>
      </td>
     </tr>
    </tbody>
   </table>
   <p v-else class="muted">没有匹配的成员。</p>
   <p v-if="next"><button type="button" class="quiet" :disabled="loading" @click="load">读取更多成员</button></p>

   <section v-if="target" class="work-section">
    <h3>{{labels[command]}}：{{target.display_name}}</h3>
    <p class="muted">版本 {{target.version}} · 当前 {{target.status==='suspended'?'已停用':'正常'}} · {{target.role==='moderator'?'管理员':'成员'}}</p>
    <form class="editor" @submit.prevent="submit">
     <fieldset :disabled="!!busy">
      <label v-if="command==='set_role'" for="admin-role">改为<select id="admin-role" v-model="role"><option value="member">成员</option><option value="moderator">管理员</option></select></label>
      <label for="admin-reason">{{command==='revoke_sessions'?'备注（可不填）':'原因（必填，会写进留痕）'}}<textarea id="admin-reason" v-model="reason" :required="command!=='revoke_sessions'" maxlength="500" rows="3"></textarea></label>
      <p v-if="command==='suspend'" class="muted">停用会立刻吊销该账号所有会话，对方已登录的页面会失效。</p>
      <p v-if="command==='set_role'&&role==='member'" class="muted">降为普通成员时会同时吊销其会话，避免旧会话仍按管理员执行。</p>
      <div class="member-actions"><button :disabled="!!busy">{{busy?'提交中…':'确认'+labels[command]}}</button><button type="button" class="quiet" @click="target=null">取消</button></div>
     </fieldset>
    </form>
   </section>

   <section class="work-section">
    <h3>治理留痕</h3>
    <p v-if="!audits.length" class="muted">还没有治理动作。</p>
    <ul v-else class="notice-list">
     <li v-for="row in audits" :key="row.id">
      <p><strong>{{row.actor_name}}</strong> {{labels[row.action]||row.action }} <strong>{{row.target_name}}</strong><span class="muted"> · {{date(row.created_at)}}</span></p>
      <PlainText v-if="row.reason" :text="row.reason" />
      <p class="muted">{{row.before_state.status}}/{{row.before_state.role}} → {{row.after_state.status}}/{{row.after_state.role}}</p>
     </li>
    </ul>
   </section>
  </template>
 </section>
</template>

<style scoped>
#admin-members{min-width:0}.list-heading{display:flex;gap:16px;justify-content:space-between;align-items:baseline;flex-wrap:wrap}
.member-table{width:100%;border-collapse:collapse;margin:14px 0 6px;font-size:15px}
.member-table th,.member-table td{text-align:left;padding:10px 12px;border-bottom:1px solid var(--line);vertical-align:top}
.member-table th{font-weight:600;color:var(--muted);font-size:14px}
.member-table small{display:block;color:var(--muted);font-size:13px;margin-top:4px}
.member-table tr.suspended td{background:#f8f1ec}
.member-actions{display:flex;gap:8px;flex-wrap:wrap}
.member-actions button{min-height:36px}
@media(max-width:760px){.member-table,.member-table thead,.member-table tbody,.member-table tr,.member-table td{display:block}
 .member-table thead{position:absolute;left:-9999px}.member-table tr{border-bottom:1px solid var(--line);padding:10px 0}
 .member-table td{border:0;padding:4px 0}.member-actions{margin-top:6px}}
</style>
