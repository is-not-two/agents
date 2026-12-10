<script setup lang="ts">
import {computed,onUnmounted,ref,watch} from 'vue';
import {api,CommunityError,type StoredAttachment} from './api';
const props=defineProps<{postId:string;version:number;state?:string;files:StoredAttachment[];disabled:boolean}>();
const emit=defineEmits<{
 status:[value:{busy:boolean;dirty:boolean}];
 changed:[value:{postVersion:number;postState:string;file?:StoredAttachment;removedId?:string;files?:StoredAttachment[]}];
 failed:[value:unknown];
}>();
const selected=ref<File[]>([]),busy=ref(false),message=ref(''),error=ref('');
const maxBytes=1048576,maxFiles=3;
const pending=computed(()=>props.files.filter(f=>f.scan_state==='pending').length);
let active=true;
watch([()=>selected.value.length,busy],()=>emit('status',{busy:busy.value,dirty:selected.value.length>0}),{immediate:true});
onUnmounted(()=>{active=false;emit('status',{busy:false,dirty:false})});
function select(event:Event){
 const input=event.target as HTMLInputElement;const files=Array.from(input.files||[]);input.value='';error.value='';message.value='';
 if(props.files.length+selected.value.length+files.length>maxFiles){error.value='每帖最多3个附件，请减少所选文件。';return}
 for(const file of files){
  if(!file.size||file.size>maxBytes){error.value='每个附件须为非空文件，且不超过1 MiB。';return}
  if(!file.name.trim()||Array.from(file.name.trim()).length>150||/[\x00-\x1f/\\]/.test(file.name)){error.value='文件名须为1到150字，且不能包含路径或控制字符。';return}
  if(!/\.(png|jpe?g|pdf|txt|docx|xlsx)$/i.test(file.name)){error.value='请选择PNG、JPEG、PDF、TXT、DOCX或XLSX。';return}
 }
 selected.value.push(...files)
}
function content(file:File):Promise<string>{return new Promise((resolve,reject)=>{
 const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',',2)[1]||'');
 reader.onerror=()=>reject(Error('读取文件失败，请重新选择文件。'));reader.readAsDataURL(file)
})}
function failure(e:unknown){error.value=(e as Error).message||'操作失败，请稍后重试。';if(e instanceof CommunityError&&e.status===401)emit('failed',e)}
async function upload(){
 if(busy.value||props.disabled||props.state!=='pending'||!selected.value.length)return;
 busy.value=true;error.value='';message.value='';let version=props.version;
 try{
  for(const file of [...selected.value]){
   const encoded=await content(file);if(!active)break;
   const result=await api<{id:string;state:StoredAttachment['scan_state'];post_version:number;post_state:string;replayed:boolean}>('attachments','POST',
    {post_id:props.postId,version,filename:file.name,content:encoded});
   if(!active)break;version=result.post_version;
   selected.value.splice(selected.value.indexOf(file),1);
   emit('changed',{postVersion:version,postState:result.post_state,file:{id:result.id,filename:file.name,bytes:file.size,scan_state:result.state}});
   message.value=result.replayed?'已确认上次上传，不会重复占用附件名额。':'附件已保存，等待扫描；上传成功不等于可公开下载。'
  }
 }catch(e){if(active)failure(e)}finally{busy.value=false}
}
async function refresh(){
 if(busy.value||props.disabled)return;busy.value=true;error.value='';message.value='';
 try{
  const result=await api<{post_version:number;post_state:string;items:StoredAttachment[]}>('attachments/status?post='+encodeURIComponent(props.postId));
  if(active){emit('changed',{postVersion:result.post_version,postState:result.post_state,files:result.items});message.value='状态已刷新，尚未上传的文件选择仍保留。'}
 }catch(e){if(active)failure(e)}finally{busy.value=false}
}
async function remove(file:StoredAttachment){
 if(busy.value||props.disabled||!confirm('移除服务器上的「'+file.filename+'」？不会删除你的本地文件。'))return;
 busy.value=true;error.value='';message.value='';
 try{
  const result=await api<{post_version:number;post_state:string}>('attachments/remove','POST',{post_id:props.postId,file_id:file.id,version:props.version});
  if(active){emit('changed',{postVersion:result.post_version,postState:result.post_state,removedId:file.id});message.value='服务器附件已移除，本地文件未删除。'}
 }catch(e){if(active)failure(e)}finally{busy.value=false}
}
function label(file:StoredAttachment){return file.scan_state==='pending'?'等待扫描，不可下载':file.scan_state==='rejected'?'未通过检查，不可下载':props.state==='published'?'扫描通过，已发布':'扫描通过，待投稿发布'}
</script>
<template>
 <details v-if="state==='pending'||files.length" class="attachment-upload" :data-post="postId">
  <summary>{{files.length?'附件':'添加附件'}}（{{files.length}}/3）<span v-if="pending"> · 待检 {{pending}}</span></summary>
  <div class="attachment-body">
   <ul v-if="files.length" class="stored-files"><li v-for="file in files" :key="file.id">
    <div><strong>{{file.filename}}</strong><span class="file-state">{{label(file)}} · {{Math.ceil(file.bytes/1024)}} KB</span></div>
    <a v-if="state==='published'&&file.scan_state==='clean'" :href="'/api/community/download?file='+encodeURIComponent(file.id)">下载</a>
    <button v-if="['pending','rejected','withdrawn'].includes(state||'')" type="button" class="quiet" :disabled="busy||disabled" @click="remove(file)">移除附件</button>
   </li></ul>
   <p class="muted">每帖最多3个，每个最多1 MiB。支持PNG、JPEG、PDF、TXT、DOCX、XLSX。只有投稿已发布且文件扫描通过，才可公开下载。</p>
   <template v-if="state==='pending'&&files.length<maxFiles">
    <label>选择附件<input type="file" multiple accept=".png,.jpg,.jpeg,.pdf,.txt,.docx,.xlsx" :disabled="busy||disabled" @change="select"></label>
    <ul v-if="selected.length" class="selected-files"><li v-for="(file,index) in selected" :key="index"><span>{{file.name}} · {{Math.ceil(file.size/1024)}} KB · 尚未上传</span><button type="button" class="quiet" :disabled="busy" @click="selected.splice(index,1)">取消选择</button></li></ul>
    <button v-if="selected.length" type="button" :disabled="busy||disabled" @click="upload">{{busy?'正在处理附件…':'上传所选附件'}}</button>
   </template>
   <button type="button" class="quiet" :disabled="busy||disabled" @click="refresh">刷新状态，保留文件选择</button>
   <p v-if="message" role="status">{{message}}</p><p v-if="error" class="attachment-error" role="alert">{{error}}<br>未确认上传的文件仍保留，可刷新状态后重试。</p>
   <p class="muted">请勿上传客户资料、密码或其他隐私文件。扫描仅检查文件风险，不代表内容真实或绝对安全。含附件时暂不支持改稿；可先移除附件。</p>
  </div>
 </details>
</template>
<style scoped>
.attachment-upload{border-top:1px solid var(--line);margin-top:18px;padding-top:16px;font-size:16px;min-width:0}
.attachment-upload summary{font-weight:600}.attachment-body{display:grid;gap:16px;margin-top:18px;min-width:0}
.attachment-body>button{justify-self:start}.attachment-body p{margin:0;line-height:1.8}
.stored-files,.selected-files{list-style:none;margin:0;padding:0;display:grid;gap:12px}
.stored-files li,.selected-files li{display:flex;gap:16px;justify-content:space-between;align-items:center;border-bottom:1px solid var(--line);padding-bottom:12px;min-width:0;overflow-wrap:anywhere}
.stored-files li>div,.selected-files li>span{min-width:0}.file-state{display:block;color:var(--muted);font-size:15px;margin-top:5px}
.attachment-body button{font-size:16px;white-space:nowrap}.attachment-error{color:#8b333d}input[type=file]{max-width:100%;font-size:16px}
@media(max-width:680px){.stored-files li,.selected-files li{align-items:flex-start;flex-wrap:wrap}}
</style>
