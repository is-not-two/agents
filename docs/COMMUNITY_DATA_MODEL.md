# 工作互助社区：关系模型与事务设计

2026-12-02，逻辑设计草案；不作为可运行迁移。现有community命名空间增量扩展，不重建原表，不修改历史member/post ID。

## 1. 约定与现有实体

ID UUID；服务端生成；时间timestamptz统一UTC，前端按用户时区显示；金额bigint最小币种单位并保存currency，不用浮点；初期只有free模式，预算不代表实付款。正文text+长度约束；JSONB仅用于带版本的小型结构化环境或快照，不以JSONB大文档存所有事务关系。
沿用members/sessions/invitations/posts/post_revisions/reviews/attachments/attachment_content等。members.subject不是可公开资料。社区身份不授权workspace。新表均含created_at，变更型表增加updated_at及version bigint CHECK(version>0)。外键默认RESTRICT，删除成员先去标识化且处理关系，不级联删除交易/审计。

```mermaid
erDiagram
 MEMBERS ||--o{ QUESTIONS : authors
 POSTS ||--o{ METHOD_STEPS : defines
 QUESTIONS ||--o{ REPLIES : has
 MEMBERS ||--o{ HELP_REQUESTS : requests
 HELP_REQUESTS ||--o{ APPLICATIONS : receives
 HELP_REQUESTS ||--o{ CASES : historical_selections
 MEMBERS ||--o{ APPLICATIONS : applies
 CASES ||--o{ AGREEMENTS : versions
 AGREEMENTS ||--o{ AGREEMENT_ACCEPTANCES : confirms
 CASES ||--o{ CASE_MESSAGES : communicates
 CASES ||--o{ DELIVERIES : receives
 CASES ||--o{ CASE_FILES : owns
 DELIVERIES ||--o{ DELIVERY_FILES : includes
 CASES ||--o{ CASE_EVENTS : records
 CASE_EVENTS ||--o{ OUTBOX : notifies
```

## 2. 实体字典（新增为规划，不声称已建表）

| 表 | 主要字段与约束 | 索引/访问 |
|---|---|---|
| method_steps | id, snapshot_id FK, ordinal>0, action, expected_result, UNIQUE(snapshot_id,ordinal), UNIQUE(snapshot_id,id) | 按固定文章快照取步骤 |
| questions | id, author_id FK, source_snapshot_id?, source_step_id?, goal, actual, attempted, environment jsonb, state(open/resolved), accepted_reply_id?, accepted_reply_version?, visibility(pending/public/hidden), version | 公开(state,updated_at DESC,id DESC)部分索引；作者(author_id,updated_at,id) |
| replies | id, question_id FK, author_id FK, body, version, visibility, parent_reply_id? | (question_id,created_at,id)；最多一层引用，parent需同question |
| help_requests | id, requester_id FK, source_question_id?, public_title, public_summary, private_context, category, service_kind(diagnosis/guidance/delivery), mode(free/paid), budget_minor?, currency?, state, visibility, version | (category,state,updated_at,id)公开部分索引；(requester_id,updated_at,id) |
| applications | id, request_id FK, applicant_id FK, approach, estimate_hours?, offered_minor?, currency?, state(active/withdrawn/selected/not_selected), version, UNIQUE(request_id,applicant_id) | (request_id,state,created_at,id)、(applicant_id,updated_at,id) |
| cases | id, request_id FK, selected_application_id, requester_id, helper_id, state, agreement_id?, current_delivery_id?, version | UNIQUE(request_id) WHERE state<>'cancelled'；各参与者+updated_at+id |
| agreements | id, case_id FK, revision, deliverables, acceptance_criteria, excluded_scope, deadline_at, max_revisions>=0, immutable_snapshot jsonb, UNIQUE(case_id,revision) | UNIQUE(case_id,id)供同case复合FK；确认后不可修改 |
| agreement_acceptances | agreement_id FK, actor_id FK, accepted_at, UNIQUE(agreement_id,actor_id) | 服务验证actor是case双方，不能替对方确认 |
| case_messages | id, case_id FK, author_id, body, visibility(participants/support_only), version | (case_id,created_at,id)；对话默认不公开 |
| deliveries | id, case_id FK, agreement_id, author_id, ordinal, body, state(submitted/superseded/accepted), created_at | UNIQUE(case_id,ordinal)、UNIQUE(case_id,id)；accepted部分唯一每case最多1 |
| case_files | id, case_id FK, uploader_id FK, storage_kind(bytea/object), object_key?, payload?, hash_sha256, bytes, media_type, scan_state, file_ticket_id UNIQUE, deleted_at? | CHECK存储位置恰好一个；(case_id,created_at,id)；hash不做跨用户公开去重 |
| delivery_files | case_id, delivery_id, file_id；复合FK(case_id,delivery_id)及(case_id,file_id) | PK(delivery_id,file_id)，防跨case挂附件 |
| case_events | id bigint identity, case_id, actor_id, event_type, old_version, new_version, public_reason_code, metadata jsonb | (case_id,id)；只追加；不把正文/密码放metadata |
| outbox | id UUID, event_id, type, target_actor_id, dedupe_key UNIQUE, state, next_attempt_at, leased_until, attempts, last_error_code | (next_attempt_at,id) WHERE state IN(pending,retry)；worker带租约抢占 |
| notifications | id, recipient_id, event_id, kind, read_at, UNIQUE(recipient_id,event_id,kind) | (recipient_id,created_at,id)；不存私有正文副本 |
| operation_keys | actor_id, route, key UUID, request_hash, result_object_id, result_version, status, expires_at | PK(actor_id,route,key)；结果取回前重验权限，过期重放可409，不重执行 |
| reports | id, reporter_id, object_type, object_id, reason, state | 类型白名单+服务验证对象存在及举报资格；禁止任意表名拼SQL |
| support_access | id, case_id, support_actor_id, reason, expires_at, granted_by | 只读默认、限定case；异常访问审计 |
| source_consents | id, case_id, actor_id, purpose, consented_version, granted_at, revoked_at | UNIQUE(case_id,actor_id,purpose,consented_version)，公开案例须双方有效授权 |

