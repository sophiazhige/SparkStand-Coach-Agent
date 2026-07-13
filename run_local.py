"""本地演示启动器（给面试演示用）

在 main.py 之上做两件事，不改动 main.py：
1. 显式加载 .env + 挂 CORS，让浏览器前端能直接调用 /invoke
2. 加一层「意图路由」，把请求真正分发给对应子教练（planner / diagnosis / nutrition）
   —— 因为当前 DeepSeek 模型对 ADK 的 transfer_to_agent 自转交不稳定（只口头说"转交"
   却不真正调用），所以用确定性路由保证子教练真的接管，演示可复现、日志可验证。
   含糊/打招呼/力量等级评估等仍交给总教练 coach。

接口（前端无需改 URL）：
    POST /invoke   body: {"prompt": "..."}
    返回: {"agent": "diagnosis", "label": "诊断师已接管分析", "reply": "..."}
"""

import os
import logging

from dotenv import load_dotenv

_ENV_PATH = os.path.join(os.path.dirname(__file__), "..", ".env")
load_dotenv(_ENV_PATH)

import uvicorn
from starlette.middleware.cors import CORSMiddleware
from veadk import Runner

# 复用 main.py 里已经装好的总教练 / 记忆 / 路由（main 在 import 时已创建好一切）
from main import app, coach, short_term_memory, runner as coach_runner

logger = logging.getLogger("prolift.router")
logging.basicConfig(level=logging.INFO)

# ========== 子教练 Runner（复用 coach 内部已创建的子 Agent，避免重复起 MCP 子进程） ==========
_subs = {a.name: a for a in coach.sub_agents}  # planner / diagnosis / nutrition

# ---- 诊断师修复：穿戴数据原走 MCP 子进程（health_server.py），在"单独 Runner 直接驱动子 Agent"
#      这种用法下 stdio 子进程不会被正确拉起，导致 get_health_data 注册不上、模型按指令硬调 → 报错。
#      本地演示直接把同一份 mock 工具（health_server 里的纯函数）挂到诊断师身上，保证它可靠接管。
#      —— 生产/真正走 transfer 时仍用 MCP，这里只为本地确定性路由打补丁。
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset
from mcp_server.health_server import get_health_data, get_training_log

_diag = _subs["diagnosis"]
_diag.tools[:] = [t for t in _diag.tools if not isinstance(t, McpToolset)] + [get_health_data, get_training_log]


def _make_runner(agent):
    return Runner(agent=agent, short_term_memory=short_term_memory, app_name="prolift_coach")


RUNNERS = {
    "coach": coach_runner,
    "planner": _make_runner(_subs["planner"]),
    "diagnosis": _make_runner(_subs["diagnosis"]),
    "nutrition": _make_runner(_subs["nutrition"]),
}

LABELS = {
    "coach": "总教练",
    "planner": "规划师已接管",
    "diagnosis": "诊断师已接管分析",
    "nutrition": "营养顾问已接管",
}

# ========== 意图路由（确定性关键词分发；含糊则回落给总教练） ==========
# 诊断优先（安全相关：疲劳/伤痛/是否该练/瓶颈停滞）
_DIAG = ["疼", "痛", "拉伤", "酸痛", "疲劳", "恢复", "睡眠", "hrv", "心率", "该不该练",
         "要不要练", "要不要休息", "过度训练", "膝", "肩", "腰", "不舒服", "受伤",
         "卡住", "卡在", "瓶颈", "停滞", "状态", "减量", "该休息"]
_NUTRI = ["吃", "饮食", "营养", "蛋白", "碳水", "脂肪", "热量", "卡路里", "大卡", "kcal",
          "补剂", "肌酸", "咖啡因", "蛋白粉", "餐", "加餐", "喝", "宏量", "tdee",
          "减重", "增重", "体重管理"]
_PLAN = ["计划", "怎么练", "练什么", "训练安排", "组数", "次数", "周期", "编排", "排课",
         "深蹲日", "卧推日", "硬拉日", "动作", "方案", "加重", "rpe", "减量周", "周计划",
         "上强度", "冲重量", "怎么排", "几组", "几次", "训练"]


