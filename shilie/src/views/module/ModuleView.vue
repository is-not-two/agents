<script setup lang="ts">
import { computed, defineAsyncComponent } from "vue";
import { useRoute } from "vue-router";
import { ArrowUpRight } from "lucide-vue-next";
import { childModules, findModule } from "@/views/category/categories.config";
import EmptyState from "@/components/EmptyState.vue";
import { specs } from "./items/record-specs";

const route = useRoute();
const found = computed(() => findModule(String(route.params.moduleId)));
const children = computed(() => childModules(found.value?.module.id || ""));
const JobFlow = defineAsyncComponent(() => import("./items/JobFlowView.vue"));
const Records = defineAsyncComponent(() => import("./items/RecordCollection.vue"));
const Documents = defineAsyncComponent(() => import("./items/DocumentsSearchView.vue"));
const Jobs = defineAsyncComponent(() => import("./items/JobsListView.vue"));
const Capabilities = defineAsyncComponent(() => import("./items/CompanyCapabilitiesView.vue"));
const Planning = defineAsyncComponent(() => import("./items/PlanningView.vue"));
const CoCreate = defineAsyncComponent(() => import("./items/CoCreateView.vue"));
const Connection = defineAsyncComponent(() => import("./items/ConnectionView.vue"));
const Appearance = defineAsyncComponent(() => import("./items/AppearanceView.vue"));
const Weekly = defineAsyncComponent(() => import("./items/WeeklyView.vue"));
const Notifications = defineAsyncComponent(() => import("./items/NotificationsView.vue"));
const Stages = defineAsyncComponent(() => import("./items/StagesView.vue"));
const Insights = defineAsyncComponent(() => import("./items/JobInsightsView.vue"));
const AgentStudio = defineAsyncComponent(() => import("./items/AgentStudioView.vue"));
const Resumes = defineAsyncComponent(() => import("./items/ResumePanel.vue"));
const Backup = defineAsyncComponent(() => import("./items/BackupView.vue"));
const Learning = defineAsyncComponent(() => import("./items/LearningView.vue"));
const Evaluation = defineAsyncComponent(() => import("./items/EvaluationView.vue"));
const Private = defineAsyncComponent(() => import("./items/PrivateView.vue"));
const TaskQueue = defineAsyncComponent(() => import("./items/TaskQueueView.vue"));
const RunHistory = defineAsyncComponent(() => import("./items/RunHistoryView.vue"));
const Collaboration = defineAsyncComponent(() => import("./items/CollaborationView.vue"));
const AgentMemory = defineAsyncComponent(() => import("./items/AgentMemoryView.vue"));
const AgentCapabilities = defineAsyncComponent(() => import("./items/AgentCapabilitiesView.vue"));
const MarkdownImport = defineAsyncComponent(() => import("./items/MarkdownImport.vue"));
const Diagnostics = defineAsyncComponent(() => import("./items/DiagnosticsView.vue"));
const JobPreparation = defineAsyncComponent(() => import("./items/JobPreparationView.vue"));
const BossSync = defineAsyncComponent(() => import("./items/JobBossSyncView.vue"));
const jobTableDescriptions: Record<string, string> = {
  jobs: "按公司查看所有投递，推进状态并筛选待跟进。",
  resumes: "上传并解析简历，管理版本、查看正文、对照岗位要求。",
  "company-capabilities": "把招聘要求拆成能力项，形成可逐条核对的能力清单。",
  "job-insights": "对照岗位要求与已有经历，标记证据和待补项。",
  "job-weekly": "查看每周投递、面试、复习与待跟进的统计。",
};
const jobTables = ["jobs", "resumes", "company-capabilities", "job-insights", "job-weekly"].map(id => ({
  ...findModule(id)!.module, description: jobTableDescriptions[id] || "",
}));
</script>

