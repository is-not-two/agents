<script setup lang="ts">
import {ref,onMounted,onUnmounted} from "vue"
import {computed} from "vue"
import {useRoute} from "vue-router"
import MemberItems from "./MemberItems.vue"
const route=useRoute()
const section=computed(()=>String(route.params.tool))
const kind=computed(()=>section.value==="notes"?"note":section.value==="flows"?"flow":section.value==="tasks"?"task":null)
import DiscoveryStudio from "./module/items/DiscoveryStudio.vue"
const id=ref(""),name=ref(""),notice=ref("正在核对成员身份…"),token=ref("")
let seq=0
function reset(){seq++;id.value="";name.value="";notice.value="请使用个人邀请凭据登录，或先在交流区登录。"}
async function check(){
 const n=++seq
 try{
  const res=await fetch("/api/community/session",{cache:"no-store"})
  if(res.status===401||res.status===403){if(n===seq)reset();return}
  if(!res.ok)throw Error()
  const {member}=await res.json()
  if(n!==seq)return
  if(id.value&&id.value!==member.member_id){reset();notice.value="账号已切换，请重新进入。";return}
  id.value=member.member_id;name.value=member.display_name;notice.value=""
 }catch{if(n===seq){if(id.value)notice.value="身份检查未完成，请重新检查网络。";else reset()}}
}
async function enter(method:string){
 const body=method==="POST"?JSON.stringify({token:token.value.trim()}):undefined
 token.value=""
 try{
  const res=await fetch("/api/community/session",{method,body,headers:{"Content-Type":"application/json"}})
  if(!res.ok)throw Error()
  reset()
  if(method==="POST")await check()
 }catch{notice.value="操作未成功，请核对登录状态。"}
}
function refresh(){if(!document.hidden)void check()}
let timer:number
onMounted(()=>{void check();timer=window.setInterval(refresh,60000);document.addEventListener("visibilitychange",refresh);window.addEventListener("pageshow",refresh)})
onUnmounted(()=>{seq++;clearInterval(timer);document.removeEventListener("visibilitychange",refresh);window.removeEventListener("pageshow",refresh)})
</script>
<template>
<main class="member-space">
<header><RouterLink to="/login">← 返回工作台登录</RouterLink><a href="/static/vue/community.html">交流区</a>
<strong>{{name}}</strong><button v-if="id" @click="enter('DELETE')">退出成员账号</button></header>
<p v-if="notice" role="status">{{notice}}</p>
<nav v-if="id"><RouterLink to="/explore/simulate">探索工作室</RouterLink><RouterLink to="/explore/notes">知识库</RouterLink><RouterLink to="/explore/flows">工作流</RouterLink><RouterLink to="/explore/tasks">后台任务</RouterLink></nav>
<MemberItems v-if="id&&kind" :key="id" :member="id" :kind="kind" @expired="reset"/>
<DiscoveryStudio v-else-if="id" :key="id" :member="id" @expired="reset"/>
<form v-else @submit.prevent="enter('POST')"><h1>个人探索空间</h1><p>个人档案独立保存，不共享站主的工作台。</p>
<label>邀请凭据 <input type="password" v-model="token" required autocomplete="off"></label>
<button>进入空间</button><button type="button" @click="check">已登录，重新检查</button></form>
</main>
</template>
<style scoped>
.member-space{width:min(1060px,96vw);margin:24px auto;color:#392d30}
nav a.router-link-active{color:#963e22;font-weight:bold}nav,header,form,p{display:flex;flex-wrap:wrap;align-items:center;gap:16px;background:#fffaf7;padding:18px;border-radius:16px;margin-bottom:16px}
strong{margin-left:auto}button,input{padding:12px;border-radius:10px;background:#f7e4de;color:#563320;max-width:100%}
h1{width:100%}
</style>