### 2.1 反例审查新增实体

免费提问字段修订：questions.body为必填正文，title/goal/actual/attempted/environment为可选补充，不要求用户先完成结构化诊断。visibility正常直发public、存疑pending、举报复核后可hidden；记录matched_rule_ids、rule_set_version及decision原因码到受限审核事件，不公开规则和敏感原文。词库需版本化配置，不能写死在Vue。

| 表 | 字段与约束 | 用途 |
|---|---|---|
| content_snapshots | id, post_id FK, post_version, title, reviewed_body, digest, UNIQUE(post_id,post_version) | 为固定版本方法/步骤提供稳定父记录；旧post_revisions保留，不重写原ID |
| reply_versions | reply_id, question_id, version, body, visibility, UNIQUE(question_id,reply_id,version) | 回复改动后采纳仍指向原版本；编辑新版本重新审核，不能偷换已采纳答案 |
| case_revision_requests | id, case_id, delivery_id, requested_by, reason, agreement_id, state(open/addressed/rejected), version | 对具体交付提出修改；不能仅在消息中推断修改次数 |
| termination_requests | id, case_id, requested_by, reason, case_version, state(pending/confirmed/rejected/withdrawn/expired), version | 每case至多1个pending；请求不立即改变case状态；另一方确认才终止 |
| dispute_resolutions | id, case_id, support_actor_id, outcome(resume/cancel), reason, evidence_refs, expected_version | 授权介入的不可变处置，外部申诉不删原记录 |
| file_tickets | id, case_id, uploader_id, reserved_bytes, expires_at, state(reserved/uploaded/committed/expired/cancelled), actual_bytes?, hash?, version | 完成后只能绑定同case的一个case_file，UNIQUE(file_ticket_id) |
| storage_budgets | scope(user/global), owner_key, limit_bytes, reserved_bytes, used_bytes, version | 同步锁预算行，CHECK各值非负且reserved+used<=limit；用户→全局的统一锁顺序 |
| case_reviews | id, case_id, reviewer_id, reviewee_id, body, delivery_rating?, version, visibility | UNIQUE(case_id,reviewer_id)，只允许accepted/cancelled后真实参与者，拒绝自评/刷交易评分 |
| privacy_requests | id, actor_id, purpose(export/erase), state, requested_at, resolved_at, reason_code | 用户资料导出/删除与争议保留分开处理，输出限期下载且无其他人材料 |

