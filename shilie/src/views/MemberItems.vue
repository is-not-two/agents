<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,watch} from "vue"
import {onBeforeRouteLeave,onBeforeRouteUpdate} from "vue-router"
type Kind="note"|"flow"|"task"
type Item={kind:Kind;id:string;title:string;revision:number;content:string;source_id:string|null;steps:string[];results:string[];state:string}
const props=defineProps<{member:string;kind:Kind}>()
const emit=defineEmits<{expired:[]}>()
const rows=ref<Item[]>([]),message=ref(""),busy=ref(false),search=ref("")
const editor=ref(false),current=ref<Item>(),title=ref(""),body=ref(""),source=ref(""),steps=ref([""])
const names={note:"知识库",flow:"工作流",task:"后台任务"}
const labels:Record<string,string>={queued:"等待执行",running:"正在执行",done:"已完成",failed:"执行失败",cancelled:"已取消"}
const notes=computed(()=>rows.value.filter(x=>x.kind==="note"))
const list=computed(()=>rows.value.filter(x=>x.kind===props.kind&&(x.title+" "+x.content+" "+x.steps.join(" ")).toLowerCase().includes(search.value.trim().toLowerCase())))
const active=(x:Item)=>["queued","running"].includes(x.state)
const linked=(x:Item)=>notes.value.find(n=>n.id===x.source_id)
let seq=0
async function api(payload?:object){
 const response=await fetch("/api/community/items",{method:payload?"POST":"GET",headers:{"Content-Type":"application/json","X-Community-Member":props.member},body:payload?JSON.stringify(payload):undefined,cache:"no-store"})
 const result=await response.json()
 if(response.status===401||result?.code==="identity_changed"){emit("expired");throw Error("身份已变化")}
 if(!response.ok)throw Error(({404:"记录或引用的笔记已不存在，请刷新。",409:"内容已变化，请刷新并核对最新版本。",422:"请核对字段，或等待正在运行的任务完成。每类最多 100 条。",429:"本日剩余额度不足。"} as Record<number,string>)[response.status]||"操作未完成，请刷新重试")
 return result
}
async function refresh(){
 const n=++seq
 try{const data=await api();if(n===seq)rows.value=data}
 catch(e){message.value=(e as Error).message}
}
async function submit(payload:object){
 if(busy.value)return
 busy.value=true;message.value=""
 try{
  const result=await api(payload)
  editor.value=false
  message.value=result.state==="queued"?"已加入队列，前往后台任务查看进度。":"操作成功"
  await refresh()
 }catch(e){message.value=(e as Error).message}
 finally{busy.value=false}
}
function edit(x?:Item){
 current.value=x;title.value=x?.title||"";body.value=x?.content||""
 steps.value=x?.steps.length?[...x.steps]:[""];source.value=x?.source_id||""
 editor.value=true
}
function save(){
 void submit({operation:"save",kind:props.kind,title:title.value,id:current.value?.id,revision:current.value?.revision,
 ...(props.kind==="note"?{content:body.value}:{source_id:source.value,steps:steps.value})})
}
function act(x:Item,operation:string){
 const note=linked(x)
 const prompt=operation==="run"?"将《"+note?.title+"》当前正文和步骤发送给模型，预扣 "+x.steps.length+" 次额度。任务保存正文快照，删除笔记不会删除快照。继续？":
 operation==="cancel"?"取消后不再接收后续输出，已发出的请求无法撤销。":"删除这条记录？关联流程可能需要重新选择笔记。"
 if(confirm(prompt))void submit({operation,id:x.id,revision:x.revision,note_revision:note?.revision})
}
function leave(){return !busy.value&&(!editor.value||confirm("放弃尚未保存的编辑？"))}
onBeforeRouteLeave(leave)
onBeforeRouteUpdate(leave)
watch(()=>props.kind,()=>{editor.value=false;search.value="";message.value="";void refresh()})
let timer:number
onMounted(()=>{void refresh();timer=window.setInterval(()=>{if(!document.hidden&&!busy.value&&rows.value.some(active))void refresh()},3500)})
onUnmounted(()=>{clearInterval(timer);seq++})
</script>
<template>
<section class="resources">
<header><h1>我的{{names[kind]}}</h1><button @click="refresh">刷新</button>
<button v-if="kind!=='task'&&!editor" class="primary" @click="edit()">新建{{kind==="note"?"笔记":"工作流"}}</button></header>
<p role="status">{{message}}</p>
<form v-if="editor" @submit.prevent="save">
<label>标题<input v-model="title" required maxlength="120"></label>
<label v-if="kind==='note'">正文<textarea v-model="body" required maxlength="7500" rows="8"/></label>
<template v-else>
<label>知识来源<select v-model="source" required><option disabled value="">选择我的笔记</option><option v-for="n in notes" :key="n.id" :value="n.id">{{n.title}} · v{{n.revision}}</option></select></label>
<p v-if="!notes.length">请先在知识库保存一份真实材料。</p>
<p>每一步都会读取原文和上一步输出。只做文本分析，不会调用站主工具。</p>
<div v-for="(_,i) in steps" :key="i"><label>第 {{i+1}} 步<textarea v-model="steps[i]" required maxlength="800"/></label>
<button type="button" v-if="i" @click="steps.splice(i-1,0,...steps.splice(i,1))">上移</button>
<button type="button" v-if="steps.length>1" @click="steps.splice(i,1)">移除</button></div>
<button type="button" v-if="steps.length<5" @click="steps.push('')">＋ 添加步骤</button>
</template>
<button class="primary" :disabled="busy">保存</button><button type="button" :disabled="busy" @click="editor=false">放弃编辑</button>
</form>
<template v-else>
<input v-model="search" aria-label="搜索" placeholder="搜索我的标题、正文或步骤">
<p v-if="!list.length">暂无匹配记录。{{kind==="task"?"从工作流提交任务，离开页面后仍会继续。":""}}</p>
<article v-for="x in list" :key="x.id">
<h2>{{x.title}}</h2>
<p v-if="kind==='note'">{{x.content}}</p>
<p v-if="kind==='flow'">来源：{{linked(x)?.title||"请重新选择笔记"}}</p>
<strong v-if="kind==='task'">{{labels[x.state]}} · {{x.results.length}} / {{x.steps.length}}</strong>
<ol><li v-for="(step,i) in x.steps" :key="i">{{step}}<p v-if="x.results[i]">{{x.results[i]}}</p></li></ol>
<button v-if="kind==='flow'" :disabled="!linked(x)||busy" class="primary" @click="act(x,'run')">确认运行</button>
<button v-if="kind!=='task'" @click="edit(x)">编辑</button>
<button v-if="active(x)" :disabled="busy" @click="act(x,'cancel')">取消任务</button>
<button v-else :disabled="busy" @click="act(x,'delete')">删除</button>
</article></template>
</section>
</template>
<style scoped>
.resources{background:#fffaf7f7;border-radius:16px;padding:clamp(16px,4vw,36px);line-height:1.7;font-size:17px;overflow-wrap:anywhere}
header{display:flex;align-items:center;flex-wrap:wrap;gap:12px}h1{margin-right:auto;font-size:28px}h2{font-size:21px}
article,form{margin-top:20px;padding-block:16px;border-top:1px solid #dfcfcc}
article p{white-space:pre-wrap}input,textarea,select{display:block;width:100%;box-sizing:border-box;padding:12px;margin:8px 0 16px;border:1px solid #dccbc3;border-radius:10px;background:white;color:#392d30;font:inherit}
button{padding:10px 16px;margin:4px;border-radius:10px;background:#f5e5de;color:#603629}.primary{background:#953f20;color:white}button:disabled{opacity:.55}
</style>