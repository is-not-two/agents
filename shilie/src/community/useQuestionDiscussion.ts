import {computed,onUnmounted,ref,watch,type ComputedRef,type Ref} from "vue";
import {api,CommunityError} from "./api";
import {useCommunity} from "./store";

export interface DiscussionQuestion {
 id:string;version:number;visibility:"pending"|"public"|"hidden";state:"open"|"resolved";
 viewer_is_author?:boolean;accepted_reply_id?:string|null;accepted_reply_version?:number|null;
}
export interface QuestionReply {
 id:string;body:string;visibility:"pending"|"public"|"hidden";version:number;created_at:string;author_name:string;can_edit:boolean;
}
type ReplyPayload={request_id:string;body:string};
type ResolutionPayload={request_id:string;expected_version:number;reply_id?:string;reply_version?:number;reason:string};
type Mutation={questionId:string;kind:"resolution"|"reopen";payload:ResolutionPayload};

/** Owns drafts across parent metadata refresh, never persists private text to storage. */
export function useQuestionDiscussion(questionId:ComputedRef<string>,question:Readonly<Ref<DiscussionQuestion|undefined>>,refreshQuestion:()=>Promise<void>){
 const session=useCommunity();
 const replies=ref<QuestionReply[]>([]),replyBody=ref(""),replyLoading=ref(false),replySending=ref(false),resolutionSending=ref(false);
 const replyError=ref(""),replyNotice=ref(""),replyNext=ref<string|null>(null),replyUncertain=ref(false),reopenReason=ref("");
 const replyAttempt=ref<ReplyPayload>(),resolutionAttempt=ref<Mutation>();
 const discussionBusy=computed(()=>replySending.value||resolutionSending.value);
 const discussionDirty=computed(()=>!!replyBody.value||replyUncertain.value||!!resolutionAttempt.value||!!reopenReason.value);
 let generation=0,active=true,draftOwner="";
 function clearDraft(){replyBody.value="";replyAttempt.value=undefined;replyUncertain.value=false;reopenReason.value="";resolutionAttempt.value=undefined;draftOwner=""}
 function replyChanged(){if(!replyUncertain.value)replyAttempt.value=undefined;if(!draftOwner&&session.memberId)draftOwner=session.memberId}
 function fail(e:unknown){
  replyError.value=e instanceof Error?e.message:"暂时无法处理，请重试。";
  if(e instanceof CommunityError&&(e.status===401||e.code==="identity_changed"))void session.restore();
 }
 async function loadReplies(more=false){
  const id=questionId.value,member=session.memberId,seq=++generation;
  if(!id||question.value?.visibility!=="public"){replies.value=[];replyNext.value=null;replyLoading.value=false;return}
  replyLoading.value=true;
  if(!more){replies.value=[];replyNext.value=null}
  try{
   const data=await api<{items:QuestionReply[];next:string|null}>("questions/"+encodeURIComponent(id)+"/replies"+(more&&replyNext.value?"?before="+encodeURIComponent(replyNext.value):""));
   if(!active||seq!==generation||member!==session.memberId||id!==questionId.value)return;
   replies.value=more?[...replies.value,...data.items.filter(r=>!replies.value.some(old=>old.id===r.id))]:data.items;replyNext.value=data.next;
  }catch(e){if(active&&seq===generation&&member===session.memberId)fail(e)}
  finally{if(seq===generation)replyLoading.value=false}
 }
 async function sendReply(){
  if(discussionBusy.value||resolutionAttempt.value||session.status!=="member"||question.value?.visibility!=="public")return;
  if(!replyBody.value.trim()){replyError.value="请先填写回复内容。";return}
  const id=questionId.value,member=session.memberId;
  const payload=replyAttempt.value||{request_id:crypto.randomUUID(),body:replyBody.value};
  draftOwner=member;replyAttempt.value=payload;replySending.value=true;replyError.value="";replyNotice.value="";
  try{
   const result=await api<{visibility:string}>("questions/"+encodeURIComponent(id)+"/replies","POST",payload);
   if(!active||id!==questionId.value||member!==session.memberId)return;
   replyBody.value="";replyAttempt.value=undefined;replyUncertain.value=false;draftOwner="";
   replyNotice.value=result.visibility==='public'?"已确认该回复已公开。":result.visibility==='hidden'?"已确认该回复已隐藏，仅你可查看。":"回复已收到，审核通过后公开。目前仅你可查看。";await loadReplies();
  }catch(e){
   if(!active||id!==questionId.value||member!==session.memberId)return;
   replyUncertain.value=!(e instanceof CommunityError)||e.status>=500&&e.code!=="policy_unavailable";
   if(!replyUncertain.value)replyAttempt.value=undefined;
   fail(e);
  }finally{replySending.value=false}
 }
 function editReplyAfterUncertain(){
  if(confirm("回复可能已经发送成功。放弃确认并重新编辑，可能产生重复回复。继续？")){replyUncertain.value=false;replyAttempt.value=undefined}
 }
 async function mutate(kind:"resolution"|"reopen",reply?:QuestionReply){
  if(discussionBusy.value||replyUncertain.value||session.status!=="member")return;
  const q=question.value,id=questionId.value,member=session.memberId;if(!q)return;
  let operation=resolutionAttempt.value;
  if(!operation){
   if(!q.viewer_is_author||q.visibility!=="public")return;
   if(kind==="resolution"&&(!reply||reply.visibility!=="public"||q.state!=="open"))return;
   if(kind==="reopen"&&(!reopenReason.value.trim()||q.state!=="resolved")){replyError.value="请填写重新打开的原因。";return}
   if(kind==="resolution"&&!confirm("将采纳这条回复的当前版本，并把问题标记为已解决。继续？"))return;
   operation={questionId:id,kind,payload:{request_id:crypto.randomUUID(),expected_version:q.version,reason:kind==="reopen"?reopenReason.value:"",
    ...(reply?{reply_id:reply.id,reply_version:reply.version}:{})}};
  }
  draftOwner=member;resolutionAttempt.value=operation;resolutionSending.value=true;replyError.value="";replyNotice.value="";
  try{
   const data=await api<{state:"open"|"resolved"}>("questions/"+encodeURIComponent(operation.questionId)+"/"+operation.kind,"POST",operation.payload);
   if(!active||id!==questionId.value||member!==session.memberId)return;
   resolutionAttempt.value=undefined;reopenReason.value="";
   replyNotice.value=data.state==="resolved"?"已采纳指定版本的回复，并标记为已解决。":"问题当前为待帮助状态。";
   await refreshQuestion();await loadReplies();
  }catch(e){
   if(!active||id!==questionId.value||member!==session.memberId)return;
   if(e instanceof CommunityError&&e.status<500)resolutionAttempt.value=undefined;
   fail(e);
  }finally{resolutionSending.value=false}
 }
 async function refreshDiscussion(){if(!discussionBusy.value){replyError.value="";await refreshQuestion();await loadReplies()}}
 function retryResolution(){if(resolutionAttempt.value)void mutate(resolutionAttempt.value.kind)}
 watch(questionId,(id,old)=>{if(id!==old){clearDraft();replies.value=[];replyNotice.value="";replyError.value="";generation++}});
 watch(()=>[question.value?.id,question.value?.version,question.value?.visibility],()=>{void loadReplies()},{immediate:true});
 watch(()=>session.memberId,(id)=>{
  generation++;replies.value=[];replyNext.value=null;
  if(id&&draftOwner&&id!==draftOwner){clearDraft();replyNotice.value="已切换成员，上一位成员的回复输入已清除。"}
  if(question.value?.visibility==="public")void loadReplies();
 });
 watch(()=>session.logoutEpoch,()=>{clearDraft();replies.value=[];replyNotice.value="";replyError.value=""});
 watch(reopenReason,()=>{if(!draftOwner&&session.memberId)draftOwner=session.memberId});
 onUnmounted(()=>{active=false;generation++});
 return {replies,replyBody,replyLoading,replySending,replyError,replyNotice,replyNext,replyUncertain,reopenReason,
  resolutionSending,resolutionAttempt,discussionBusy,discussionDirty,replyChanged,sendReply,loadReplies,
  mutate,refreshDiscussion,retryResolution,editReplyAfterUncertain,clearDiscussionDraft:clearDraft};
}