content_snapshots由post发布/修订事务创建或从既有版本明确回填，方法步骤改为引用snapshot_id并UNIQUE(snapshot_id,ordinal)。questions保存source_snapshot_id/source_step_id可空；复合FK(snapshot_id,step_id)避免跨版本卡点。快照仅内部追溯，不能凭快照绕过来源撤回和当前公开权限。
questions补accepted_reply_version；replies的每个版本插入reply_versions，采纳复合FK(questions.id,accepted_reply_id,accepted_reply_version) → reply_versions(question_id,reply_id,version)。不再以当前reply.body替代被采纳的内容。

## 3. 不能只靠代码约定的完整性

- 所有复合FK引用端显式建立对应UNIQUE：method_steps(snapshot_id,id)、reply_versions(question_id,reply_id,version)、applications(request_id,id,applicant_id)、help_requests(id,requester_id)、cases(id,request_id)、agreements(case_id,id)、deliveries(case_id,id)、case_files(case_id,id)。不能只写单列主键就假定任意复合FK成立。可选source_step存在时source_snapshot必须非空；accepted_reply_id/version同空或同非空。
- 停用成员仍保留稳定member_id，禁止登录和新增操作，私有协作由受控终止/交接处理；不得改用同名账号继承材料权限。账号删除请求与必要履约记录的保留边界在上线前确定。

- accepted_reply_id/version使用§2.1的同问题同版本复合FK，并要求该版本为public；隐藏或新版本送审后原采纳标识显示来源不可用，公开搜索/AI不继续返回该版本正文。
- source_step引用固定source_version，不指向“最新”。posts历史版本记录来自post_revisions；文章删隐后公开引用只显示来源不可用。
- cases添加CHECK(requester_id<>helper_id)，复合FK(request_id,selected_application_id,helper_id) → applications(request_id,id,applicant_id)，并使requester_id与request的作者一致（复合FK）；不能选别帖申请或替换作者。
- 当前agreement_id与delivery_id使用(case_id,id)复合FK，防跨case验收。插入顺序case→agreement/delivery→回填引用，必要时延迟约束；不依赖循环初始化空值规避验证。
- 每个request最多一个非取消case：单个UNIQUE(request_id) WHERE state<>'cancelled'覆盖待确认/进行中/争议/已完成；创建前仍锁request并拒绝completed，避免两个不同状态的部分索引各允许一条。取消case保留历史。
- 用户不允许直接写状态字段；所有状态转移经服务事务+版本检查及对应角色约束。跨表状态一致性由一个事务处理，不用异步任务最终“修正”。
- 应用数据库角色不拥有表，不授予修改case_events、operation_keys结果的任意接口。SECURITY DEFINER若使用固定search_path、显式schema、撤销PUBLIC EXECUTE，逐函数核对调用者和对象。

## 4. 状态图与规则

```mermaid
stateDiagram-v2
 [*] --> draft
 draft --> open: 作者发布且审核准入
 open --> awaiting_acceptance: 选定一份申请并冻结约定
 awaiting_acceptance --> open: 拒绝或确认超时
 awaiting_acceptance --> active: 双方确认同版约定
 active --> submitted: 帮助者交付
 submitted --> active: 作者提出约定内修改
 submitted --> accepted: 作者验收当前交付
 active --> disputed: 参与者发起争议
 submitted --> disputed: 参与者发起争议
 disputed --> active: 有据记录继续处理
 disputed --> cancelled: 有据记录终止
 open --> cancelled: 作者关闭
 active --> cancelled: 双方终止或授权介入
 accepted --> [*]
 cancelled --> [*]
```

图是请求生命周期投影；cases从awaiting_acceptance开始，不保存draft/open假case。help_requests状态为draft/open/assigned/completed/cancelled；case状态为awaiting_acceptance/active/submitted/accepted/disputed/cancelled。确认失败：旧case→cancelled且request→open；active/submitted/disputed时request→assigned；accepted时request→completed。禁止直接将completed改回open。
验收后返工是售后记录或新需求，不能重写已确认成果。争议不赋予管理员任意公开文件权。无响应先提醒再按双方已接受的时限处理，初期人工处置，不自动扣款。

## 5. 关键事务伪SQL

