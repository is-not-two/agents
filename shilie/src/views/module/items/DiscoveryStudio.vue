<script setup lang="ts">
import {ref,computed,onUnmounted,watch} from "vue"
import {request as ownerRead,send as ownerWrite,messageOf} from "@/api"
import {onMounted} from "vue"
import {useRouter,useRoute,onBeforeRouteLeave,onBeforeRouteUpdate} from "vue-router"
import ExploreLab from "./ExploreLab.vue"
import {tools,slugs} from "@/explore"
const props=defineProps<{member?:string}>()
const emit=defineEmits<{experiment:[value:string];expired:[]}>()
const router=useRouter(),route=useRoute()
const revision=ref(0),used=ref(0),limit=ref(0),saving=ref(false)
type Space={body:Partial<Data>;revision:number;used:number;limit:number}
async function scoped<T>(path:string,method="GET",data?:unknown):Promise<T>{
 const res=await fetch("/api/community/"+path,{method,cache:"no-store",headers:{"X-Community-Member":props.member!,"Content-Type":"application/json"},body:data===undefined?undefined:JSON.stringify(data)})
 const payload=await res.json().catch(()=>null)
 if(res.status===401||payload?.code==="identity_changed"||payload?.detail?.code==="identity_changed")emit("expired")
 if(!res.ok)throw Error(payload?.code==="identity_changed"?"当前身份已变更":res.status===409?"其他窗口已修改，请先导出当前内容再重新载入":typeof payload?.detail==="string"?payload.detail:"请求失败，请重试")
 return payload
}
async function request<T>(path:string){
 if(!props.member)return ownerRead<T>(path)
 if(path==="cocreate/studio/models")return scoped<T>("explore/models")
 if(path==="cocreate/opportunities")return scoped<T>("explore/opportunities")
 if(["community/topics","community/help-requests"].includes(path))return scoped<T>(path.slice(10))
 throw Error("成员空间不读取站主资料")
}
async function send<T>(path:string,data:unknown,method="POST"){
 if(!props.member)return ownerWrite<T>(path,data,method)
 if(!["cocreate/studio","cocreate/turn"].includes(path))throw Error("成员空间不调用站主工具")
 try{return await scoped<T>("explore/"+path.split("/")[1],method,data)}
 finally{const a=await scoped<Space>("explore").catch(()=>null);if(a)used.value=a.used}
}
type Branch={name:string;risk:string;timeline:string;tasks:{title:string}[]}
type Turn={correction?:string;kind:string;who:string;question:string;answer:string;branches?:Branch[];at:string}
type Data={records?:string;checkpoint?:{q:string;models:Record<string,string>;parts:string[]};helpKeywords?:string;lab?:string;turns:Turn[];preferences:string;keywords:string;tracked:string[];watchJobs?:boolean;rules?:string[]}
type Row={id:string;version:number;data:{source:string;content:string;title:string}}
const tabs=["人生模拟器","未来的我","个人智囊团","机会雷达","实验复盘","经验互助","数字分身"]
const mode=ref(0),identity=ref("五年后的我"),status=ref(""),busy=ref(false)
// 仅保存在当前组件内，切换功能不丢失或串用未提交的问题。
const drafts=ref<Record<string,string>>({})
const input=computed({
 get:()=>drafts.value[mode.value===1?"future:"+identity.value:mode.value] ?? "",
 set:(value:string)=>{drafts.value[mode.value===1?"future:"+identity.value:mode.value]=value}
})
const state=ref<Data>({turns:[],preferences:"",keywords:"",tracked:[]})
const source="时列·探索档案/v1"
const doc=ref<Row>(),loaded=ref(false),dirty=ref(false)
const history=computed(()=>state.value.turns.filter(t=>t.kind===tabs[mode.value]&&(mode.value!==1||t.who===identity.value)))
const latest=computed(()=>history.value[history.value.length-1])
const profiles=computed(()=>[...new Set(state.value.turns.filter(t=>t.kind===tabs[1]).map(t=>t.who))])
watch(state,()=>dirty.value=true,{deep:true,flush:"sync"})
async function job(fn:()=>Promise<void>){
 if(busy.value)return
 busy.value=true;status.value=""
 try{await fn()}catch(e){status.value=messageOf(e)}
 finally{busy.value=false}
}
async function load(){
 if(dirty.value&&!confirm("重新载入会放弃未保存的修改，继续吗？"))return
 if(props.member){
  const a=await scoped<Space>("explore")
  revision.value=a.revision;used.value=a.used;limit.value=a.limit
  state.value={turns:[],preferences:"",keywords:"",tracked:[],...a.body}
  const resume=state.value.checkpoint
  if(resume){
   chosenModels.value={...resume.models};drafts.value[2]=resume.q;state.value.checkpoint=resume
   pendingCouncil.value=[...resume.parts]
   models.value=[...new Set([...models.value,...Object.values(resume.models).filter(Boolean)])]
  }else pendingCouncil.value=[]
  dirty.value=false;loaded.value=true;status.value=resume?"已恢复智囊团进度":"个人档案已载入"
  return
 }
 const rows=await request<Row[]>("knowledge")
 const row=rows.find(x=>x.data.source===source)
 if(row){
  const parsed=JSON.parse(row.data.content)
  if(!Array.isArray(parsed.turns)||!Array.isArray(parsed.tracked)||typeof parsed.preferences!=="string"||typeof parsed.keywords!=="string")throw Error("档案格式错误")
  state.value=parsed
 }else state.value={turns:[],preferences:"",keywords:"",tracked:[]}
 doc.value=row;loaded.value=true;dirty.value=false
 status.value=row?"已恢复档案":"未找到已有档案"
}
async function save(){
 if(props.member){
  if(saving.value)return
  saving.value=true
  const text=JSON.stringify(state.value)
  try{
   const a=await scoped<Space>("explore","PUT",{revision:revision.value,body:JSON.parse(text)})
   revision.value=a.revision;dirty.value=text!==JSON.stringify(state.value)
   status.value="档案已保存 · 版本 "+a.revision
   if(dirty.value)schedule()
  }finally{saving.value=false}
  return
 }
 const old=doc.value
 const data={title:"探索档案 · 身份、决策和偏好",source,tags:["探索档案"],content:JSON.stringify(state.value)}
 if(data.content.length>100000)throw Error("档案超过知识库上限，请先导出或精简历史")
 doc.value=await send<Row>(old?"knowledge/"+old.id:"knowledge",{data,version:old?.version},old?"PUT":"POST")
 dirty.value=false;status.value="已保存 · 版本 "+doc.value.version
}
const advisers=[["builder","执行顾问"],["critic","风险顾问"],["judge","主持人"]]
const models=ref<string[]>([]),defaults=ref(""),chosenModels=ref<Record<string,string>>({builder:"",critic:"",judge:""})
async function refreshModels(){
 const res=await request<{models:string[];default:string}>("cocreate/studio/models")
 models.value=res.models
 defaults.value=res.default
 for(const id of Object.keys(chosenModels.value))if(!res.models.includes(chosenModels.value[id]))chosenModels.value[id]=""
 status.value="网关列出 "+res.models.length+" 个模型。可用性以实际调用为准。"
}
const suggestion=ref("")
const feedback=computed(()=>state.value.turns.filter(t=>t.kind===tabs[6]&&t.correction?.trim()).slice(-12))
watch(feedback,()=>suggestion.value="")
async function learn(){
 if(feedback.value.length<2)return
 const evidence=feedback.value.map(t=>t.correction?.trim().slice(0,400)).join("\n")
 const r=await send<{answer:string}>("cocreate/studio",{role:"learn",goal:"找出这些纠正中的共同偏好",evidence})
 if(r.answer.includes("证据不足")){status.value="证据不足，请补充一致的具体纠正";return}
 suggestion.value=r.answer.slice(0,200)
}
function accept(){
 const rule=suggestion.value.trim()
 if(!rule)return
 const rules=state.value.rules??=[]
 if(rules.length>=20){status.value="请先删除不再需要的偏好";return}
 if(!rules.includes(rule))rules.push(rule)
 suggestion.value=""
 status.value="已确认，下次模拟会使用；请保存档案以便跨设备恢复"
}
// 未完成的分析只留在当前页面；问题或模型变化即作废。
const pendingCouncil=ref<string[]>([])
watch([()=>drafts.value[2],chosenModels],()=>{
 pendingCouncil.value=[]
 const point=state.value.checkpoint
 if(point&&(point.q!==drafts.value[2]||JSON.stringify(Object.entries(point.models).sort())!==JSON.stringify(Object.entries(chosenModels.value).sort())))delete state.value.checkpoint
},{deep:true,flush:"sync"})
async function run(){
 const q=input.value.trim(),i=mode.value
 if(!q)return
 if(props.member&&i===2&&limit.value-used.value<5-pendingCouncil.value.length)throw Error("今日剩余次数不足以完成本轮，请明天继续。")
 const who=identity.value.trim()
 const call=async(role:string,evidence="")=>{
  const guidance:Record<string,string>={
   mirror:"已确认限制中的禁止、仅允许、须另行授权是硬边界，优先于本轮提议及推断偏好。按「明确不做／允许做的下一步／仍待确认」回答。禁止事项不能作为任何后续步骤，不能假设完成其他条件就解除禁令。区分不同操作及其授权范围。输出前逐句检查建议是否与限制矛盾，不得声称已执行。",
   future:"把用户原话与助手建议分开。回忆时仅依据该身份下的用户原话，绝不把建议中的数字当作用户事实。只回答所问，不主动列举未提及的信息；缺少相关记录时说明未知；未来情景仅是假设。",
   builder:"首轮只提独立方案，不得假想反方立场。质询轮引用风险顾问一条真实异议并说明具体修改。建议的样本量和期限不是已发生事实。",
   critic:"首轮独立找风险，不代替另一方发言。质询轮只回应执行顾问的真实方案，提出可验证替代。",
   judge:"用四行简短结论作答：共识、分歧、下一步、停止条件。只给结论和依据，不复述对话。先核对双方真实主张，若方向相同就明确共识，不强造对立。只列有出处的分歧，标明各角色，区分建议与已知事实。决策阈值不得超过样本量。若使用比例，明确分子、分母、统计对象和观察期；分母为零时注明样本不足。禁止拿访问人数换算发起人或已确认协议的转化率，不同口径不得混算。",
  }
  const res=await send<{answer:string;model:string;reported_model?:string}>("cocreate/studio",{role,goal:guidance[role]?guidance[role]+"\n"+(i===2?"只用简洁纯文本，不用表格。建议阈值不是事实；使用比例需写明分子、分母和样本不足时的处理。\n":"")+"用户本轮问题："+q:q,model:chosenModels.value[role]||"",evidence:evidence.slice(-12000)})
  if(i!==2)return res.answer
  const reported=res.reported_model||"未提供"
  return "请求模型："+res.model+" · 网关回报："+reported+"\n"+res.answer
 }
 const add=(label:string,answer:string,branches?:Branch[])=>state.value.turns.push({kind:tabs[i],who:label,question:q,answer,branches,at:new Date().toLocaleString()})
 if(i===0){
  const prior=latest.value
  const content=prior?"基于前次推演重新规划："+history.value[0].question.slice(0,180)+"；上次条件："+prior.question.slice(0,120)+"；上次路线："+prior.branches?.map(b=>b.name).join("、")+"；新条件："+q:q
  if(content.length>800)throw Error("新条件过长，请精简后重试")
  const res=await send<{draft:{routes:Branch[]};reply:string}>("cocreate/turn",{template:"parallel",messages:[{role:"user",content:content.slice(0,800)}],draft:{}})
  if(!res.draft.routes?.length)throw Error("模型未生成有效路线")
  add("推演 "+(history.value.length+1),res.reply,res.draft.routes)
 }else if(i===1){
  if(!who)throw Error("请填写身份")
  const context=history.value.slice(-6).map(t=>JSON.stringify({用户原话:t.question,助手建议:t.answer.slice(0,900)})).join("\n")
  add(who,await call("future",context+"\n身份："+who))
 }else if(i===2){
  const parts=pendingCouncil.value
  const steps=[
   ()=>call("builder"),()=>call("critic"),
   ()=>call("builder","原意见："+parts[0]+"\n风险顾问意见："+parts[1]),
   ()=>call("critic","原意见："+parts[1]+"\n执行顾问意见："+parts[0]),
   ()=>call("judge",JSON.stringify({执行顾问:parts[0],风险顾问:parts[1],执行顾问回应:parts[2],风险顾问回应:parts[3]})),
  ]
  while(parts.length<steps.length){
   const index=parts.length
   status.value=["执行顾问独立分析","风险顾问独立分析","执行顾问回应","风险顾问回应","主持人汇总"][index]+" · "+(index+1)+"/5"
   try{
    parts.push(await steps[index]())
    if(props.member&&parts.length<5){
     state.value.checkpoint={q,models:{...chosenModels.value},parts:[...parts]}
     await save()
    }
   }
   catch(error){throw Error(messageOf(error)+"。本页已保留 "+parts.length+"/5 步，可重试未完成步骤。")}
  }
  const [a,b,c,d,verdict]=parts
  pendingCouncil.value=[];delete state.value.checkpoint
  add("执行顾问",a);add("风险顾问",b)
  add("执行顾问回应",c);add("风险顾问回应",d);add("主持人",verdict)
 }else if(i===4)add("实验分析",await call("review"))
 else add("分身建议",await call("mirror",JSON.stringify({已确认限制:state.value.preferences,已确认的历史偏好:state.value.rules||[]})))
 status.value="已生成，保存档案后可跨设备恢复"
}
const visible=ref(30),feedNotice=ref("")
const items=ref<{url?:string;updated?:string;id:string;title:string;body:string;score?:number;topic?:boolean}[]>([])
const keyword=computed({get:()=>mode.value===5?state.value.helpKeywords||"":state.value.keywords,set:(x:string)=>{if(mode.value===5)state.value.helpKeywords=x;else state.value.keywords=x}})
const synonyms:Record<string,string[]>={"前端工程师":["frontend","front-end","front end"],"前端":["frontend","front-end","front end"],"后端":["backend","back-end"],"后端工程师":["backend","back-end"],"数据分析":["data analyst","data analytics"]}
const matches=computed(()=>{
 const keys=[...new Set(keyword.value.toLowerCase().split(/[，,、\s]+/).filter(Boolean))]
 return items.value.map(x=>({...x,hits:keys.filter(k=>[k,...(synonyms[k]||[])].some(term=>(x.title+x.body).toLowerCase().includes(term)))})).filter(x=>!keys.length||x.hits.length||state.value.tracked.includes(x.id)).sort((a,b)=>Number(state.value.tracked.includes(b.id))-Number(state.value.tracked.includes(a.id))||b.hits.length-a.hits.length)
})
const analysis=ref<{key:string;answer:string;model:string}|null>(null)
function itemKey(x:typeof items.value[number]){
 return JSON.stringify([mode.value,keyword.value,x.id,x.title,x.body,x.updated])
}
async function analyze(x?:typeof items.value[number]){
 const radar=mode.value===3
 const key=x?itemKey(x):input.value
 const goal=radar
  ?"判断这个岗位是否值得进一步核验。只引用岗位名称、地点或原文里出现的信息，逐项说明与用户兴趣的交集、缺失条件和下一步。兴趣不是资历。没有完整JD时明确说信息不足，不推断薪资、任职要求、录用概率或远程资格。"
  :x?"根据所选社区条目给出一条有原文依据的协作建议，列出要澄清的问题和验收方法。不得编造作者、信誉、报酬或承诺。"
  :"把用户实际困难整理为可发布的求助草稿：标题、已知事实、复现步骤、期望结果、验收标准、待补信息。只用用户原话中的事实，未知写待确认，不含联系方式和凭据，不虚构订单或解决者。不要发布。"
 const evidence=x?JSON.stringify({兴趣:keyword.value.slice(0,500),标题:x.title.slice(0,300),材料:x.body.slice(0,5000)}):input.value.trim()
 analysis.value=null
 const result=await send<{answer:string;model:string}>("cocreate/studio",{role:radar?"review":"builder",goal,evidence})
 analysis.value={key,answer:result.answer,model:result.model}
 if(!x&&!radar)helpDraft.value=analysis.value
 status.value="已分析，未发布、未投递"
}
const helpDraft=ref<{key:string;answer:string;model:string}|null>(null)
watch([mode,input,()=>keyword.value],()=>{analysis.value=mode.value===5&&helpDraft.value?.key===input.value?helpDraft.value:null})
async function scan(){
 if(mode.value===3){
  const leads=props.member?[]:await request<{id:string;data:{company:string;title:string;jd_text?:string}}[]>("jobs/leads")
  const feed=await request<{items:typeof items.value;unavailable:string[]}>("cocreate/opportunities").catch(()=>({items:[],unavailable:["全部外部来源"]}))
  feedNotice.value="Greenhouse · Anthropic / GitLab："+feed.items.length+" 个外部岗位"+(feed.unavailable.length?"。以下来源刷新失败，可能显示旧数据："+feed.unavailable.join("、"):"")
  const internal=leads.map(x=>({id:x.id,title:x.data.company+" · "+x.data.title,body:x.data.jd_text||""}))
  items.value=[...internal,...feed.items]
 }else{
  const [r,tips]=await Promise.all([
   request<{items:{id:string;title:string;summary:string}[]}>("community/help-requests"),
   request<{items:{id:string;title:string;excerpt?:string;score:number}[]}>("community/topics")
  ])
  feedNotice.value="公开求助 "+r.items.length+" 条 · 本页技巧 "+tips.items.length+" 条"
  items.value=r.items.map(x=>({id:x.id,title:x.title,body:x.summary}))
  items.value.push(...tips.items.map(x=>({id:x.id,title:x.title,body:x.excerpt||"",score:x.score,topic:true})))
 }
 status.value="已刷新 "+new Date().toLocaleTimeString()
}
let timer:ReturnType<typeof setInterval>|undefined
function stop(){clearInterval(timer);timer=undefined}
onUnmounted(stop)
watch(mode,()=>{visible.value=30;feedNotice.value="";items.value=[];status.value="";stop()
 if(mode.value===3&&state.value.watchJobs)void job(watchFeed)
})
function watchFeed(){
 stop();timer=setInterval(()=>{if(!document.hidden)void job(scan)},300000)
 return scan()
}
type Flow={id:string;version:number;data:{title:string;kind:string;nodes?:{title?:string;type:string;tool_id?:string}[]}}
const flows=ref<Flow[]>([]),chosen=ref(""),proposal=ref(""),runId=ref("")
const flow=computed(()=>flows.value.find(f=>f.id===chosen.value))
watch([mode,latest],()=>{chosen.value="";proposal.value="";runId.value=""})
async function prepare(){
 const t=latest.value
 if(!t)return
 flows.value=(await request<Flow[]>("workflows")).filter(f=>["graph","answer"].includes(f.data.kind))
 chosen.value=""
 proposal.value=(t.question+"\n"+t.answer).slice(0,2000)
 status.value=flows.value.length?"请选择流程并核对输入。":"没有可选的问答或图工作流。"
}
async function execute(){
 const f=flow.value
 const query=proposal.value.trim()
 if(!f||!query||runId.value)return
 if(!confirm("仅授权运行一次："+f.data.title+" v"+f.version+"。会按流程配置调用模型和工具，待审批动作仍需单独确认。"))return
 runId.value="pending"
 try{
  const r=await send<{id:string;data:{status:string}}>("workflows/"+encodeURIComponent(f.id)+"/run",{version:f.version,input:{query}})
  runId.value=r.id
  status.value="运行状态："+r.data.status+" · "+r.id
 }catch(e){
  status.value=messageOf(e)+"。请先检查运行记录，避免重复执行。"
 }
}
async function plan(){
 const item=latest.value
 if(!item||!confirm("仅授权一次：将当前建议写入人生规划，不执行外部操作。"))return
 await send("cocreate/plans",{draft:{kind:"side",title:item.question.slice(0,60),description:item.answer.slice(0,1500),tasks:[{title:item.answer.slice(0,80),priority:"p2",due_date:""}]}})
 status.value="已写入人生规划"
}
async function review(text:string){
 if(!loaded.value)await load()
 mode.value=4
 await Promise.resolve()
 input.value=text.slice(0,800)
 document.querySelector(".studio")?.scrollIntoView()
}
let pending:number
function schedule(){
 clearTimeout(pending)
 if(props.member&&loaded.value&&dirty.value)pending=window.setTimeout(()=>{if(!dirty.value)return;if(busy.value||saving.value){schedule();return}void save().catch(e=>status.value=messageOf(e))},900)
}
watch(state,schedule,{deep:true})
function guard(e:BeforeUnloadEvent){if(dirty.value||busy.value){e.preventDefault();e.returnValue=""}}
onBeforeRouteLeave(()=>!(dirty.value||busy.value)||confirm("离开会中止当前操作或丢失未保存的修改，继续？"))
onBeforeRouteUpdate(()=>!props.member||!busy.value)
watch(()=>route.params.tool,t=>{if(props.member)mode.value=Math.max(0,slugs.indexOf(String(t)))},{immediate:true})
function selectTab(i:number){
 if(props.member)void router.push("/explore/"+slugs[i])
 else mode.value=i
}
function transfer(i:number,text:string){
 if(drafts.value[i]&&!confirm("覆盖此页未提交的问题？"))return
 drafts.value[i]=text.slice(0,800);selectTab(i)
 document.querySelector(".studio")?.scrollIntoView()
}
let bridge:BroadcastChannel|undefined
function handoff(){
 if(!props.member||!analysis.value||analysis.value.key!==input.value)return
 if(!confirm("将下方 AI 草稿送到本账号的求助编辑页？请核对隐私信息，内容不会自动发布。"))return
 const nonce=crypto.randomUUID()
 const channel=new BroadcastChannel("help-"+nonce)
 bridge?.close();bridge=channel
 const title=input.value.trim().slice(0,120),summary=analysis.value.answer
 channel.onmessage=event=>{
  if(event.data!==props.member)return
  channel.postMessage({title,summary,member:props.member})
  channel.close();status.value="已送至编辑页，请检查后手动保存"
 }
 setTimeout(()=>channel.close(),30000)
 window.open("/static/vue/community.html#/help-requests/new?from="+nonce,"_blank","noopener")
 status.value="等待编辑页接收 · 若页面未打开，请允许本站弹窗后重试"
}
onUnmounted(()=>bridge?.close())
function download(){
 const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([JSON.stringify(state.value,null,2)],{type:"application/json"}))
 a.download="个人探索档案.json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
