<script setup lang="ts">
import {computed,onUnmounted,ref,watch} from 'vue';
import {onBeforeRouteLeave} from 'vue-router';
import {api,CommunityError} from './api';
import {useCommunity} from './store';

type Rule={id:string;action:'block'|'review';mode:'phrase'|'word';terms:string[];match?:'any'|'all';review_context?:string[]};
type Policy={version:string;max_chars:number;rules:Rule[]};
type Snapshot={revision:number;policy:Policy;digest:string;source:'file'|'database';reason:string;created_at?:string};
type History={revision:number;version:string;digest:string;created_at:string;reason:string;actor_name:string};
type Editable=Omit<Rule,'terms'|'review_context'>&{termsText:string;contextText:string};
type Publication={request_id:string;expected_revision:number;expected_digest:string;policy:Policy;reason:string};
const session=useCommunity();
const current=ref<Snapshot>(),rows=ref<Editable[]>([]),version=ref(''),limit=ref(20000),reason=ref('');
const history=ref<History[]>([]),next=ref<number|null>(null),picked=ref<Snapshot>();
const sample=ref(''),preview=ref<{action:string;rule_ids:string[];version:string;digest:string}>();
const loading=ref(false),busy=ref(false),error=ref(''),notice=ref(''),loaded=ref(''),attempt=ref<Publication>();
let generation=0,active=true;
const identity=computed(()=>session.status+':'+session.memberId);
const canManage=computed(()=>session.status==='member'&&session.role==='moderator');
function lines(value:string){return value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean)}
function policy():Policy{return {version:version.value,max_chars:limit.value,rules:rows.value.map(r=>({id:r.id,action:r.action,mode:r.mode,terms:lines(r.termsText),match:r.match||'any',review_context:lines(r.contextText)}))}}
const dirty=computed(()=>!!current.value&&(JSON.stringify(policy())!==loaded.value||!!reason.value.trim()));
function install(value:Policy){version.value=value.version;limit.value=value.max_chars;rows.value=value.rules.map(r=>({...r,match:r.match||'any',termsText:r.terms.join('\n'),contextText:(r.review_context||[]).join('\n')}));preview.value=undefined}
function clear(){generation++;current.value=undefined;rows.value=[];history.value=[];next.value=null;picked.value=undefined;version.value='';reason.value='';sample.value='';preview.value=undefined;attempt.value=undefined;loaded.value='';loading.value=false;busy.value=false;error.value='';notice.value=''}
function fail(e:unknown){error.value=e instanceof Error?e.message:'操作未完成，请重试。';if(e instanceof CommunityError&&(e.status===401||e.code==='identity_changed'))void session.restore()}
async function load(ask=true){
 if(!canManage.value||loading.value||busy.value)return;
 if(ask&&(dirty.value||attempt.value)&&!confirm('重新读取会放弃尚未保存的词库修改，已发布的历史不会删除。继续？'))return;
 const seq=++generation,who=identity.value;loading.value=true;error.value='';
 try{const data=await api<{item:Snapshot}>('admin/content-policy');if(!active||seq!==generation||who!==identity.value)return;
  current.value=data.item;install(data.item.policy);reason.value='';attempt.value=undefined;loaded.value=JSON.stringify(policy());
  await loadHistory(false,seq);
 }catch(e){if(active&&seq===generation)fail(e)}finally{if(active&&seq===generation)loading.value=false}
}
async function loadHistory(more=false,seq=generation){
 try{const data=await api<{items:History[];next:number|null}>('admin/content-policy/history'+(more&&next.value?'?before='+next.value:''));if(active&&seq===generation){history.value=more?[...history.value,...data.items]:data.items;next.value=data.next}}
 catch(e){if(active&&seq===generation)fail(e)}
}
async function viewHistory(revision:number){const seq=generation;error.value='';try{const data=await api<{item:Snapshot}>('admin/content-policy?revision='+revision);if(active&&seq===generation)picked.value=data.item}catch(e){if(active&&seq===generation)fail(e)}}
function draftHistory(){if(!picked.value)return;if(dirty.value&&!confirm('用历史内容替换当前草稿？不会改变已经生效的词库。'))return;install(picked.value.policy);version.value=version.value.slice(0,40)+'.restore-'+Date.now();reason.value='参考历史版本 '+picked.value.policy.version+' 起草新版本';picked.value=undefined;notice.value='已载入草稿，尚未发布；请检查并使用新的版本号。'}
async function test(){
 if(busy.value||attempt.value||!sample.value.trim())return;const seq=generation;busy.value=true;error.value='';preview.value=undefined;
 try{const data=await api<{action:string;rule_ids:string[];version:string;digest:string}>('admin/content-policy/preview','POST',{policy:policy(),sample:sample.value});if(active&&seq===generation)preview.value=data}
 catch(e){if(active&&seq===generation)fail(e)}finally{if(active&&seq===generation)busy.value=false}
}
async function publish(){
 if(!current.value||busy.value)return;
 if(!attempt.value){
  if(!reason.value.trim()){error.value='请填写本次修改的原因。';return}
  if(version.value===current.value.policy.version){error.value='发布必须填写未使用过的新版本号。';return}
  if(!confirm(rows.value.length?'发布后新提问、回复和求助协作会按这套规则检查。确认发布？':'当前没有任何关键词规则，发布会停用关键词拦截。确认发布？'))return;
  attempt.value={request_id:crypto.randomUUID(),expected_revision:current.value.revision,expected_digest:current.value.digest,policy:policy(),reason:reason.value.trim()};
 }
 const seq=generation,who=identity.value;busy.value=true;error.value='';notice.value='';
 try{const result=await api<{item:{revision:number;current_revision:number;replayed:boolean}}>('admin/content-policy','POST',attempt.value);
  if(!active||seq!==generation)return;attempt.value=undefined;busy.value=false;await load(false);
  if(!active||who!==identity.value)return;
  notice.value=result.item.replayed?'已确认上次发布结果，没有重复发布。当前生效版本已重新读取。':'发布成功，后续新提交使用新规则；旧内容不会自动重新审核。';
 }catch(e){if(active&&seq===generation){if(e instanceof CommunityError&&e.status<500)attempt.value=undefined;fail(e);if(attempt.value)error.value+=' 发布结果可能未返回，请重试本次发布，不要另建请求。'}}
 finally{if(active&&seq===generation)busy.value=false}
}
watch([identity,()=>session.role],()=>{clear();if(canManage.value)void load(false)},{immediate:true});
watch([version,limit,rows,sample],()=>{preview.value=undefined},{deep:true});
function beforeUnload(e:BeforeUnloadEvent){if(dirty.value||attempt.value){e.preventDefault();e.returnValue=''}}
window.addEventListener('beforeunload',beforeUnload);
onBeforeRouteLeave(()=>!(dirty.value||attempt.value)||confirm('词库修改尚未发布。确定离开并放弃草稿？'));
onUnmounted(()=>{active=false;generation++;window.removeEventListener('beforeunload',beforeUnload)});
</script>