实施约束清单：questions.state=resolved时accepted_reply_id/version必须非空；open时两者均空。case.state不为awaiting_acceptance/cancelled时agreement_id必须非空；submitted/accepted时current_delivery_id非空，关联delivery状态与case由同事务更新。application被选中后不可由申请者普通PATCH更新报价；变更走拒绝/终止流程。移除参与者权限不会级联删除合法交付历史。
全链锁顺序固定为request→case→agreement/delivery→file/ticket→budget行，涉及两个budget时按(scope,owner_key)稳定排序；选人、确认、交付、终止、争议处置与到期worker遵守同一顺序。文件预留若不需要case写锁，也不得先锁budget再反向锁case。用实际死锁与并发测试证明，不因伪SQL中写了FOR UPDATE就视为正确。

以下是实施契约，不是已经执行的SQL。命令顺序是权限→锁→检查→变更→事件与outbox→提交；网络/AI/扫描在事务外。

```sql
BEGIN;
-- actor_id来自已验证会话，operation_keys对同一个key先抢占并比较request_hash。
SELECT id, requester_id, state, version FROM community.help_requests
 WHERE id=:request_id AND requester_id=:actor_id FOR UPDATE;
-- 无权404；state<>open或version<>expected_version则409。
SELECT id, applicant_id FROM community.applications
 WHERE id=:application_id AND request_id=:request_id AND state='active' FOR UPDATE;
-- 插入awaiting_acceptance case及不可变agreement快照；作者确认该agreement。
-- request→assigned，version+1；其他申请只标not_selected，不删除。
-- 同事务写case_events、outbox和operation_keys结果；任何一步失败整体回滚。
COMMIT;
```

验收事务：锁case→核对actor=requester、version、state=submitted→current_delivery_id匹配、agreement_id匹配→所有交付文件clean且授权未撤销→case accepted及request completed→追加事件与outbox→提交。首期不插入支付记录。审核隐藏、用户封禁和附件扫描变更使用可重复顺序的锁，避免AB/BA死锁；遇死锁只对明确幂等事务有限重试。
outbox：短事务SELECT FOR UPDATE SKIP LOCKED取得任务并设lease，提交后调用外部系统；成功ack，失败指数退避+jitter及次数/总时长上限，租约过期可重领。至少一次不是恰好一次，通知/索引消费者按event_id去重。超时未知结果先查提供方状态，不重复资金或不可逆操作。

## 6. 查询、索引与增长

- 所有列表keyset分页，稳定键(updated_at,id)或(created_at,id)，游标包含排序与筛选指纹且校验，不让客户端指定任意SQL。变更排序允许刷新看到变化，不承诺全局快照；导出使用有界快照单独授权。
- case列表用requester_id/helper_id两条索引查询后有界合并，不每行附带N+1查最新消息；计数采用有限聚合或异步投影并注明延迟。
- 历史append表先增长监控，超过保留/维护窗口再按created_at月分区，考虑PG唯一键包含分区键的约束；不能把现在全局event_id唯一假设无损迁移。
- 搜索只索引公开投影；正文trgm GIN的写放大需测，中文单字不强行模糊扫全库。向量索引与公开epoch版本对齐，过时命中返回前再过滤。
- 附件配额统计不能只用sum后插入；沿用已有并发预留机制思想，后续按用户/全局原子预算行，避免一把全站锁成为瓶颈。计费逻辑字节和物理磁盘利用率分开。

## 7. 将来支付域（首期不建钱包）

独立orders、milestones、payment_attempts、provider_events、settlements、refunds；以case/协议快照关联，不改写历史金额。payment_attempts(provider,provider_order_id)唯一，provider_events(provider,event_id)唯一；金额/币种/商户/订单全部验签后核对。平台服务费另列，不把总成交额记收入。
资金状态示意：unpaid→pending_confirmation→paid_pending_settlement→settlement_pending→settled；refund_pending/refunded/failed/unknown独立明确定义。对方已扣款但本地超时为unknown待查，不当failed再扣；case已验收不等于支付已结算，退款也不等于case删除。
保存可对账的资金分录/外部凭证，任何余额只作为提供方结算投影而非自营储值承诺；每日对账差异阻断进一步结算并告警。自然人准入、税务、争议与退款法律规则不由此表设计替代。
