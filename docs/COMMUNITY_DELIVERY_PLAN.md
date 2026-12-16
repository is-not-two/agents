# 社区架构：接口、迁移与验收计划

2026-12-02；与 COMMUNITY_ARCHITECTURE.md、COMMUNITY_DATA_MODEL.md配套。本文接口为规划，不是运行服务的OpenAPI。实现时生成真实Pydantic/OpenAPI/TS类型并做契约差异测试。

## 1. API约定

前缀/api/community。现有posts、topics、reviews、session、attachments等接口不替换。所有新写请求含request_id UUID和修改时expected_version；会话确定actor。JSON禁未声明字段，公开投影字段白名单。列表返回items/next，默认20最大50，body长度与错误原因代码服务端校验。预算minor integer且currency ISO代码；free模式不接受实付、账户或付款状态。
成功返回{id,version,state,request_id}；错误{code,message,request_id,current_version?}，无权对象不返回current_version。201创建、200重放（旧附件201重放保持兼容）、202已入队非完成；401未登录、403角色不足、404对象不可见、409冲突/状态不符/同键不同请求、413超大小、422字段错误、429有Retry-After、503容量已满。不得把AI/文件任务202当作完成。

| method/path | actor及输入 | 核心结果/约束 |
|---|---|---|
| GET /questions | 匿名；filter,cursor | 仅公开问题，正文按列表/详情分开 |
| POST /questions | 成员；body必填，title/environment/attempted/source等可选 | 服务端基础检查通过立即public；明确阻断422；存疑pending并明确提示，不伪称已公开 |
| GET /questions/{id} | 公开或作者/审核授权 | 返回当前可见版本及已解决关联 |
| POST /questions/{id}/replies | 成员；body,parent?,request_id | 待审核回复，同一question引用 |
| GET /questions/{id}/replies | 公开/作者 | 只返回可见回复，未公开回复仅本人或审核可见 |
| POST /questions/{id}/resolution | 问题作者；reply_id,reply_version,expected_version | reply同问题且公开；采纳绑定版本 |
| POST /questions/{id}/reopen | 问题作者；reason,expected_version | 撤销已解决标记，留事件 |
| GET /help-requests | 匿名；category,state,cursor | 只公开脱敏summary |
| POST /help-requests | 成员；goal/context/service_kind/mode=free | 私有背景与公开摘要分离；发布前确认脱敏 |
| GET /help-requests/{id} | 按公开/作者授权 | 不泄露申请明细、private_context |
| POST /help-requests/{id}/applications | 非作者成员；approach,estimate,request_id | 一人一条申请，重放不重复 |
| GET /help-requests/{id}/applications | 作者看全体；申请者只看自己 | 不以同一个公共缓存存两种结果 |
| POST /applications/{id}/withdraw | 本人；expected_version | 未选中可撤；已选中走拒绝/终止流程 |
| POST /help-requests/{id}/selection | 作者；application_id,agreement,expected_version | 锁request，只产生一个有效case |
| GET /cases/{id} | 双方或限时support | 当前约定、状态、可执行动作及version |
| POST /cases/{id}/agreement-acceptances | 选定帮助者；agreement_id,expected_version | 作者在selection已确认同版快照；帮助者确认后才active |
| POST /cases/{id}/decline | 选定帮助者；reason,expected_version | 仅awaiting_acceptance；取消旧case，重新开放request |
| POST /cases/{id}/cancel-selection | 发帖人；reason,expected_version | 仅awaiting_acceptance且未开始工作；重新招募，不能单方面终止active |
| GET/POST /cases/{id}/messages | 双方；cursor / body,request_id | 私有、分页、记录版本；不首期要求WebSocket |
| POST /cases/{id}/deliveries | 帮助者；agreement_id,body,file_ids,expected_version | 文件必须同case且clean；冻结交付快照 |
| POST /cases/{id}/revision-requests | 作者；delivery_id,reason,expected_version | 记录具体修改，次数/范围核对，超范围另确认 |
| POST /cases/{id}/acceptance | 作者；delivery_id,agreement_id,expected_version | 只验收current版本，不触发资金 |
| POST /cases/{id}/disputes | 任一参与者；reason,expected_version | 冻结验收，support授权不自动扩散 |
| POST /cases/{id}/termination-requests | 任一参与者；reason,expected_version | active后须另一方确认或support有据处理 |
| POST /cases/{id}/termination-confirmations | 另一方；termination_request_id,expected_version | 终止后撤销签名下载新授权，保留争议所需证据 |
| POST /help-requests/{id}/close | 作者；reason,expected_version | 仅draft/open；有case不得直接关闭 |
| GET /my/participation | 成员；role,state,cursor | 仅自己参与的对象 |
| GET /notifications | 本人；cursor | 不返回其他成员通知 |
| POST /cases/{id}/file-tickets | 参与者；filename,bytes,mime,hash? | 预留配额，返回限时票据；不能信任客户端hash |
| PUT /case-file-tickets/{id}/content | 票据所有者；二进制 | 限额上传、实测字节/hash、待扫描；不与旧base64接口混用 |
| POST /case-file-tickets/{id}/complete | 票据所有者；request_id | 幂等提交扫描任务，不标clean |
| GET /case-files/{id}/content | 当前参与者/授权support | 必须clean，no-store+attachment；没有权限404 |
| PATCH /questions/{id} | 作者；已声明可编辑字段,expected_version | 新正文重新过服务端检查；正常立即公开，存疑转pending，阻断保留原版本；version+1，不改作者/评分 |
| PATCH /replies/{id} | 作者；body,expected_version | 冻结旧版本，新版本待审，旧采纳不可偷换 |
| PATCH /help-requests/{id} | 作者；公开摘要/上下文,expected_version | 仅draft/open；正文改动送审，active不暗改约定 |
| POST /help-requests/{id}/publish | 作者；expected_version | draft提交审核，visibility仍pending；通过后才可招募 |
| POST /cases/{id}/termination-rejections | 另一方；termination_request_id,reason,expected_version | 拒绝请求不终止case，可发起争议 |
| POST /cases/{id}/termination-withdrawals | 发起者；termination_request_id,expected_version | 仅pending可撤回，不复活已终止case |
| POST /support/cases/{id}/resolutions | 已授予处置权限的support；outcome,resolution,expected_version | 仅disputed→active/cancelled；读权限不足以处置 |
| POST /reports | 成员；object_type,object_id,reason | 目标白名单并验证可举报资格 |
| GET /moderation/queue | moderator；cursor,kind | 只含待审公开内容，不含private_context或case交付 |
| POST /moderation/decisions | moderator；kind,id,expected_version,visibility,reason | 原子审核；作者不得自审，通过才公开，隐藏更新epoch |
| POST /cases/{id}/publication-consents | 参与者；purpose,content_digest,expected_version | 双方对相同脱敏内容有效授权后方可另行发布 |
| POST /cases/{id}/publication-consents/revoke | 授权本人；consent_id,expected_version | 撤销后停止新公开展示/索引，不承诺撤回外部副本 |
| POST /me/privacy-requests | 本人；purpose,request_id | 创建导出/删除申请，审核保留义务，不直接删全部履约 |