<template>
 <section aria-labelledby="policy-heading">
  <h2 id="policy-heading">当前规则与发布</h2>
  <p class="muted">区分明确阻断和存疑复核。关键词不是完整审核能力；图片和附件仍走独立检查。</p>
  <p v-if="error" class="error" role="alert">{{error}}</p><p v-if="notice" class="notice" role="status">{{notice}}</p>
  <p v-if="!canManage" class="muted">只有社区管理员可以读取、测试或发布规则。</p>
  <p v-else-if="loading&&!current" role="status">正在读取当前规则…</p>
  <template v-else-if="current">
   <p class="policy-source">当前生效：<strong>{{current.policy.version}}</strong> · 修订 {{current.revision}} · {{current.source==='file'?'配置文件':'数据库托管'}}<br><small>摘要 {{current.digest}}</small></p>
   <p v-if="current.source==='file'" class="notice">首次发布会归档当前配置并切换到数据库管理；此后修改配置文件不会覆盖已托管的规则。</p>
   <form class="editor" @submit.prevent="publish">
    <fieldset :disabled="busy||loading||!!attempt">
     <div class="policy-fields"><label>新版本号<input v-model="version" required maxlength="64" pattern="[A-Za-z0-9][A-Za-z0-9._-]{0,63}" autocomplete="off"></label><label>正文最大字数<input v-model.number="limit" type="number" min="1" max="20000" required></label></div>
     <section v-for="(rule,index) in rows" :key="index" class="policy-rule" :aria-labelledby="'rule-'+index">
      <header class="policy-rule-head"><h3 :id="'rule-'+index">规则 {{index+1}}</h3><button type="button" class="quiet" @click="rows.splice(index,1)">删除此规则</button></header>
      <div class="policy-fields"><label>规则标识<input v-model="rule.id" required maxlength="64" pattern="[a-z][a-z0-9-]{0,63}"></label><label>处理方式<select v-model="rule.action" aria-label="处理方式"><option value="review">转人工复核</option><option value="block">阻止发布</option></select></label></div>
      <div class="policy-fields"><label>匹配模式<select v-model="rule.mode" aria-label="匹配模式"><option value="phrase">短语匹配（适合中文）</option><option value="word">英文完整词匹配</option></select></label><label>命中条件<select v-model="rule.match" aria-label="命中条件"><option value="any">任一词命中</option><option value="all">所有词同时命中</option></select></label></div>
      <label>关键词（每行一个，最多16个）<textarea v-model="rule.termsText" rows="3" required maxlength="2064"></textarea></label>
      <label>改为复核的上下文词（可选，每行一个）<textarea v-model="rule.contextText" rows="2" maxlength="2064" placeholder="例如：举报、防范，各占一行。阻断规则命中这些上下文时转人工复核，不直接放行。"></textarea></label>
     </section>
     <button type="button" class="quiet" :disabled="rows.length>=512" @click="rows.push({id:'',action:'review',mode:'phrase',match:'any',termsText:'',contextText:''})">添加规则</button>
     <label>本次修改原因<textarea v-model="reason" rows="2" required maxlength="500" placeholder="说明为什么调整，便于以后追溯。"></textarea></label>
    </fieldset>
    <div class="policy-actions"><button :disabled="busy||loading">{{busy?'处理中…':attempt?'重试本次发布':'确认并发布新版本'}}</button><button type="button" class="quiet" :disabled="busy||loading" @click="load(true)">重新读取当前版本</button></div>
   </form>
   <section class="work-section"><h3>发布前试一下</h3><p class="muted">仅测试编辑中的规则，不发布、不保存测试正文。请使用脱敏文字。</p><form class="editor" @submit.prevent="test"><label>测试文字<textarea v-model="sample" rows="3" required maxlength="20000" :disabled="busy"></textarea></label><button class="quiet" :disabled="busy||!!attempt||!sample.trim()">测试草稿规则</button></form><p v-if="preview" role="status">结果：<strong>{{{allow:'允许进入正常流程',review:'转人工复核',block:'阻止发布'}[preview.action]||preview.action}}</strong>；命中 {{preview.rule_ids.join('、')||'无'}}。这不是发布结果。</p></section>
   <section class="work-section"><h3>历史版本</h3><p class="muted">历史只读。恢复历史内容必须起草并发布一个新版本，不删除修改记录。</p><p v-if="!history.length">尚无数据库管理历史。</p><ol class="policy-history"><li v-for="item in history" :key="item.revision"><div><strong>{{item.version}}</strong><p>{{item.reason}}</p><small>{{item.actor_name}} · {{new Date(item.created_at).toLocaleString('zh-CN')}}</small></div><button class="quiet" type="button" :disabled="busy||!!attempt" @click="viewHistory(item.revision)">查看版本</button></li></ol><button v-if="next" type="button" class="quiet" @click="loadHistory(true)">读取更早版本</button></section>
   <section v-if="picked" class="work-section"><h3>查看 {{picked.policy.version}}</h3><p>{{picked.reason}} · {{picked.policy.rules.length}} 条规则</p><details><summary>查看规则内容</summary><pre>{{JSON.stringify(picked.policy,null,2)}}</pre></details><button class="quiet" type="button" :disabled="busy||!!attempt" @click="draftHistory">用此版本起草（不发布）</button></section>
  </template>
  <button v-else-if="canManage" class="quiet" :disabled="loading" @click="load(false)">重新读取</button>
 </section>
</template>

<style scoped>
.policy-source{padding:18px 0;border-block:1px solid var(--line);overflow-wrap:anywhere}.policy-fields{display:grid;grid-template-columns:1fr 1fr;gap:20px}.policy-rule{border-top:1px solid var(--line);padding:24px 0;margin-top:15px}.policy-rule-head,.policy-actions{display:flex;align-items:center;justify-content:space-between;gap:15px;flex-wrap:wrap}.policy-rule h3{margin:0}.policy-history{list-style:none;padding:0}.policy-history li{display:flex;align-items:flex-start;justify-content:space-between;gap:20px;border-top:1px solid var(--line);padding:20px 0}.policy-history p{margin:5px 0}.policy-history small{color:var(--muted)}fieldset{border:0;padding:0;margin:0;min-width:0}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:14px}label{display:block;margin-block:15px}@media(max-width:680px){.policy-fields{grid-template-columns:1fr;gap:0}.policy-history li{display:block}.policy-history button{margin-top:12px}}
</style>
