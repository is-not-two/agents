<script setup lang="ts">
import type {RouteLocationRaw} from 'vue-router';
import type {Answer,Evidence} from './api';
import {sourceOrderEvidence} from './api';
import PlainText from './PlainText.vue';
defineProps<{answer:Answer;sourceLink:(item:Evidence)=>RouteLocationRaw}>();
</script>
<template>
 <section v-if="answer.mode==='ai_summary'&&answer.summary?.length" class="grounded-summary" aria-label="AI整理的要点">
  <p class="summary-note">未标注的要点是 AI 整理，可能存在误解；标注“保留原文”的部分直接显示引用，不代表内容已经实操验证。请结合出处核对。</p>
  <ol class="summary-points">
   <li v-for="(item,index) in answer.summary" :key="index">
    <template v-if="item.presentation==='source_order'">
     <strong class="source-order-label">操作顺序 · 保留原文</strong>
     <p class="source-order-note">不将 AI 改写的前后关系直接作为操作建议，请按各份原文分别核对。</p>
     <blockquote v-for="citation in item.citations" :key="'source-'+citation">
      <PlainText v-if="answer.evidence[citation]" :text="answer.evidence[citation]!.quote"/>
     </blockquote>
    </template>
    <span v-else>{{item.text}}</span>
    <template v-for="citation in item.citations" :key="citation">
     <RouterLink v-if="answer.evidence[citation]" class="summary-citation" :to="sourceLink(answer.evidence[citation]!)" :aria-label="`依据 ${citation+1}：查看《${answer.evidence[citation]!.title}》的引用版本`">[{{citation+1}}]</RouterLink>
    </template>
   </li>
  </ol>
  <h3 v-if="answer.evidence.some((_,i)=>!sourceOrderEvidence(answer,i))">其他原文依据</h3>
 </section>
</template>
<style scoped>
.summary-note{font-size:16px;color:var(--muted);line-height:1.8;margin:16px 0 22px}
.summary-points{padding-left:1.4em;margin:0 0 28px;line-height:1.9;overflow-wrap:anywhere}
.summary-points li{padding-left:5px;margin-bottom:16px}
.summary-citation{display:inline-block;min-width:2rem;margin-left:6px;text-align:center;font-size:16px}
.source-order-label{font-size:17px}
.source-order-note{font-size:16px;color:var(--muted);margin:8px 0}
.summary-points blockquote{margin:10px 0;padding-left:14px;border-left:2px solid var(--line);font-size:17px}
h3{font-size:18px;border-top:1px solid var(--line);padding-top:22px;margin-bottom:0}
</style>