POST /help-requests默认创建draft，publish后提交审核，公开审核通过才能接受申请；作者可另选不公开的私有邀请协作，但首期未做私邀功能时不能伪称支持。question正常内容直发、reply仍沿既定pending规则，本次只调整免费提问；不混用help_request生命周期。help_request审核通过仍需mode=free且账号有效，不能审核一通过就把付费功能打开。

免费提问过滤：前端可提示但服务端必须独立执行；规范化Unicode/大小写用于规则匹配，保留原文，不用简单子串匹配所有词；规则区分明确禁止、上下文存疑、普通技术词。疑似密码/密钥提示脱敏，正文不在错误日志或提示中完整回显。返回code=content_blocked或content_review_required，表单保留，不向用户暴露整套过滤策略。反垃圾还需账号/IP频率限制、重复内容识别、举报与事后隐藏；关键词不是全部审核能力。上传图片/文件不能只靠文字词库，仍保持现有扫描与下载限制。

报告/审核沿既有moderation模式扩展，但新对象须明确进入审核队列；不能让内容作者自行改可见性。support争议处置需要独立受控入口、理由及限时授权，先人工流程，不给任意SQL或万能管理员API。
路由更新同时检查main.py的public origin method/path白名单，参数路径需精确匹配安全解析；不能添加未经验证的全前缀豁免。静态SPA路由不等于API授权。