<template>
  <div class="page-frame">
    <template v-if="found">
      <header class="page-heading glass" :class="{ 'page-heading--compact': found.module.id === 'cocreate' }" :data-tint="found.category.tint">
        <p class="page-parent">{{ found.category.name }}</p>
        <h1>{{ found.module.name }}</h1><p v-if="found.module.desc">{{ found.module.desc }}</p>
      </header>
      <nav v-if="children.length && found.module.id !== 'job-flow'" class="business-actions" :aria-label="found.module.name + '内功能'">
        <RouterLink v-for="child in children" :key="child.id" class="secondary" :to="'/module/' + child.id">{{ child.name }}</RouterLink>
        <RouterLink v-if="found.module.id === 'agent-studio'" class="secondary" to="/module/task-queue?launch=now">即时运行</RouterLink>
      </nav>
      <JobFlow v-if="found.module.id === 'job-flow'" />
      <Documents v-else-if="found.module.id === 'documents'" />
      <Jobs v-else-if="found.module.id === 'jobs'" />
      <Capabilities v-else-if="found.module.id === 'company-capabilities'" />
      <Planning v-else-if="found.module.id === 'planning'" />
      <CoCreate v-else-if="found.module.id === 'cocreate'" />
      <Connection v-else-if="found.module.id === 'connections'" />
      <Appearance v-else-if="found.module.id === 'appearance'" />
      <Weekly v-else-if="found.module.id === 'job-weekly'" />
      <Notifications v-else-if="found.module.id === 'notifications'" />
      <Stages v-else-if="found.module.id === 'stages'" />
      <Insights v-else-if="found.module.id === 'job-insights'" />
      <AgentStudio v-else-if="found.module.id === 'agent-studio'" />
      <Resumes v-else-if="found.module.id === 'resumes'" :key="route.fullPath"
        :initial-resume="typeof route.query.resume === 'string' ? route.query.resume : undefined" />
      <JobPreparation v-else-if="found.module.id === 'job-prep' || found.module.id === 'job-resume-ai'" :key="route.fullPath"
        :initial-lead="typeof route.query.lead === 'string' ? route.query.lead : undefined" :optimize-only="found.module.id === 'job-resume-ai'" />
      <BossSync v-else-if="found.module.id === 'job-boss-sync'" />
      <section v-else-if="found.module.id === 'job-tables'" class="business-panel glass job-tables-hub" aria-label="求职单表入口">
        <h2>选择要管理的表</h2>
        <p class="job-tables-lead">每种记录单独维护、单独保留版本。选择一张表开始，修改或删除某一类记录不会覆盖其他表。</p>
        <div class="module-grid job-tables-grid">
          <RouterLink v-for="entry in jobTables" :key="entry.id" class="module-card job-table-card" :to="'/module/' + entry.id">
            <div><h3>{{ entry.name }}</h3><p>{{ entry.description }}</p></div>
            <ArrowUpRight :size="18" aria-hidden="true" />
          </RouterLink>
        </div>
      </section>
      <Backup v-else-if="found.module.id === 'backup'" />
      <Learning v-else-if="found.module.id === 'learning'" />
      <Evaluation v-else-if="found.module.id === 'evaluation'" />
      <Private v-else-if="found.module.id === 'private'" />
      <TaskQueue v-else-if="found.module.id === 'task-queue'" />
      <RunHistory v-else-if="found.module.id === 'runs'" />
      <Collaboration v-else-if="found.module.id === 'collaboration'" />
      <AgentMemory v-else-if="found.module.id === 'agent-memory'" />
      <AgentCapabilities v-else-if="found.module.id === 'agent-capabilities'" />
      <Diagnostics v-else-if="found.module.id === 'diagnostics'" />
      <template v-else-if="specs[found.module.id]">
        <MarkdownImport v-if="found.module.id === 'knowledge'" />
        <Records :module-id="found.module.id" :spec="specs[found.module.id]" />
      </template>
      <EmptyState v-else title="业务功能尚未接入" description="这个模块的入口已就绪。本阶段只验证导航，不展示虚假的业务操作。" />
    </template>
    <EmptyState v-else title="找不到这个模块" description="可以返回工作台重新选择。"><RouterLink to="/workspace">回到工作台</RouterLink></EmptyState>
  </div>
</template>

<style scoped>
.job-tables-hub { display: grid; gap: 14px; }
.job-tables-lead { max-width: 760px; color: var(--muted); line-height: 1.75; }
.job-tables-grid { grid-template-columns: repeat(auto-fit, minmax(270px, 1fr)); margin-top: 4px; }
.job-table-card { align-items: flex-start; min-height: 126px; padding: 19px 20px; border: 1px solid var(--edge); border-radius: 15px; background: color-mix(in srgb, var(--solid) 72%, transparent); transition: transform .16s ease, border-color .16s ease, box-shadow .16s ease; }
.job-table-card:hover { border-color: color-mix(in srgb, var(--accent) 55%, var(--edge)); box-shadow: 0 12px 26px -18px rgba(92, 49, 35, .35); }
.job-table-card h3 { margin: 0; font: 700 21px/1.35 var(--serif); }
.job-table-card p { margin: 7px 0 0; font-size: 14px; line-height: 1.7; color: var(--muted); }
.job-table-card svg { margin-top: 3px; flex: none; color: var(--accent-ink); }
</style>
