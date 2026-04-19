# ProLift Coach

> AI 私人力量训练教练 — 基于 veADK Multi-Agent 架构，通过飞书机器人提供 24/7 个性化训练指导

---

## 目录

1. [产品定位](#1-产品定位)
2. [解决的核心痛点](#2-解决的核心痛点)
3. [业务场景与演化路径](#3-业务场景与演化路径)
4. [Agent 编排架构](#4-agent-编排架构)
5. [工具层：Tool / MCP / Skill](#5-工具层tool--mcp--skill)
6. [知识库：RAG 检索编排](#6-知识库rag-检索编排)
7. [记忆系统：Memory 设计与扩展](#7-记忆系统memory-设计与扩展)
8. [安全兜底：Callback 机制](#8-安全兜底callback-机制)
9. [当前形态与部署](#9-当前形态与部署)
10. [未来扩展方向](#10-未来扩展方向)

---

## 1. 产品定位

**ProLift Coach** 是面向中高级力量训练者的 AI 私人教练，覆盖训练计划制定、运动周期管理、数据诊断、营养指导四大场景。

**战略节奏：先深后广**

从中高级力量训练场景切入——这类用户方法论成熟、数据结构化（重量/组次/PR 都是数字）、能判断输出质量，是打磨 Agent 专业能力的最佳滩头。跑通后降维扩展到大众运动场景（层级下沉 → 项目扩展 → 场景延伸）。

**商业化路径：B 端分层**

| 层级 | 目标客户 | 形态 | 价值 |
|------|---------|------|------|
| 大 B | 手机厂商（OPPO/VIVO/荣耀/传音）| OS 级 SDK + API | 规模收入 |
| 小 B | 专业运动队、私教工作室 | SaaS 管理后台 | 专业背书 |
| 字节生态 | 抖音健身、飞书健康场景 | Skill 嵌入 | 内部试点 |
| 长尾 | 中小运动 App | 火山方舟 MaaS | 自助变现 |

---

## 2. 解决的核心痛点

> **宏观挑战**：力量训练的进阶是一个需要持续决策的过程——何时加重、何时减量、伤后如何调整、饮食如何配合——这些决策高度依赖个人历史数据与专业判断，但当前市场缺乏低成本、可持续的专业决策支持。

**具体拆解：**

- **知识门槛高**：周期化理论（LP/UP/DUP/Block）、动作技术、宏量营养配比需系统学习，自学路径长且易走弯路
- **进阶路径不清晰**：缺乏外部反馈，难以判断停滞是正常波动还是需要干预
- **执行反馈缺失**：训练偏差无人跟踪，积累的数据价值被浪费
- **受伤风险难预判**：疲劳累积和动作代偿的早期信号难以自我识别

---

## 3. 业务场景与演化路径

### 当前核心场景（Demo 阶段）

**场景 1 — 备赛倒计时管理**
运动员距比赛 12 周，按「体积 → 强度 → 峰值 → 减量」节奏逐周调整训练，同步匹配赛前体重管理。

**场景 2 — 每日训练决策**
早上起床不确定今天该练还是该休息——结合穿戴设备数据（睡眠/HRV）和主观疲劳感，给出「练 / 减量 / 休息」的明确判断。

**场景 3 — 瓶颈突破**
深蹲停滞 2 个月，诊断是训练量、强度、恢复还是技术问题，给出具体调整方案。

**场景 4 — 伤后复训**
肩袖受伤康复期，保护伤处前提下制定可执行的替代方案，跟踪康复进度。

### 演化路径

```
Phase 1（当下）    中高级力量训练者  ←  滩头验证方法论
      ↓
Phase 2（3-9月）   专业机构小 B + 字节生态试点
      ↓
Phase 3（9-24月）  手机厂商大 B OEM + 大众运动泛化
```

**C 端泛化三个维度：**
- 层级下沉：新手 / 入门 → 中高级
- 项目扩展：力量训练 → 耐力 / 球类 / 综合体能
- 场景延伸：训练规划 → 康复陪伴 → 中老年健康

---

## 4. Agent 编排架构

### 整体结构

```
用户（飞书消息）
       ↓
  Coach（Supervisor）
  ├── 意图识别 & 分发
  ├── 用户画像管理
  ├── 周期校验 & 每日推送
  └── 冲突仲裁
       ↓ 按意图路由
  ┌────┬────┬────┐
Planner  Diagnosis  Nutrition
训练规划  数据诊断    营养顾问
```

### 各 Agent 职责

**Coach（总教练 / Supervisor）**
- 入口 Agent，所有对话由此进入
- 意图分类后静默路由到专业子 Agent，用户无感知
- 管理训练周期（类型/开始日/天数/减量周策略），做科学性校验
- 每日推送三个触发词：训练前（出训练计划）、餐前（出饮食建议）、打卡（出综合日计划）
- 执行偏差记录 + 动态调整本周剩余计划
- 持有全部长期记忆工具（约 30 个 memory 函数）

**Planner（训练规划师）**
- 专注周期化方案：线性 / 波浪 / DUP / Block Periodization
- 支持专项：力量举（深蹲/卧推/硬拉竞赛化）、举重（抓举/挺举技术周期）、健体（分化 + 弱项补强）
- 出计划前必读 PR 历史（`get_personal_records`）和动作黑白名单（`get_exercise_preferences`）
- 每组训练附 %1RM 和 RPE 双重标注

**Diagnosis（数据诊断师）**
- 通过 MCP 协议获取穿戴设备数据（心率/睡眠/HRV）
- 疲劳信号三灯判断：🔴停练/就医 / 🟡减量 / 🟢按计划或加量
- 伤病结构化问诊（6 维度）+ 风险分级 + 可执行的训练替代方案
- 就医建议：先问城市/区县，再调用高德 API 搜索周边科室

**Nutrition（营养顾问）**
- 用 Mifflin-St Jeor 公式计算 TDEE，给出宏量目标（蛋白/碳水/脂肪克数）
- 女性月经相位适配（经期/卵泡期/黄体期饮食策略）
- 补剂循证分级（A/B/C 级），给建议前先查当前补剂清单避免重复
- 每日推送时给出当餐具体食材组合（含克数）

### 分发规则

| 用户意图 | 路由目标 |
|---------|---------|
| 训练计划 / 动作 / 周期 / 编排 | Planner |
| 身体状态 / 疲劳 / 穿戴数据 / 伤痛 | Diagnosis |
| 饮食 / 营养 / 补剂 / 体重 | Nutrition |
| 简单问题 / 闲聊 / 鼓励 | Coach 直接回答 |

---

## 5. 工具层：Tool / MCP / Skill

### 普通 Tool（Python 函数直接注册）

veADK 自动将函数签名和 docstring 注册为 Agent 可调用工具，Agent 根据描述自主决策何时调用。

| 工具 | 所属 Agent | 触发场景 |
|------|-----------|---------|
| `calculate_1rm` | Coach / Diagnosis / Planner | 用户报告多次数成绩，估算单次最大重量（Epley 公式） |
| `rpe_to_percentage` | Planner | 将主观用力程度（RPE 6-10）转换为 %1RM 区间 |
| `calculate_training_volume` | Planner | 计算单动作训练量（组×次×重量），判断强度区域 |
| `calculate_tdee` | Nutrition | 计算每日总能量消耗，生成宏量配比方案 |
| `calculate_sinclair` | Coach | 举重专项：计算 Sinclair Total 用于跨体重级别对比 |
| `amap_search_hospitals` | Diagnosis | 用户出现 🟡/🔴 伤病时，按城市+科室搜索周边医院 |
| `lark_send_text_message` | Coach | 主动推送（训练前/餐前/打卡提醒）发送飞书消息 |
| `search_training_knowledge` | Coach / Planner / Diagnosis / Nutrition | 专业问题触发 RAG 检索知识库 |

**调用机制**：Agent 在生成回复时，若判断需要数据支撑，LLM 自主产生 function call → veADK 执行工具 → 结果注入上下文 → 继续生成。整个过程对用户透明。

---

### MCP 工具（Model Context Protocol）

**为什么用 MCP？**
穿戴设备数据未来会对接真实 API（Apple HealthKit / Huawei Health Kit / Android Health Connect），如果直接 import Python 函数，更换数据源需要修改 Agent 代码。MCP 将数据源封装成独立服务，Agent 只与协议接口交互，数据源可独立替换。

**实现方式**

```
Diagnosis Agent
    └── McpToolset（veADK 内置）
            └── StdioServerParameters
                    └── 启动子进程：mcp_server/health_server.py
                            ├── get_health_data(data_type)
                            │     支持：heart_rate / sleep / hrv / daily_summary
                            └── get_training_log(user_id)
```

**激活时机**：`McpToolset` 在 Diagnosis Agent 构造时注册。Agent 运行时，当模型判断需要穿戴数据（用户问"今天适合练吗/我的恢复状态"等），自动通过 stdio 启动 MCP Server 子进程，发送 JSON-RPC 请求，获取数据后关闭子进程。

**当前状态**：`health_server.py` 返回 Mock 数据（随机心率/睡眠/HRV），接口已完整预留，生产环境只需替换数据源实现，Agent 侧代码不变。

---

### Skill（可插拔技能模块）

**机制**：Skill 是 `skills/` 目录下的子目录，每个目录包含 `SKILL.md`（frontmatter 描述 + 执行指令）。通过 `SkillToolset` 扫描加载，Agent 可动态发现并执行技能。

**当前 Skill：`strength-assessment`**

触发场景：用户问"评估一下我的力量水平"/"我现在算什么等级"

执行流程（SKILL.md 定义的 4 步清单）：
1. `collect_metrics` — 收集体重、性别、三大项成绩
2. `calculate_ratios` — 计算成绩/体重倍率
3. `determine_level` — 对照国际 Strength Level 标准判定各项等级
4. `output_report` — 输出综合评估报告（木桶原则取最低项）

**云端降级**：`google.adk.tools.skill_toolset` 在云端不可用时，`try/except` 自动降级，Skills 静默跳过，不影响主流程。Skill 的评估逻辑已内嵌在 Coach Prompt 中作为兜底。

**扩展方式**：在 `skills/` 目录下新建子目录 + `SKILL.md` 即可热插拔，无需修改任何 Agent 代码。

---

## 6. 知识库：RAG 检索编排

### 架构

```
12 篇专业 Markdown 文档
         ↓
   文档分块（Chunking）
   按 ## 标题一级切分
   超长块二次按字符切分（1500 chars, 150 重叠）
         ↓
   向量化（Embedding）
   sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2
   支持中文语义理解
         ↓
   ChromaDB 持久化存储（余弦相似度索引）
         ↓
   检索（Query）
   用户问题 → Embedding → Top-K×2 候选
         ↓
   Reranking
   向量相似度 + 领域关键词命中加分（上限 +0.15）
         ↓
   过滤（score ≥ 0.3）→ 返回 Top-3 片段
         ↓
   注入 Agent 上下文，生成带引用的专业回答
```

### 知识库文档（12 篇）

| 文件 | 内容 |
|------|------|
| 01_periodization.md | 周期化理论（线性/波浪/DUP/Block/Conjugate） |
| 02_squat_technique.md | 深蹲技术要领 |
| 03_bench_technique.md | 卧推技术要领 |
| 04_deadlift_technique.md | 硬拉技术要领 |
| 05_olympic_lifts.md | 抓举与挺举技术 |
| 06_injury_prevention.md | 伤病预防与康复 |
| 07_nutrition_fundamentals.md | 运动营养基础 |
| 08_supplement_evidence.md | 补剂循证 |
| 09_recovery_sleep.md | 恢复与睡眠 |
| 10_warmup_mobility.md | 热身与活动度 |
| 11_program_templates.md | 训练计划模板 |
| 12_womens_training.md | 女性训练特殊考虑 |

### 触发时机

以下类型问题 Agent 会主动调用 `search_training_knowledge`：
- 动作技术细节（"深蹲膝盖内扣怎么解决"）
- 周期化理论（"DUP 和 Block 有什么区别"）
- 营养原理（"训练后什么时候吃蛋白"）
- 补剂循证（"肌酸怎么吃最有效"）
- 伤病预防（"肩袖撞击综合征怎么预防"）

### 云端降级策略

云端 `requirements.txt` 不包含 `sentence-transformers`（会拉入 3GB+ PyTorch），RAG 模块初始化失败时自动降级为**关键词匹配**：

```python
try:
    from knowledge.rag import init_rag
    init_rag()
except Exception as e:
    logging.warning(f"RAG 模块未加载，跳过: {e}")
```

降级后 `search_training_knowledge` 仍可调用，改用 `in` 字符串匹配返回相关片段，召回质量下降但不影响链路。

**规划**：Phase 2 接入火山引擎向量记忆库（VikingDB），代码已预留迁移注释，接口签名不变。

---

## 7. 记忆系统：Memory 设计与扩展

### 两层记忆架构

```
对话层（短期记忆）          画像层（长期记忆）
─────────────────          ─────────────────
ShortTermMemory             JSON Profile 文件
veADK 内置                  memory/profiles/{user_id}.json
会话上下文裁剪               跨会话持久化（当前）
保留最近 15 轮对话            ↓（规划）
                            火山引擎 mem0
                            跨设备持久化 + 向量语义检索
```

### 短期记忆

**实现**：`ShortTermMemory(backend="local", after_load_memory_callback=trim_short_term_session)`

**裁剪策略**（`memory/short_term.py`）：
- 保留所有 system 事件（不裁剪）
- 非 system 事件保留最近 `PROLIFT_SHORT_TERM_TURNS`（默认 15）轮
- 可通过环境变量 `PROLIFT_SHORT_TERM_TURNS` 调整

**作用**：防止长对话导致 token 溢出，同时保持足够的上下文理解用户意图。

### 长期记忆

**存储格式**：`memory/profiles/{user_id}.json`，按 user_id 隔离，多用户天然并发安全。

**数据结构分层**：

```json
{
  "basic": { "height_cm": 175, "weight_kg": 75, "age": 28, "gender": "male" },
  "training": { "goal": "力量", "days_per_week": 4, "cycle_type": "增肌" },
  "training_cycle": { "type": "增肌", "start_date": "...", "weeks": 12 },
  "medical": { "injuries": [], "chronic_conditions": [] },
  "menstrual": { "last_period_start_date": "...", "cycle_length": 28 },
  "personal_records": [ { "exercise": "深蹲", "weight_kg": 120, "date": "..." } ],
  "body_metrics": [ { "date": "...", "weight_kg": 75.2, "body_fat_pct": 18 } ],
  "weekly_plan": { "week_of": "...", "sessions": [...] },
  "rehab_plan": { "target": "腰部", "exercises": [...] },
  "exercise_preferences": { "ban": ["史密斯机深蹲"], "prefer": ["暂停深蹲"] },
  "supplements": [ { "name": "肌酸", "status": "active", "dosage": "5g/天" } ]
}
```

**主要操作函数（约 30 个）**：

| 类别 | 函数 |
|------|------|
| 基础画像 | `get/update_user_profile` |
| 训练周期 | `record/get_training_cycle_status`, `archive_training_cycle`, `get_cycle_history` |
| 每日计划 | `save/get_daily_plan`, `list_recent_daily_plans` |
| 周计划 | `save/get_weekly_training_plan`, `adjust_weekly_training_plan` |
| PR 记录 | `record/get_personal_records` |
| 体测 | `record_body_metrics`, `get_body_metrics_trend` |
| 康复 | `save/get_rehab_plan`, `get_today_rehab_tasks` |
| 月经 | `record_menstrual_profile`, `get_menstrual_phase` |
| 偏好 | `record/get_exercise_preferences` |
| 补剂 | `record_supplement`, `get_supplements` |
| 饮食 | `record_meal`, `get_nutrition_adherence` |
| 作息 | `record/get_routine_preferences` |

### 扩展规划

**当前瓶颈**：JSON 文件存储在 FaaS 容器本地，容器重启后丢失，无法真正规模化。

**Phase 2 方案**：
```python
# 将 backend 切换为 mem0
short_term_memory = ShortTermMemory(
    backend="mem0",           # 火山引擎 mem0 持久化
    user_id=user_id,
    vector_store="vikingdb",  # 向量语义检索用户历史
)
```

接入 mem0 后：用户画像跨设备持久化（手机/手表/飞书同一份画像）、向量检索历史训练记录（"最近类似的训练安排"语义召回）、多用户规模化无上限。

---

## 8. 安全兜底：Callback 机制

veADK 支持 4 类 Agent 级 Callback，挂载在 Agent 构造函数上，在执行流程的关键节点插入自定义逻辑。**返回 `None` = 放行；返回值 = 拦截或替换原始结果。**

**设计原则：Callback 是观察者与拦截器，永远不能比它保护的业务更脆。** 所有 4 个 Callback 均包裹 `try/except`，自身出错时静默降级放行，不阻断主流程。

```
用户输入
    ↓
before_model_callback    ← 拦截点 1：敏感词过滤 / 熔断工具短路
    ↓
LLM 调用
    ↓
after_model_callback     ← 拦截点 2：空响应兜底 / 免责声明追加
    ↓
before_tool_callback     ← 拦截点 3：参数校验 / 熔断跳过
    ↓
工具执行
    ↓
after_tool_callback      ← 拦截点 4：失败计数 / 熔断触发 / 健康告警
    ↓
最终回复
```

---

### before_model_callback — 模型调用前

**功能 1：禁止话题拦截**

维护禁止关键词表，检测到后**直接短路模型调用**（返回 `LlmResponse`），不消耗任何 token：

```python
BLOCKED_TOPICS = [
    "类固醇", "合成代谢", "睾酮注射", "EPO", "兴奋剂", "禁药",
    "anabolic steroids", "testosterone injection", "SARMs", "生长激素注射",
]
```

拦截后返回固定安全提示，记录 `_stats["blocked_requests"]`，写入 WARNING 日志。

**功能 2：输入量统计**

遍历 `llm_request.contents` 累加字符数到 `_stats["total_input_chars"]`，用于成本监控。

**降级**：回调内部出现任何异常，catch 后静默放行，不影响模型调用。

---

### after_model_callback — 模型返回后

**功能 1：空响应兜底**

模型返回空内容（网络抖动 / 上下文截断）时，**不透传空消息**，直接替换为固定兜底回复：

```
"抱歉，我刚才处理出了点问题。请重新描述你的问题，我来帮你！"
```

**功能 2：医疗内容免责声明自动追加**

检测关键词：`处方 / 诊断 / 用药 / 手术 / 注射 / 输液`

若输出包含医疗相关词且尚未有免责声明，**修改并返回新的 `LlmResponse`**，在末尾追加：

```
> ⚕️ 以上内容仅供参考，不构成医疗建议。如有健康问题请咨询专业医疗人员。
```

**功能 3：输出量统计**

累加 `_stats["total_output_chars"]`，结合输入量可估算 token 费用。

**降级**：回调自身出错时静默放行。

---

### before_tool_callback — 工具调用前

**功能 1：熔断检查（Circuit Breaker）**

在工具实际执行前检查是否已熔断。若该工具被标记为熔断状态，**直接跳过调用**，返回预设降级静态回复，不产生任何外部请求：

```python
# 熔断后直接返回给模型的行动指引（部分）
"get_health_data"  → "请直接询问用户：静息心率、睡眠时长、主观疲劳感..."
"calculate_tdee"   → "请用 Mifflin-St Jeor 公式口头估算，并告知这是估算值..."
"calculate_1rm"    → "请用 Epley 公式口头估算：1RM ≈ 重量 × (1 + 次数/30)..."
```

模型读到 `fallback_action` 字段后知道该怎么做，**不会因工具失败而幻觉或卡死**。

**功能 2：参数安全校验**（防止异常值导致计算错误或模型幻觉）

`calculate_tdee` 调用时校验：
- 体重：20-300 kg，越界直接返回错误 dict（短路工具执行）；> 300 自动追加"是否英磅？"提示
- 身高：100-250 cm
- 年龄：10-100 岁

`calculate_1rm` 调用时校验：
- 训练重量 ≤ 500 kg
- 次数 ≤ 30（超出范围 1RM 估算误差过大）

**降级**：回调自身出错时静默放行。

---

### after_tool_callback — 工具调用后

**功能 1：失败计数 + 熔断触发**

每次工具返回 `{"error": ...}` 时，`_tool_fail_count[tool_name]` 自增：

```
失败 1-2 次 → 记录 WARNING，注入 fallback_action 指引模型降级
失败 ≥ 3 次 → 触发熔断，加入 _circuit_open，后续调用全部跳过
```

工具**成功一次后自动恢复**：`_tool_fail_count` 清零，`_circuit_open` 移除，熔断关闭。

**功能 2：错误结果增强**

工具失败时，在返回结果中注入 `fallback_action` 字段：

```python
return {**result, "fallback_action": "请根据已有信息继续提供建议..."}
```

模型收到带 `fallback_action` 的结果，能主动降级而不是盲目重试或编造数据。

**功能 3：健康数据异常自动告警**

当 `get_health_data` 返回后，自动检测三项关键指标：

| 指标 | 阈值 | 告警级别 |
|------|------|------|
| 静息心率 | > 80 bpm | 🔴 心率偏高，可能过度训练 |
| HRV | < 20 ms | 🔴 HRV 过低，建议安排休息日 |
| 睡眠时长 | < 6 小时 | 🟡 睡眠不足，建议今日降量 |

告警信息打印到终端 + 写入 WARNING 日志，Agent 后续回复中可引用预警结论。

**降级**：回调自身出错时静默放行。

---

### 降级链路总览

```
工具调用失败
    ↓ after_tool: fail_count +1, 注入 fallback_action
    ↓ 连续 ≥3 次
熔断触发(_circuit_open)
    ↓ before_tool: 检测到熔断，跳过调用
    ↓ 返回静态降级回复（直接给模型的行动指引）
模型读取 fallback_action
    ↓ 转为向用户询问 / 口头估算
对话继续（无感知降级）
    ↓ 工具恢复正常（下次成功）
熔断自动关闭，恢复正常调用链路
```

### 统计数据

全局 `_stats` 字典实时追踪运行状态，可通过 `get_callback_stats()` 查询：

```python
{
    "model_calls": 15,
    "tool_calls": 42,
    "blocked_requests": 1,
    "total_input_chars": 38420,
    "total_output_chars": 12300,
    "tool_errors": 2,
    "uptime_seconds": 1823.4
}
```

---

## 9. 当前形态与部署

### Phase 1（当前已上线）

```
用户（飞书 App）
      ↓  飞书 WebSocket 长连接（lark-oapi）
main.py（后台线程监听）
      ↓
veADK Runner
      ↓
Coach Agent → Sub-Agents
      ↓
send_feishu_message（回复用户）
```

**飞书接入方式**：WebSocket 长连接（`lark.ws.Client`），无需公网 IP，无需 Webhook URL，Runtime 主动连接飞书服务器，突破 API Gateway 鉴权限制。

**云端部署**：
- 平台：Volcengine AgentKit Runtime（FaaS 容器）
- 构建：Docker 镜像 → 火山引擎容器镜像仓库 → CI/CD Pipeline 自动部署
- Endpoint：`https://sd7gi5gqkkl4c4a36ldkg.apigateway-cn-beijing.volceapi.com`
- 启动：`agentkit launch`（约 3 分钟完成构建 + 部署）

**环境变量（agentkit.yaml）**：

```yaml
MODEL_AGENT_NAME: deepseek-chat
MODEL_AGENT_API_BASE: https://api.deepseek.com/v1/
MODEL_AGENT_PROVIDER: openai
OTEL_METRICS_EXPORTER: none   # 禁用 OTLP 防启动崩溃
OTEL_TRACES_EXPORTER: none
```

### Phase 2（3-9 个月）

- 小程序 + SaaS 教练管理后台
- 接入 mem0 + 火山引擎向量记忆库
- MCP 对接真实穿戴设备数据（HealthKit / Health Connect）
- 主动推送：训练前 / 餐前自动触达（基于 `record_routine_preferences` 记录的作息时间）

### Phase 3（9-24 个月）端侧部署

**目标**：OS 级 SDK，嵌入手机厂商自有 AI 助手。

**端云协同架构**：

```
智能设备（手表/手环/手机传感器）
          ↓ 实时采集
端侧轻量模型（Tiny LLM）
  - 本地做即时疲劳判断（心率/HRV）
  - 隐私敏感数据不上云
          ↓ 只传聚合结果
云端 ProLift Agent
  - 复杂推理：周期规划、跨会话画像分析
  - 更新用户长期记忆（mem0）
          ↓
推送结果回端侧
  - 手表卡片 / 震动提醒
  - 耳机语音陪练（多模态）
```

**数据合规**：原始健康数据留在厂商云，Agent 只接收聚合指标，符合隐私计算方向。

---

## 10. 未来扩展方向

### 能力扩展

| 方向 | 描述 | 优先级 |
|------|------|--------|
| 语音陪练 | 训练中实时语音指导（耳机场景），无需看手机 | Phase 3 |
| 动作视觉识别 | 手机摄像头分析深蹲/硬拉姿态，给出实时纠正 | Phase 3 |
| 主动推送升级 | 基于穿戴数据主动触达（"你昨晚睡眠只有 5.5 小时，建议今天减量"）| Phase 2 |
| 社交对战 | 好友间 PR 对比、训练打卡挑战 | Phase 3+ |

### 架构扩展

| 方向 | 描述 |
|------|------|
| A2A 协议 | 作为 MCP Server 被其他 Agent 调用；调用运动医学专科 Agent 做康复判断 |
| 专业模型微调 | 基于千万级用户训练数据微调力量训练领域小模型，提升方案精准度 |
| 联邦学习 | 跨用户训练数据隐私计算，提炼训练方法论而不暴露个人数据 |
| 多租户 SaaS | 手机厂商各自的用户数据隔离，单 Agent 底座支持多品牌定制层 |

### 项目扩展

```
ProLift Coach（力量训练，当前）
        ↓ 同一底座，不同 Skill + Prompt
ProRun Coach（跑步 / 马拉松备赛）
ProSwim Coach（游泳）
ProFit Coach（综合体能 / CrossFit）
ProRecovery（运动康复专项）
```

---

## 快速开始

### 本地运行

```bash
cd simple-agent
pip install -r requirements.txt
python main.py
```

### 云端部署

```bash
cd simple-agent
agentkit launch
```

### 测试接口

```bash
# 通过 agentkit CLI 发送测试消息
agentkit invoke "你好" --headers '{"user_id":"test_user"}'

# 测试首次建档流程
agentkit invoke "我想开始系统训练" --headers '{"user_id":"new_user_001"}'
```

---

## 目录结构

```
simple-agent/
├── main.py                    # 部署入口（飞书 WS + AgentKit HTTP）
├── agentkit.yaml              # 部署配置（模型/Runtime/镜像）
├── Dockerfile                 # 容器构建
├── requirements.txt           # 云端最小依赖
├── agents/
│   ├── coach.py               # Supervisor Agent（总教练）
│   ├── planner.py             # 训练规划师
│   ├── diagnosis.py           # 数据诊断师（含 MCP 客户端）
│   └── nutrition.py           # 营养顾问
├── tools/
│   ├── calculators.py         # 1RM / TDEE / Sinclair 等计算工具
│   └── integrations.py        # 高德医院搜索 / 飞书消息发送
├── mcp_server/
│   └── health_server.py       # MCP Server（穿戴设备数据接口）
├── memory/
│   ├── long_term.py           # 长期记忆（用户画像 JSON CRUD）
│   ├── short_term.py          # 短期记忆裁剪（保留最近 15 轮）
│   └── profiles/              # 用户画像文件（.gitignore）
├── knowledge/
│   ├── rag.py                 # RAG 检索引擎（ChromaDB + Rerank）
│   └── training_docs/         # 12 篇专业训练文档
├── callbacks/
│   └── safety.py              # 4 类 Callback（安全/审查/日志/告警）
└── skills/
    └── strength-assessment/
        └── SKILL.md           # 力量水平评估技能
```

---

*ProLift Coach · Built with veADK · Deployed on Volcengine AgentKit Runtime*