## 2. 示例：选人失败和超时恢复

选择请求{request_id,application_id,expected_version:3,agreement:{deliverables,acceptance_criteria,excluded_scope,deadline_at,max_revisions}}。
服务端锁行，校验作者、申请与版本，事务创建case及协议并写outbox，返回201；同键同内容重放200返回同case；同键不同内容409。客户端超时不新建request_id，先调用同命令安全重放；对外响应始终先重新验证当前权限，不返回过期敏感结果。
selection同时保存作者对确切agreement快照的确认；帮助者确认会增加case version。帮助者用过期version请求409需刷新；只有同版agreement的两条不同actor确认才能active。作者不能代替帮助者确认；重复确认按幂等键返回已执行结果，不重复加version。拒绝/过期worker与确认并发均锁同case/request，先提交者获胜，其他409，不能同时active和reopen。

## 3. 迁移方案（实施前审查，不自动执行）

M0：固化当前源码/构建/角色/schema基线及受保护备份；补现有接口契约回归，复核原URL仍可访问；不能复制旁边旧前端。
M1：增量表/外键/索引/明确角色授权，免费功能开关默认关闭；现有posts不被批量改成求助，不推断原作者同意公开。
M2：只启用免费question/reply路径，审核流程先通；再灰度free协作；旧App.vue按页面替换，保留路由重定向。迁移大表索引考虑CONCURRENTLY及事务边界，不把所有DDL放一事务。
M3：小范围真实参与者走完整闭环，若日志/隐私异常立即关新写入口。历史写入保留只读，不能“回滚代码”就DROP新表；backfill有游标、批量上限、断点与hash比对。
M4：新增worker与全局预算、完整备份恢复、混合容量门槛通过后才扩大邀请。部署只针对8771，代码/生成物/依赖闭包比对，不覆盖其他模块。
M5：支付独立门槛，确认主体/类目/提供方准入、费率、退款/争议/对账/税务；未满足时paid后端拒绝、前端不显示真实悬赏支付承诺。付费功能不能用“先收钱以后再补规则”灰度。

回退策略：feature flag停止新建/状态写入，保留参与者只读与必要纠纷通道；停worker前处理租约；代码使用expand/contract兼容新表，数据库只前滚修复，不删除用户数据。文件回退需保留两端manifest。正式8770切换不在当前授权内。

## 4. 对抗验收矩阵

| 类别 | 必测反例 | 通过证据 |
|---|---|---|
| 授权 | 匿名、本人、无关成员、落选者、选中者、审核员、support过期 | 私有case/文件零越权；审核员不能天然看私有协作 |
| 状态 | 自己申请自己、跨帖申请ID、双选、拒绝与确认并发、超时与确认并发 | 单有效case，原帖与case状态同事务一致 |
| 交付 | 跨case文件、待检/拒绝文件、验收旧delivery、验收后改约定 | 无效请求失败且无状态/事件副作用 |
| 幂等 | 提交成功丢响应、同键不同body、重复worker任务 | 不重复case/交付/通知；错误不泄露他人结果 |
| 审核 | 隐藏已采纳回复、撤回来源、恶意Markdown/外链 | 采纳/缓存/AI来源同步失效，无XSS/SSRF |
| 附件 | 超限、并发超配额、伪MIME、解压炸弹、失效票据、撤销参与关系 | 配额原子、scan fail-closed、下载即时授权 |
| 故障 | 事务后杀worker、供应商超时、PG断连/锁等待、磁盘满 | 无半完成状态、有限重试、有界排队与可恢复反馈 |
| 多用户 | A退出B登入、连接池复用、缓存复用、搜索私有材料 | 私有数据不串用户；列表/计数/通知均受限 |
| 性能 | 1000身份/300在线/60RPS持续30min，300冷连接，混合文件AI | 固定多轮报告延迟/错误/拒绝率/资源/真实内容；原1.5s门槛保留 |
| 大数据 | 100万post/1000万reply专用测试库，长列表、多热门帖 | explain buffers、索引命中和首/中/末页成本，不用生产造数 |
| 恢复 | 从实际备份恢复应用+PG权限+附件，损坏/缺失WAL拒绝 | 匿名不可见、双方能协作、hash一致，测得RPO/RTO |
| UX | 1440/1024/390、键盘、200%缩放、离线、429、409、空态 | 逐步截图/交互记录、无溢出、草稿不丢；不能只测空页面 |
| 商业 | 无人申请、协作中退出、范围扩大、争议、刷单 | 明确规则和处理人，不把AI评分当付款依据 |