async function erase(){
 if(!confirm("永久清空本账号的探索档案？不影响社区帖子和每日用量。"))return
 state.value={turns:[],preferences:"",keywords:"",tracked:[]}
 drafts.value={};analysis.value=null;helpDraft.value=null;bridge?.close();items.value=[];stop();await save()
}
onMounted(()=>{window.addEventListener("beforeunload",guard);if(props.member)void job(load)})
onUnmounted(()=>{clearTimeout(pending);window.removeEventListener("beforeunload",guard)})
defineExpose({review:(text:string)=>job(()=>review(text))})
</script>
<template>
<section class="studio">
<header><strong>探索工作室</strong><button :disabled="busy||saving" @click="job(load)">{{loaded?'重新载入':'打开探索档案'}}</button>
<button v-if="loaded" :disabled="busy||!dirty" @click="job(save)">保存档案</button></header>
<p><template v-if="member">个人档案自动保存 · 今日推理 {{used}} / {{limit}} 次（智囊团每轮 5 次）<button :disabled="!loaded" @click="download">导出</button><button :disabled="!loaded||busy||saving" @click="job(erase)">清空档案</button></template><template v-else>档案保存在可搜索的个人知识库。</template>仅点击分析时发送当前问题和相关上下文。{{dirty?'有未保存更改':''}}</p>
<fieldset v-if="loaded" :disabled="busy||saving">
<nav><button v-for="(t,i) in tabs" :key="t" :aria-pressed="mode===i" @click="selectTab(i)">{{tools[i]}}</button></nav>
<ExploreLab v-if="member&&mode===4" personal :records="state.records" :busy="busy" :saved="false" text="" :route-goal="input" @records="state.records=$event" @insert="transfer(4,$event)" @review="transfer(4,$event)"/>
<label v-if="member&&mode===4&&state.lab">实验日志 · 目标、指标、日期与实际结果<textarea v-model="state.lab" maxlength="8000"/></label>
<button v-if="member&&mode===4&&state.lab" @click="transfer(4,state.lab)">选用前 800 字做复盘</button>
<template v-if="mode===3||mode===5">
<template v-if="mode===5">
<label>需要帮助的真实问题<textarea v-model="input" maxlength="800" placeholder="写下遇到的问题和期望结果，请先删除隐私信息"/></label>
<button :disabled="!input.trim()" @click="job(()=>analyze())">AI 整理求助草稿</button> 只发送上面的问题，不自动发布。
<article v-if="analysis?.key===input"><strong>求助草稿 · {{analysis.model}}</strong><p>{{analysis.answer}}</p><button v-if="member" @click="handoff">带入求助编辑页</button></article>
</template>
<label>技能或兴趣，空格分隔<input v-model="keyword"></label>
<label v-if="mode===3"><input type="checkbox" v-model="state.watchJobs">进入雷达时自动扫描公开岗位</label>
<button @click="job(watchFeed)">扫描{{mode===3?'公开岗位':'社区求助'}} · 本页每五分钟刷新</button>
<button @click="stop">停止刷新</button>
<p v-if="mode===5"><a target="_blank" rel="noopener" href="/static/vue/community.html#/help-requests/new">发布求助</a> · <a target="_blank" rel="noopener" href="/static/vue/community.html#/my-participation">协作与交付</a></p>
<p v-if="feedNotice">{{feedNotice}} · 共匹配 {{matches.length}} 项（含跟踪）</p>
<small v-if="matches.length">点击 AI 分析会发送兴趣、所选标题和最多 5000 字材料。请先核对内容。</small>
<article v-for="x in matches.slice(0,visible)" :key="x.id"><a v-if="x.url" :href="x.url" target="_blank" rel="noopener noreferrer">{{x.title}} ↗</a><b v-else>{{x.title}}</b><small v-if="x.url"> {{x.body}} · {{x.updated}}</small> · 匹配 {{x.hits.join("、")||"—"}}
<label><input v-model="state.tracked" type="checkbox" :value="x.id">跟踪</label>
<a v-if="x.topic" target="_blank" rel="noopener" :href="'/static/vue/community.html#/topic/'+encodeURIComponent(x.id)">查看经验 · 内容审核分 {{x.score}} / 100</a>
<a v-else-if="mode===5" target="_blank" rel="noopener" :href="'/static/vue/community.html#/help-requests/'+encodeURIComponent(x.id)">参与</a>
<details><summary>查看内容</summary>{{x.body}}</details>
<button @click="job(()=>analyze(x))">{{mode===3?'AI 分析岗位':'AI 分析协作'}}</button>
<p v-if="analysis && analysis.key===itemKey(x)">{{analysis.model}} · {{analysis.answer}}</p></article>
<button v-if="matches.length>visible" @click="visible+=30">显示更多</button>
</template>
<template v-else>
<div v-if="mode===2">
<button @click="job(refreshModels)">读取当前网关模型</button> 完整一轮需五次请求；{{member?"已提交的问题与阶段结果将自动保存。":""}}交叉质询会共享双方回答。修改问题或模型将清除未完成的进度。
<div class="tree"><label v-for="[id,title] in advisers" :key="id">{{title}}<select v-model="chosenModels[id]"><option value="">默认模型 {{defaults}}</option><option v-for="m in models" :key="m" :value="m">{{m}}</option></select></label></div>
</div>
<label v-if="mode===1">未来身份<input v-model.trim="identity" list="profiles"><datalist id="profiles"><option v-for="n in profiles" :key="n">{{n}}</option></datalist></label>
<section v-if="mode===6">
<p>只从你填写的纠正中学习。点击归纳会发送最近 12 条纠正，不发送原对话。确认后才影响后续建议。</p>
<button :disabled="feedback.length<2" @click="job(learn)">归纳偏好（{{feedback.length}} 条纠正）</button>
<div v-if="suggestion"><label>待确认偏好<input v-model="suggestion" maxlength="200"></label><button @click="accept">确认记住</button><button @click="suggestion=''">忽略</button></div>
<p v-for="(rule,i) in state.rules" :key="i">{{rule}} <button @click="state.rules?.splice(i,1)">忘记</button></p>
</section>
<label v-if="mode===6">已确认的偏好与限制<textarea v-model="state.preferences" maxlength="4000"/></label>
<label>{{mode===0?'目标或变化的条件':mode===4?'实测记录和通过标准':'问题'}}<textarea v-model="input" maxlength="800"/></label>
<button class="primary" :disabled="!input.trim()" @click="job(run)">{{['推演三种路线','继续对话',pendingCouncil.length?'继续智囊团（已完成 '+pendingCouncil.length+'/5）':'开始独立分析与辩论','','分析与调整','','模拟我的选择'][mode]}}</button>
<button v-if="!member&&latest&&(mode===4||mode===6)" @click="job(plan)">授权写入规划</button>
<template v-if="!member&&mode===6&&latest">
<button @click="job(prepare)">选择已有工作流</button>
<div v-if="proposal">
<label>执行流程<select v-model="chosen"><option value="">请选择，不自动执行</option><option v-for="f in flows" :key="f.id" :value="f.id">{{f.data.title}} · v{{f.version}}</option></select></label>
<p v-if="flow">节点清单：{{flow.data.nodes?.map(n=>[n.title||n.type,n.tool_id].filter(Boolean).join(" · ")).join(" / ")||"问答"}}</p>
<label>将发送给工作流的内容<textarea v-model="proposal" maxlength="2000"/></label>
<button :disabled="!flow||!proposal.trim()||!!runId" @click="job(execute)">确认并运行一次</button>
<a href="#/module/runs" target="_blank" rel="noopener">查看运行记录与审批</a>
</div>
</template>
<article v-for="(t,i) in [...history].reverse()" :key="i"><b>{{t.who}} · {{t.at}}</b><p>{{t.question}}</p>{{t.answer}}
<div class="tree" v-if="t.branches"><section v-for="b in t.branches" :key="b.name"><strong>{{b.name}}</strong><p>{{b.timeline}} · {{b.risk}}</p><ol><li v-for="step in b.tasks" :key="step.title">{{step.title}}</li></ol><button @click="member?transfer(4,[b.name,b.timeline,...b.tasks.map(x=>x.title)].join(' · ')):emit('experiment',[b.name,b.timeline,...b.tasks.map(x=>x.title)].join(' · '))">以此路线设计实验</button><button @click="transfer(2,b.name+' · '+b.timeline+' · '+b.risk)">交给智囊团</button></section></div>
<button v-if="mode===2&&t.who==='主持人'" @click="transfer(4,t.answer)">带入实验室</button>
<button v-if="mode===4" @click="member?transfer(4,t.answer):emit('experiment',t.answer)">据此设计下一轮</button>
<label v-if="mode===6">纠正这次建议<input v-model="t.correction" maxlength="400" placeholder="希望下次怎么做？"></label></article>
</template></fieldset><p role="status">{{status}}</p></section>
</template>
<style scoped>
.studio{padding:20px;background:#fffaf6ef;color:#392d30;border-radius:16px;margin-bottom:16px;font-size:17px;line-height:1.65}
header,nav{display:flex;gap:10px;flex-wrap:wrap;align-items:center}header strong{font-size:22px;margin-right:auto}
fieldset{border:0;min-width:0;padding:0}button{background:#f6e7e2;color:#603629;padding:10px 14px;border-radius:10px;margin:3px;cursor:pointer}button[aria-pressed=true],.primary{background:#914524;color:white}
label{display:block;margin:12px 0}select,textarea,input:not([type=checkbox]){display:block;width:100%;box-sizing:border-box;padding:12px;font:inherit;border-radius:10px}
article{padding:16px 0;white-space:pre-wrap;overflow-wrap:anywhere;border-top:1px solid #e6ccc3}.tree{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(240px,100%),1fr));gap:18px;border-top:2px solid #cc906e;margin-top:16px}.tree section{border-left:2px solid #cc906e;padding:12px}
[role=status]:not(:empty){position:sticky;bottom:8px;background:#fff6ee;padding:10px;z-index:1}
@media(max-width:640px){.studio{padding:12px}nav{display:grid;grid-template-columns:1fr 1fr;gap:6px}.tree{grid-template-columns:1fr}button{white-space:normal;overflow-wrap:anywhere}}
</style>
