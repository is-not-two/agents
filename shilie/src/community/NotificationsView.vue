<script setup lang="ts">
import {computed,onUnmounted,ref,watch} from "vue";
import {useRoute} from "vue-router";
import {api,CommunityError} from "./api";
import {useCommunity} from "./store";
import PlainText from "./PlainText.vue";
type Notice={id:string;case_id:string|null;request_id:string|null;kind:string;reason:string;new_version:number;title:string;case_state:string;visibility:string;read_at:string|null;created_at:string};
const route=useRoute(),session=useCommunity();
const items=ref<Notice[]>([]),next=ref<string|null>(null),unread=ref(0),loading=ref(false),busy=ref<string|null>(null),error=ref(""),notice=ref("");
const attempts=ref(new Map<string,string>());
let active=true;
const kindLabels:Record<string,string>={selected:"已选定帮助者",agreement_accepted:"双方确认约定",message_sent:"新的协作消息",delivery_submitted:"帮助者提交了交付版本",revision_requested:"作者提出了约定内修改",delivery_accepted:"验收已确认",termination_requested:"对方提出共同终止",termination_confirm:"对方确认终止",termination_reject:"对方拒绝终止请求，继续协作",termination_withdraw:"对方撤回终止请求",dispute_opened:"协作进入争议处理",dispute_resume:"争议已处置：恢复协作",dispute_cancel:"争议已处置：结束协作",apply:"有人申请了你的求助或协作",update_application:"申请人更新了申请",withdraw:"申请人撤回了申请",review:"求助或协作的审核结果已出",close:"求助或协作已关闭",};
const label=(kind:string)=>kindLabels[kind]||kind;
const member=computed(()=>session.status==="member");
function fail(e:unknown){error.value=e instanceof Error?e.message:"暂时无法读取通知，请重试。";if(e instanceof CommunityError&&(e.status===401||e.code==="identity_changed"))void session.restore()}
async function load(more=false){
 if(!member.value||loading.value)return;
 loading.value=true;error.value="";notice.value="";
 try{
  const data=await api<{items:Notice[];next:string|null;unread:number}>("notifications"+(more&&next.value?"?before="+encodeURIComponent(next.value):""));
  if(!active)return;
  if(more){const seen=new Set(items.value.map(x=>x.id));items.value=[...items.value,...data.items.filter(x=>!seen.has(x.id))]}
  else items.value=data.items;
  next.value=data.next;unread.value=data.unread;
 }catch(e){if(active)fail(e)}finally{if(active)loading.value=false}
}
async function markRead(row:Notice){
 if(busy.value||!member.value||row.read_at)return;
 const attempt={id:row.id,request_id:attempts.value.get(row.id)||crypto.randomUUID()};
 attempts.value.set(row.id,attempt.request_id);
 busy.value=row.id;error.value="";notice.value="";
 try{
  const result=await api<{id:string;read_at:string;replayed:boolean}>("notifications/"+row.id+"/read","POST",{request_id:attempt.request_id});
  if(!active)return;
  row.read_at=result.read_at;attempts.value.delete(row.id);unread.value=Math.max(0,unread.value-1);
  window.dispatchEvent(new CustomEvent("community-notifications-changed"));
 }catch(e){if(active)fail(e)}finally{if(active)busy.value=null}
}
function date(value:string){return new Date(value).toLocaleString("zh-CN")}
watch(()=>session.status,value=>{if(value==="member")void load();else{items.value=[];next.value=null;unread.value=0}},{immediate:true});
onUnmounted(()=>{active=false});
</script>

<template>
 <section id="notifications" aria-labelledby="notifications-heading">
  <div class="list-heading"><span>最近 30 天内的协作事件</span><span>未读 {{unread}}</span></div>
  <p v-if="!member" class="muted">登录交流区后可查看与自己有关的通知；通知只包含你参与的协作。</p>
  <template v-else>
   <p v-if="loading&&!items.length" role="status">正在读取通知…</p>
   <p v-else-if="!items.length" class="muted">暂时没有通知。有人申请你的求助或协作、审核结果出来、对方发消息或交付时，这里会出现提醒。</p>
   <ul v-else class="notice-list" aria-live="polite">
    <li v-for="row in items" :key="row.id" :class="{unread:!row.read_at}">
     <p><strong>{{label(row.kind)}}</strong><span v-if="!row.read_at" class="pill">未读</span><span class="muted"> · {{date(row.created_at)}}</span></p>
     <PlainText v-if="row.reason" :text="row.reason" />
     <p class="muted">{{row.case_id?'协作':'求助与协作'}}：{{row.title}} · 当前状态：{{row.case_state}}</p>
     <p><RouterLink v-if="row.case_id" class="quiet" :to="{name:'case-detail',params:{id:row.case_id}}">打开私有协作</RouterLink><RouterLink v-else class="quiet" :to="{name:'help-detail',params:{id:row.request_id}}">打开求助与协作</RouterLink>
      <button v-if="!row.read_at" type="button" class="quiet" :disabled="busy===row.id" @click="markRead(row)">{{busy===row.id?"正在标记…":"标记已读"}}</button></p>
    </li>
   </ul>
   <p v-if="next"><button type="button" class="quiet" :disabled="loading" @click="load(true)">{{loading?"正在读取…":"读取更早的通知"}}</button></p>
  </template>
  <p v-if="notice" class="notice" role="status">{{notice}}</p>
  <div v-if="error" class="error" role="alert"><p>{{error}}</p><button class="quiet" type="button" :disabled="loading" @click="load()">重新读取</button></div>
 </section>
</template>