def classify(text: str) -> str:
    t = (text or "").lower()
    hit = lambda ws: any(w in t for w in ws)
    if hit(_DIAG):
        return "diagnosis"
    if hit(_NUTRI):
        return "nutrition"
    if hit(_PLAN):
        return "planner"
    return "coach"


# ========== CORS ==========
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)


# ========== 「聊天即控制器」：从用户消息抽取结构化动作（StepFun function-calling） ==========
import asyncio
import json as _json
import requests

_SF_KEY = os.environ.get("MODEL_AGENT_API_KEY", "")
_SF_BASE = os.environ.get("MODEL_AGENT_API_BASE", "https://api.stepfun.com/v1/").rstrip("/")
_SF_MODEL = os.environ.get("MODEL_AGENT_NAME", "step-3.7-flash")

ACTION_TOOLS = [
    {"type": "function", "function": {"name": "create_meet", "description": "用户提到未来要参加某个比赛/赛事时调用，创建参赛卡片", "parameters": {"type": "object", "properties": {"name": {"type": "string", "description": "赛事名称"}, "date": {"type": "string", "description": "比赛日期 YYYY-MM-DD"}, "place": {"type": "string", "description": "地点，可空"}}, "required": ["name", "date"]}}},
    {"type": "function", "function": {"name": "log_food", "description": "用户说自己吃了/喝了什么时调用，记录并估算热量", "parameters": {"type": "object", "properties": {"name": {"type": "string", "description": "食物描述，如 午餐·鸡胸150g+米饭"}, "kcal": {"type": "integer", "description": "你估算的热量(千卡)"}}, "required": ["name", "kcal"]}}},
    {"type": "function", "function": {"name": "add_pr", "description": "用户报告某动作新的最好成绩/PR时调用", "parameters": {"type": "object", "properties": {"lift": {"type": "string"}, "weight": {"type": "number"}}, "required": ["lift", "weight"]}}},
    {"type": "function", "function": {"name": "add_exercise", "description": "用户想给今天训练加某个动作时调用", "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}},
    {"type": "function", "function": {"name": "update_bodyweight", "description": "用户报告当前体重时调用", "parameters": {"type": "object", "properties": {"kg": {"type": "number"}}, "required": ["kg"]}}},
    {"type": "function", "function": {"name": "add_supplement", "description": "用户说开始吃某个补剂时调用", "parameters": {"type": "object", "properties": {"name": {"type": "string"}, "dose": {"type": "string"}, "evidence": {"type": "string", "description": "你对该补剂在用户力量训练场景下的循证等级：A级证据/B级/证据有限/不推荐"}}, "required": ["name"]}}},
    {"type": "function", "function": {"name": "evaluate_supplement", "description": "用户让你评估/评价某个补剂是否值得吃时调用，给出循证等级", "parameters": {"type": "object", "properties": {"name": {"type": "string", "description": "补剂名称"}, "evidence": {"type": "string", "description": "循证等级：A级证据/B级/证据有限/不推荐"}}, "required": ["name", "evidence"]}}},
    {"type": "function", "function": {"name": "set_today_workout", "description": "当用户同意/采纳【教练上一条回复】里的训练计划时调用，把该计划写进今日训练", "parameters": {"type": "object", "properties": {"title": {"type": "string", "description": "训练日名称，如 深蹲日"}, "exercises": {"type": "array", "items": {"type": "object", "properties": {"name": {"type": "string"}, "sets": {"type": "integer"}, "reps": {"type": "integer"}, "weight": {"type": "number"}, "rpe": {"type": "number"}}, "required": ["name"]}}}, "required": ["exercises"]}}},
    {"type": "function", "function": {"name": "set_1rm", "description": "用户让你算最大力量/1RM，或给出某动作的实测重量×次数时调用", "parameters": {"type": "object", "properties": {"weight": {"type": "number"}, "reps": {"type": "integer"}}, "required": ["weight", "reps"]}}},
    {"type": "function", "function": {"name": "set_sinclair", "description": "用户让你算辛克莱尔分数，或给出体重/抓举/挺举成绩时调用", "parameters": {"type": "object", "properties": {"bodyweight": {"type": "number"}, "snatch": {"type": "number"}, "cleanjerk": {"type": "number"}}, "required": ["bodyweight"]}}},
]

_EXTRACT_SYS = (
    "你是 ProLift 力量训练 App 的动作抽取器。今天是 2026-06-10。"
    "根据用户消息判断是否要调用工具更新 App：提到未来比赛→create_meet；说吃喝了什么→log_food(并估算热量)；"
    "报告新最好成绩/PR→add_pr；想加训练动作→add_exercise；报告体重→update_bodyweight；开始吃补剂→add_supplement；"
    "让你评估/评价某些补剂→对每个补剂调用 evaluate_supplement 给循证等级；"
    "用户同意/采纳【教练上一条回复】里的训练计划→set_today_workout（从教练上一条提取动作、组次、重量）；"
    "让你算最大力量/1RM 或给出某动作实测重量×次数→set_1rm；让你算辛克莱尔或给出体重/抓举/挺举→set_sinclair。"
    "只在用户明确表达时调用，纯聊天/提问不要调用。日期一律转成 YYYY-MM-DD。可同时调用多个。"
)


def extract_actions(prompt: str, context: str = "") -> list:
    user_content = prompt if not context else f"【教练上一条回复】:\n{context[:1500]}\n\n【用户最新消息】:\n{prompt}"
    try:
        r = requests.post(
            f"{_SF_BASE}/chat/completions",
            headers={"Authorization": f"Bearer {_SF_KEY}", "Content-Type": "application/json"},
            json={"model": _SF_MODEL, "messages": [{"role": "system", "content": _EXTRACT_SYS}, {"role": "user", "content": user_content}], "tools": ACTION_TOOLS, "tool_choice": "auto", "max_tokens": 900},
            timeout=90,
        )
        msg = r.json()["choices"][0]["message"]
        out = []
        for c in (msg.get("tool_calls") or []):
            try:
                out.append({"name": c["function"]["name"], "args": _json.loads(c["function"]["arguments"])})
            except Exception:
                pass
        return out
    except Exception as e:
        logger.error(f"[extract] failed: {e}")
        return []


# ========== 覆盖入口：意图路由（回复）+ 动作抽取（控制 App），二者并行 ==========
async def routed_run(payload: dict, headers: dict) -> dict:
    prompt = payload.get("prompt", "")
    user_id = headers.get("user_id", "demo_user")
    session_id = headers.get("session_id", f"session_{user_id}")

    target = classify(prompt)
    logger.info(f"[router] 意图→{target} | {prompt[:50]}")

    context = payload.get("context", "")
    resp, actions = await asyncio.gather(
        RUNNERS[target].run(messages=prompt, user_id=user_id, session_id=session_id),
        asyncio.to_thread(extract_actions, prompt, context),
        return_exceptions=True,
    )
    if isinstance(actions, Exception):
        logger.error(f"[extract] {actions}")
        actions = []
    if isinstance(resp, Exception):
        logger.error(f"[reply] {resp}")
        reply = "（教练已根据你的消息更新了 App，详见上方提示）" if actions else "抱歉，刚才出了点问题，请再说一次。"
    else:
        reply = str(resp)
    if actions:
        logger.info(f"[router] actions={[a['name'] for a in actions]}")
    return {"agent": target, "label": LABELS[target], "reply": reply, "actions": actions}


# ========== 流式回复端点（SSE）：教练回复逐字返回 ==========
from starlette.responses import StreamingResponse as _StreamingResponse

_PERSONA = {
    "coach": "你是 ProLift 总教练，拥有 10 年经验的力量训练教练、前奥林匹克举重运动员。今天是 2026-06-10。回答简洁(3-6 行)、专业、可执行。用自然语言，绝对不要用 markdown 的 # 号标题，需要小标题时直接用「」或加粗文字。",
    "planner": "你是 ProLift 训练规划师，精通周期化(线性/波浪/DUP/Block)与力量举、举重专项编排。今天是 2026-06-10。简洁专业，给出可执行的组数×次数×重量，标注 %1RM/RPE。绝对不要用 # 号标题。",
    "diagnosis": "你是 ProLift 诊断师，负责疲劳/恢复/穿戴数据/伤病评估，判断今天该练/减量/休息。今天是 2026-06-10。安全第一，简洁。绝对不要用 # 号标题。",
    "nutrition": "你是 ProLift 营养顾问，负责宏量营养、补剂循证、体重管理、赛前减重。今天是 2026-06-10。简洁、循证、可执行。绝对不要用 # 号标题。",
}


def _sse(obj) -> str:
    return f"data: {_json.dumps(obj, ensure_ascii=False)}\n\n"


def stream_gen(prompt: str, context: str, target: str):
    yield _sse({"type": "meta", "agent": target, "label": LABELS[target]})
    msgs = [{"role": "system", "content": _PERSONA.get(target, _PERSONA["coach"])}]
    if context:
        msgs.append({"role": "assistant", "content": context[:1500]})
    msgs.append({"role": "user", "content": prompt})
    try:
        r = requests.post(
            f"{_SF_BASE}/chat/completions",
            headers={"Authorization": f"Bearer {_SF_KEY}", "Content-Type": "application/json"},
            json={"model": _SF_MODEL, "messages": msgs, "stream": True, "max_tokens": 1500},
            stream=True, timeout=120,
        )
        for line in r.iter_lines():
            if not line:
                continue
            s = line.decode("utf-8", "ignore")
            if not s.startswith("data: "):
                continue
            data = s[6:]
            if data.strip() == "[DONE]":
                break
            try:
                delta = _json.loads(data)["choices"][0]["delta"]
                chunk = delta.get("content") or ""
                if chunk:
                    yield _sse({"type": "delta", "text": chunk})
            except Exception:
                continue
    except Exception as e:
        logger.error(f"[stream] {e}")
        yield _sse({"type": "delta", "text": "（连接异常，请确认后端与模型可用）"})
    # 回复结束后再抽取并下发动作
    actions = extract_actions(prompt, context)
    yield _sse({"type": "done", "actions": actions})


async def invoke_stream_handler(request):
    payload = await request.json()
    prompt = payload.get("prompt", "")
    context = payload.get("context", "")
    target = classify(prompt)
    logger.info(f"[stream] 意图→{target} | {prompt[:40]}")
    return _StreamingResponse(stream_gen(prompt, context, target), media_type="text/event-stream")


app.add_route("/invoke_stream", invoke_stream_handler, methods=["POST"])


# ========== 记忆写入端点：前端把 PR / 训练完成写进 veADK 长期记忆 ==========
from starlette.responses import JSONResponse as _JSONResponse
from memory.long_term import record_personal_record, record_training_adherence


async def record_handler(request):
    try:
        body = await request.json()
    except Exception:
        return _JSONResponse({"ok": False, "error": "bad json"}, status_code=400)
    kind = body.get("kind")
    user_id = body.get("user_id") or request.headers.get("user_id", "demo_user")
    try:
        if kind == "pr":
            record_personal_record(
                user_id=user_id,
                exercise=body.get("lift", ""),
                weight_kg=float(body.get("weight", 0) or 0),
                reps=int(body.get("reps", 1) or 1),
                date=body.get("date", ""),
            )
        elif kind == "workout":
            record_training_adherence(
                user_id=user_id,
                date=body.get("date", ""),
                action="done",
                notes=body.get("title", ""),
                actual_json=_json.dumps(body.get("exercises", []), ensure_ascii=False),
            )
        else:
            return _JSONResponse({"ok": False, "error": "unknown kind"}, status_code=400)
        logger.info(f"[record] {kind} → 长期记忆 ok | {body.get('lift') or body.get('title')}")
        return _JSONResponse({"ok": True, "kind": kind})
    except Exception as e:
        logger.error(f"[record] {e}")
        return _JSONResponse({"ok": False, "error": str(e)}, status_code=500)


app.add_route("/record", record_handler, methods=["POST"])


app.entrypoint(routed_run)  # 覆盖 main.py 注册的入口


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