分开报告“设计一致性已检查”“单测通过”“隔离环境链通过”“8771真实验收”“真实用户有效”五种证据，不相互替代。用户资料只经授权用于验收，不用旧成品冒充新交付。

## 5. 工程拆包与验收输出

### 5.1 首版取消、重选与争议处置决策

- 等待确认时作者可cancel-selection、帮助者可decline、系统可到期关闭旧case并重新开放request；其他申请not_selected不自动变selected，申请者可在request重新开放时主动重新激活自己的申请。实现PATCH /applications/{id}并使用expected_version，不以新申请规避UNIQUE。
- active/submitted提出termination_request后保持原状态，但pending期间不允许验收、再交付或提出修改；另一方确认则cancelled，拒绝/撤回/到期后才能继续，僵持可转disputed。发起者不可自己确认。dispute会使pending termination失效，处置按case版本进行。
- support的resume只回active，若争议前为submitted也必须重新提交一个明确交付，不能悄悄验收争议前版本。cancel后request cancelled；如需找新人由作者创建新的关联request，不复活旧协议。
- 第一版不做就地改约：双方若确需变更服务范围，先共同终止旧case并另建关联请求；历史成果与讨论不重写。数据库保留agreement revision是为未来扩展，不等于首版已有改约按钮。
- 首版终止确认/到期不隐式删除任何材料，既有合法成果只读访问遵从明确保留期限与授权；不支持保证即时撤销已下载副本。

补充接口：PATCH /applications/{id}（本人；approach/estimate/expected_version，仅未承接且request open）、POST /notifications/{id}/read（本人；request_id）、GET /me/privacy-requests（本人；分页）、POST /reports/{id}/appeals（原报告涉及方；理由及expected_version）、POST /support/access-requests（support申请指定case权限）、POST /support/access-requests/{id}/decisions（另一名有审批权管理者；grant/read|files|resolve/expiry/reason，禁止自批）。具体字段实现时进入OpenAPI，不以这些接口名证明已经运行。

机器可读设计清单见 COMMUNITY_DESIGN_CONTRACT.json；它只定义case状态和关键授权不变量，不是完整OpenAPI。validate_community_design.py检查引用与图的结构性质，不验证SQL锁、真实身份、支付或吞吐。

- A：现有认证/审核兼容＋问题/回复领域；B：申请/选择/双方协议＋并发不变量；C：私有协作/交付/通知；D：附件/队列/恢复；E：真实UX及混合容量；F：支付调研与独立评审。
- 每包有变更文件列表、迁移影响、权限矩阵、具体正常/异常命令及结果、回退方式。无关workspace与旧测试记录不覆盖。
- 当前文档完成不自动触发实施。下一可执行项为A前的现有权限/查询基线与最小迁移审查；视觉参考可以并行由用户挑选，但不擅自多agent委派。
- 不承诺空社区有实时专家；记录首次有效响应时间、解决比例、重复返工、用户复用、每单人工耗时和争议成本，评估平台价值而非发帖总量。
