<script setup lang="ts">
import {ref,computed,watch} from "vue"
import {request,send,isDemo,messageOf} from "@/api"
const props=defineProps<{personal?:boolean;records?:string;routeGoal?:string;busy:boolean; saved:boolean; text:string}>()
const emit=defineEmits<{records:[value:string];review:[value:string];insert:[value:string]}>()
const modes=[
["人生实验室","设计一次低成本可逆实验，列出假设、成本上限、期限、可观测指标、通过和停止阈值。把收集证据和复盘分别排成任务。"],
["实验复盘","对照原阈值和实测结果，区分证据与猜测，判断继续、调整或停止；证据不足时不要下结论。更新下一轮任务。"],
["人生模拟器","根据已给资源和限制模拟不同路径，注明假设、不可逆选择与风险，不编造成功率。"],
["未来的我","用五年后的我作假想回信，从遗憾和收获倒推本周能做的事。"],
["个人智囊团","分别模拟支持者、质疑者和执行者，指出分歧及能验证分歧的行动。"],
["机会雷达","仅根据提供的材料筛选匹配机会，列出依据、缺口和核实步骤，不虚构招聘或市场信息。"],
["经验求助","拟一份匿名社区求助帖，写明已尝试的方法、具体困难和验收标准，列出核验经验的追问。不要代发。"],
["数字分身","根据我提供的偏好起草个人决策规则，标出待确认项与必须由我决定的事项，不代替我操作。"]
]
const mode=ref(0), goal=ref(""), result=ref("")
type Trial={report?:{id:string;version:number;dirty?:boolean};goal:string;metric:string;target:number;lower:boolean;due:string;logs:{at:string;value:number;note:string}[]}
const key="shilie.lab.v1"
const trials=ref<Trial[]>([])
const metric=ref(""), target=ref(""), lower=ref(false), due=ref(""), observed=ref(""), error=ref("")
let snapshot:string|null=null
function load(){
 try{
  snapshot=props.personal?props.records??"[]":localStorage.getItem(key)
  const rows=JSON.parse(snapshot??"[]")
  if(!Array.isArray(rows)||rows.some(t=>typeof t?.goal!=="string"||typeof t.metric!=="string"||!Number.isFinite(t.target)||!Array.isArray(t.logs)||t.logs.some((l:Trial["logs"][number])=>!Number.isFinite(l?.value)))) throw Error()
  trials.value=rows
 }catch{error.value="无法读取本机记录，已停止写入。"}
}
load()
watch(()=>props.records,()=>{if(props.personal&&props.records!==snapshot){selected.value=undefined;load()}})
function commit(rows:Trial[]){
 if(error.value)return
 try{
  if(!props.personal&&localStorage.getItem(key)!==snapshot){error.value="记录已在其他页面更改，请刷新后再试。";return}
  const next=JSON.stringify(rows)
  if(props.personal)emit("records",next)
  else localStorage.setItem(key,next)
  snapshot=next
  trials.value=rows
  return true
 }catch{error.value="保存失败，请检查浏览器存储空间。"}
}
function numeric(v:string){return !!v.trim()&&Number.isFinite(Number(v))}
const uploading=ref(false), notice=ref("")
function trend(t:Trial){
 const vs=t.logs.slice(-12).map(l=>l.value)
 const lo=Math.min(t.target,...vs),hi=Math.max(t.target,...vs)
 const y=(v:number)=>hi===lo?40:72-64*((v-lo)/(hi-lo))
 return {line:y(t.target),points:vs.map((v,i)=>[8+i*284/Math.max(1,vs.length-1),y(v)].join(",")).join(" ")}
}
const marker="\n\n实验簿同步数据 v1\n"
type CloudRow={id:string;version:number;data:{source?:string;content?:string}}
function decode(row:CloudRow):Trial|undefined{
 const content=row.data.content
 if(row.data.source!=="AI 共创"||typeof content!=="string"||!content.includes(marker))return
 try{
  const item=JSON.parse(content.slice(content.lastIndexOf(marker)+marker.length))
  const {goal,metric,target,lower,due,logs}=item
  if(typeof goal!=="string"||typeof metric!=="string"||!Number.isFinite(target)||typeof lower!=="boolean"||typeof due!=="string"||!Array.isArray(logs)||logs.some(l=>!l||typeof l.at!=="string"||typeof l.note!=="string"||!Number.isFinite(l.value)))return
  return {goal,metric,target,lower,due,logs,report:{id:row.id,version:row.version}}
 }catch{return}
}
async function pull(){
 if(uploading.value||error.value||isDemo)return
 uploading.value=true
 try{
  const rows=await request<CloudRow[]>("knowledge")
  const next=[...trials.value]
  let count=0,conflicts=0
  for(const row of rows){
   const item=decode(row)
   if(!item)continue
   const index=next.findIndex(t=>t.report?.id===row.id)
   const old=next[index]?.report
   if(old&&old.version>=row.version)continue
   if(old?.dirty){conflicts++;continue}
   if(index<0)next.push(item)
   else next[index]=item
   count++
  }
  if(!count||commit(next))notice.value="已载入 "+count+" 项。"+(conflicts?"另有 "+conflicts+" 项冲突。可先另存为新报告，再拉取原版。":"")
 }catch(e){notice.value=messageOf(e)}
 finally{uploading.value=false}
}
async function archive(t:Trial,copy=false){
 if(uploading.value||error.value||isDemo)return
 const old=copy?undefined:t.report
 if(old&&!/^[a-f0-9-]{32,36}$/i.test(old.id)){notice.value="报告编号异常";return}
 if(!window.confirm("将目标、标准和全部观察写入个人知识库，可被搜索。删除本机实验不会删除报告。"))return
 uploading.value=true
 try{
  const content=[t.goal,standard(t),...t.logs.map(l=>[l.at,l.value,(t.lower?l.value<=t.target:l.value>=t.target)?"达标":"未达标",l.note].join(" · "))].join("\n")
  const encoded=content+marker+JSON.stringify({...t,report:undefined})
  if(encoded.length>100000){notice.value="报告超过知识库长度上限，未上传。";return}
  const data={title:"实验报告 · "+t.goal.slice(0,120),content:encoded,tags:["人生实验室"],source:"AI 共创"}
  const row=await send<{id:string;version:number}>(old?"knowledge/"+old.id:"knowledge",{data,version:old?.version},old?"PUT":"POST")
  const report={id:row.id,version:row.version}
  notice.value=commit(trials.value.map(x=>x===t?{...x,report}:x))?"已保存至个人知识库 · 第 "+row.version+" 版":"服务器已保存，本机关联失败，请先检查知识库。"
 }catch(e){notice.value=messageOf(e)+"。请先核对知识库，避免重复提交。"}
 finally{uploading.value=false}
}
function create(){
 if(!goal.value.trim()||!metric.value.trim()||!numeric(target.value)||!due.value)return
 if(commit([{goal:goal.value.trim(),metric:metric.value.trim(),target:Number(target.value),lower:lower.value,due:due.value,logs:[]},...trials.value])){
  metric.value=target.value=due.value=""
 }
}
function record(t:Trial){
 if(!numeric(observed.value))return
 const entry={at:new Date().toLocaleString(),value:Number(observed.value),note:note.value.trim()}
 if(commit(trials.value.map(x=>x===t?{...x,report:x.report?{...x.report,dirty:true}:undefined,logs:[...x.logs,entry]}:x))){
  observed.value=note.value=""
 }
}
function standard(t:Trial){return t.metric+(t.lower?" ≤ ":" ≥ ")+t.target+"，截止 "+t.due}
function review(t:Trial){
 mode.value=1
 goal.value=t.goal
 result.value=[standard(t),...t.logs.slice(-3).map(l=>l.at+"："+l.value+" "+l.note)].join("\n")
}
function remove(t:Trial){
 if(window.confirm("删除这项实验及全部观察记录？"))commit(trials.value.filter(x=>x!==t))
}
const note=ref("")
const selected=ref<Trial>()
const prompt=computed(()=>[props.text.trim(),modes[mode.value][1],"目标与限制："+goal.value.trim(),mode.value<2&&result.value.trim()?"原标准与实际观察："+result.value.trim():""].filter(Boolean).join("\n"))
const box=ref<HTMLDetailsElement>()
function insert(){
 emit("insert",prompt.value)
 if(box.value) box.value.open=false
 goal.value=result.value=""
}
function fromStudio(text:string){
 mode.value=0
 goal.value=[goal.value,text].filter(Boolean).join("\n")
 if(box.value){box.value.open=true;box.value.scrollIntoView()}
}
defineExpose({fromStudio})
</script>
<template>
<details ref="box" class="lab" :open="personal">
<summary>探索与实验 · {{modes[mode][0]}}</summary>
<p>共创引导，仅使用你提供的信息。填写后可编辑，再由你发送。</p>
<label>选择方式<select v-model="mode"><option v-for="(m,i) in (personal?modes.slice(0,2):modes)" :key="m[0]" :value="i">{{m[0]}}</option></select></label>
<button v-if="routeGoal && mode===0" type="button" @click="goal=[goal,routeGoal].filter(Boolean).join('\n')">带入当前目标</button>
<label>目标与限制<textarea v-model="goal" placeholder="想验证什么？能投入多少时间和预算？"/></label>
<label v-if="mode<2">原标准与实测结果<textarea v-model="result" placeholder="复盘时填写原阈值、观察周期和实际数据"/></label>
<fieldset v-if="mode<2" :disabled="uploading">
<p role="status">{{notice}}</p>
<p v-if="personal">实验及观察保存在你的成员档案，不使用浏览器本机记录。</p>
<p v-else>本机记录不会自动上传。保存报告后，在另一设备点击下方按钮读取。共用浏览器可见本机记录。</p>
<button v-if="!isDemo&&!personal" type="button" @click="pull">从知识库同步实验</button>
<p role="alert" v-if="error">{{error}}</p>
<div v-if="mode===0" class="criteria">
<label>指标及单位<input v-model="metric" placeholder="如：付费意向人数"/></label>
<label>通过条件<select v-model="lower"><option :value="false">至少 ≥</option><option :value="true">至多 ≤</option></select></label>
<label>目标值<input v-model="target" inputmode="decimal"/></label>
<label>截止日期<input type="date" v-model="due"/></label>
<button type="button" :disabled="!!error||!goal.trim()||!metric.trim()||!numeric(target)||!due" @click="create">{{personal?"保存到个人实验簿":"保存为本机实验"}}</button>
</div>
<article v-for="(t,index) in trials" :key="index">
<strong>{{t.goal}}</strong> · {{standard(t)}} · 已记录 {{t.logs.length}} 次
<figure v-if="t.logs.length>1">
<svg viewBox="0 0 300 80" role="img" aria-label="实测趋势">
<path :d="'M0 '+trend(t).line+' h300'" stroke="#ab6439" stroke-dasharray="5 4"/>
<polyline :points="trend(t).points" stroke="#306a5d" stroke-width="2" fill="none"/>
</svg><figcaption>最近 {{Math.min(12,t.logs.length)}} 次观察 · 虚线为目标</figcaption></figure>
<button v-if="!isDemo&&!personal" type="button" @click="archive(t)">{{t.report?"更新知识库报告":"保存到个人知识库"}}</button>
<template v-if="t.report?.dirty">有未上传观察 <button v-if="!isDemo&&!personal" type="button" @click="archive(t,true)">另存为新报告</button></template>
<details v-if="t.logs.length"><summary>查看历次结果</summary>
<p v-for="(l,n) in t.logs" :key="n">{{l.at}} · {{l.value}} · {{(t.lower?l.value<=t.target:l.value>=t.target)?"达标":"未达标"}} {{l.note}}</p></details>
<button type="button" @click="selected=t;observed=note=''">记录观察</button>
<button type="button" :disabled="!t.logs.length" @click="review(t)">用最近三次复盘</button>
<button type="button" @click="remove(t)">删除</button>
<div v-if="selected===t"><label>实测值<input inputmode="decimal" v-model="observed"/></label>
<label>观察说明<input v-model="note"/></label>
<button type="button" :disabled="!!error||!numeric(observed)" @click="record(t)">保存观察</button></div>
</article>
</fieldset>
<button v-if="mode===1&&!isDemo" type="button" :disabled="!goal.trim()||!result.trim()||prompt.length>800" @click="emit('review',prompt)">带入工作室分析</button>
<button type="button" :disabled="busy||saved||!goal.trim()||(mode===1&&!result.trim())||prompt.length>800" @click="insert">追加到输入框</button> {{prompt.length}} / 800
<span v-if="saved">当前规划已保存，请重新开始。</span>
</details>
</template>
<style scoped>
.lab{padding:14px 20px;background:var(--co-sage-soft);border-radius:14px;font-size:16px}
summary{cursor:pointer;font-weight:600}
label{display:block;margin:12px 0}
fieldset{min-width:0;border:0;padding:0}figure{max-width:480px;margin:12px 0}svg{width:100%}
article{border-top:1px solid #cbbdb4;padding:16px 0;overflow-wrap:anywhere}
.criteria{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,160px),1fr));gap:12px;align-items:center}
article button{margin:6px}
input,textarea,select{box-sizing:border-box;display:block;width:100%;padding:10px;border-radius:9px;font:inherit}
button{padding:10px 18px;background:#8a482b;color:white;border-radius:10px}
button:disabled{opacity:.5}
</style>
