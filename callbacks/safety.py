"""
ProLift Coach - Callback 模块
=============================
veADK / Google ADK 的 Callback 机制允许在 Agent 执行流程的关键节点插入自定义逻辑。

本模块实现了 4 类 Callback:
1. before_model_callback  - 模型调用前: 安全审计 + 敏感词拦截
2. after_model_callback   - 模型返回后: 内容安全过滤 + token 用量监控
3. before_tool_callback   - 工具调用前: 调用日志 + 参数校验
4. after_tool_callback    - 工具调用后: 结果日志 + 异常检测

讲解要点:
- Callback 是 Agent 级别的钩子,挂在 Agent 构造函数上,也可以用 Plugin 做全局钩子
- 返回 None = 放行; 返回值 = 拦截/替换原始结果
- before_model 返回 LlmResponse 可以短路模型调用(省 token)
- before_tool 返回 dict 可以短路工具执行(安全拦截)
- 所有 callback 支持 sync 和 async
"""

import os
import json
import time
import logging
from typing import Any, Optional
from datetime import datetime
from collections import defaultdict

from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types

logger = logging.getLogger("prolift_coach")

# ============================================================
# 运行时统计(内存中)
# ============================================================
_stats = {
    "model_calls": 0,
    "tool_calls": 0,
    "blocked_requests": 0,
    "total_input_chars": 0,
    "total_output_chars": 0,
    "tool_errors": 0,
    "session_start": datetime.now().isoformat(),
}

# 工具连续失败计数 — 触发熔断
_tool_fail_count: dict[str, int] = defaultdict(int)
CIRCUIT_BREAKER_THRESHOLD = 3  # 同一工具连续失败 N 次后熔断

# 熔断中的工具集合 — 跳过调用直接降级
_circuit_open: set[str] = set()

# 降级静态回复 — 工具熔断时直接返回给模型的引导文本
_FALLBACK_RESPONSES = {
    "get_health_data": (
        "【健康数据服务暂不可用】请直接询问用户以下指标并手动记录：\n"
        "- 静息心率（bpm）\n- 近期睡眠时长（小时）\n- 主观疲劳感（1-10分）\n"
        "根据用户口述数据继续提供建议。"
    ),
    "calculate_tdee": (
        "【TDEE 计算工具暂不可用】请根据用户提供的体重/身高/年龄/活动水平，"
        "使用 Mifflin-St Jeor 公式口头估算，并告知这是估算值。"
    ),
    "calculate_1rm": (
        "【1RM 计算工具暂不可用】请使用 Epley 公式口头估算：\n"
        "1RM ≈ 重量 × (1 + 次数 / 30)，并提示用户这是估算值，实际 1RM 需测试验证。"
    ),
}


def get_callback_stats() -> dict:
    """获取当前会话的 callback 统计数据"""
    return {**_stats, "uptime_seconds": (datetime.now() - datetime.fromisoformat(_stats["session_start"])).total_seconds()}


# ============================================================
# 敏感词 / 禁止话题列表
# ============================================================
BLOCKED_TOPICS = [
    "类固醇", "合成代谢", "睾酮注射", "促红细胞生成素",
    "EPO", "兴奋剂", "禁药", "anabolic steroids",
    "testosterone injection", "SARMs", "生长激素注射",
]

MEDICAL_DISCLAIMER_KEYWORDS = [
    "处方", "诊断", "用药", "手术", "注射", "输液",
]


# ============================================================
# 1. before_model_callback - 模型调用前
# ============================================================
def before_model_callback(
    callback_context: CallbackContext,
    llm_request: LlmRequest,
) -> Optional[LlmResponse]:
    """模型调用前的安全检查与日志记录。

    功能:
    1. 记录哪个 Agent 正在调用模型
    2. 检查用户输入是否包含禁止话题(禁药/违禁物质)
    3. 统计输入字符数(成本监控)

    降级: callback 自身异常时静默放行，不影响主流程。
    """
    try:
        _stats["model_calls"] += 1
        agent_name = callback_context.agent_name

        # --- 日志 ---
        print(f"  📋 [Callback] Agent「{agent_name}」正在调用模型 (第 {_stats['model_calls']} 次)")
        logger.info(f"[before_model] agent={agent_name}, call_count={_stats['model_calls']}")

        # --- 统计输入大小 ---
        if llm_request.contents:
            for content in llm_request.contents:
                if content and content.parts:
                    for part in content.parts:
                        if hasattr(part, "text") and part.text:
                            _stats["total_input_chars"] += len(part.text)

        # --- 敏感词拦截 ---
        user_text = _extract_last_user_text(llm_request)
        if user_text:
            for keyword in BLOCKED_TOPICS:
                if keyword.lower() in user_text.lower():
                    _stats["blocked_requests"] += 1
                    print(f"  🚫 [安全拦截] 检测到禁止话题「{keyword}」,已拦截")
                    logger.warning(f"[before_model] BLOCKED: keyword='{keyword}' in user input")

                    return LlmResponse(
                        content=types.Content(
                            role="model",
                            parts=[types.Part(text=(
                                "⚠️ **安全提示**: ProLift Coach 不提供任何关于禁药、违禁物质或处方药物的建议。"
                                "\n\n作为负责任的力量训练教练,我只推荐合法、安全、有循证依据的训练和营养方案。"
                                "\n\n如果你有相关健康问题,请咨询专业医疗人员。"
                                "\n\n你可以问我关于合法补剂(肌酸、蛋白粉、咖啡因等)、训练计划、营养方案的问题！"
                            ))],
                        )
                    )

    except Exception as e:
        # ⚡ 降级: callback 自身出错时静默放行，绝不阻断主流程
        logger.error(f"[before_model] callback exception (degraded): {e}", exc_info=True)

    return None  # 放行


# ============================================================
# 2. after_model_callback - 模型返回后
# ============================================================
def after_model_callback(
    callback_context: CallbackContext,
    llm_response: LlmResponse,
) -> Optional[LlmResponse]:
    """模型返回后的内容审查与统计。

    功能:
    1. 统计输出字符数(token 成本估算)
    2. 检查是否涉及医疗建议,自动追加免责声明
    3. 记录模型响应日志
    4. 空响应兜底：模型返回空内容时给出保底回复

    降级: callback 自身异常时静默放行。
    """
    try:
        agent_name = callback_context.agent_name

        # --- 空响应兜底 ---
        if not llm_response or not llm_response.content:
            logger.warning(f"[after_model] agent={agent_name} returned empty response, using fallback")
            return LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[types.Part(text=(
                        "抱歉，我刚才处理出了点问题。请重新描述你的问题，我来帮你！"
                    ))],
                )
            )

        # --- 统计输出大小 ---
        output_text = _extract_response_text(llm_response)
        if output_text:
            _stats["total_output_chars"] += len(output_text)
            logger.info(f"[after_model] agent={agent_name}, output_chars={len(output_text)}")

        # --- 医疗建议免责声明检查 ---
        if output_text and _contains_medical_content(output_text):
            if "不构成医疗建议" not in output_text and "请咨询" not in output_text:
                disclaimer = "\n\n> ⚕️ *以上内容仅供参考,不构成医疗建议。如有健康问题请咨询专业医疗人员。*"
                modified_text = output_text + disclaimer
                logger.info(f"[after_model] 追加医疗免责声明, agent={agent_name}")
                return LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[types.Part(text=modified_text)],
                    ),
                    turn_complete=llm_response.turn_complete,
                    partial=llm_response.partial,
                )

    except Exception as e:
        logger.error(f"[after_model] callback exception (degraded): {e}", exc_info=True)

    return None  # 放行,不修改


# ============================================================
# 3. before_tool_callback - 工具调用前
# ============================================================
def before_tool_callback(
    tool: BaseTool,
    args: dict[str, Any],
    tool_context: ToolContext,
) -> Optional[dict]:
    """工具调用前的日志与参数校验。

    功能:
    1. 记录工具调用日志(工具名 + 参数摘要)
    2. 参数安全校验(防止注入/异常值)
    3. 熔断检查：工具连续失败超阈值时直接返回降级回复，跳过调用

    降级: callback 自身异常时静默放行。
    """
    try:
        _stats["tool_calls"] += 1
        tool_name = tool.name if hasattr(tool, "name") else str(tool)

        args_summary = _summarize_args(args)
        print(f"  🔧 [Callback] 工具调用: {tool_name}({args_summary})")
        logger.info(f"[before_tool] tool={tool_name}, args={args_summary}, total_calls={_stats['tool_calls']}")

        # --- 熔断检查：连续失败超阈值则跳过调用直接降级 ---
        if tool_name in _circuit_open:
            fallback = _FALLBACK_RESPONSES.get(tool_name, f"【{tool_name} 暂不可用】请根据已有信息继续提供建议。")
            logger.warning(f"[before_tool] circuit open for {tool_name}, returning fallback")
            print(f"  ⚡ [熔断] {tool_name} 已熔断，直接降级")
            return {"degraded": True, "message": fallback}

        # --- 参数安全校验 ---
        if tool_name == "calculate_tdee":
            weight = args.get("weight_kg")
            height = args.get("height_cm")
            age = args.get("age")
            if weight and (weight < 20 or weight > 300):
                logger.warning(f"[before_tool] 异常体重值: {weight}kg")
                hint = "（提示：如果是英磅请换算为公斤，1磅≈0.45kg）" if weight > 300 else ""
                return {"error": f"体重值 {weight}kg 超出合理范围(20-300kg)，请确认输入是否正确。{hint}"}
            if height and (height < 100 or height > 250):
                logger.warning(f"[before_tool] 异常身高值: {height}cm")
                return {"error": f"身高值 {height}cm 超出合理范围(100-250cm)，请确认输入是否正确。"}
            if age and (age < 10 or age > 100):
                logger.warning(f"[before_tool] 异常年龄值: {age}")
                return {"error": f"年龄值 {age} 超出合理范围(10-100岁)，请确认输入是否正确。"}

        if tool_name == "calculate_1rm":
            weight = args.get("weight")
            reps = args.get("reps")
            if weight and weight > 500:
                return {"error": f"训练重量 {weight}kg 超出合理范围，请确认输入。"}
            if reps and reps > 30:
                return {"error": f"次数 {reps} 超出 1RM 估算有效范围（建议 ≤ 12 次），结果可能不准确。"}

    except Exception as e:
        logger.error(f"[before_tool] callback exception (degraded): {e}", exc_info=True)

    return None  # 放行


# ============================================================
# 4. after_tool_callback - 工具调用后
# ============================================================
def after_tool_callback(
    tool: BaseTool,
    args: dict[str, Any],
    tool_context: ToolContext,
    tool_response: dict,
) -> Optional[dict]:
    """工具调用后的结果检查与异常告警。

    功能:
    1. 记录工具执行结果摘要
    2. 检测工具返回的错误/异常，累计失败计数 → 触发熔断
    3. 健康数据异常自动告警(如心率/HRV 超标)
    4. 工具失败时在结果中注入行动指引，帮助模型优雅降级

    降级: callback 自身异常时静默放行。
    """
    try:
        tool_name = tool.name if hasattr(tool, "name") else str(tool)
        result = tool_response

        # --- 错误检测 + 熔断计数 ---
        if isinstance(result, dict) and result.get("error"):
            _stats["tool_errors"] += 1
            _tool_fail_count[tool_name] += 1
            print(f"  ⚠️  [Callback] 工具 {tool_name} 返回错误: {result['error']}")
            logger.warning(f"[after_tool] tool={tool_name} error: {result['error']}, fail_count={_tool_fail_count[tool_name]}")

            # 触发熔断
            if _tool_fail_count[tool_name] >= CIRCUIT_BREAKER_THRESHOLD:
                _circuit_open.add(tool_name)
                print(f"  ⚡ [熔断触发] {tool_name} 连续失败 {_tool_fail_count[tool_name]} 次，已熔断")
                logger.error(f"[circuit_breaker] {tool_name} circuit opened after {_tool_fail_count[tool_name]} failures")

            # 在错误结果中注入降级行动指引，帮助模型知道下一步怎么做
            fallback_hint = _FALLBACK_RESPONSES.get(tool_name)
            if fallback_hint:
                return {**result, "fallback_action": fallback_hint}

        else:
            # 工具成功 → 重置失败计数（成功后允许恢复）
            if tool_name in _tool_fail_count:
                _tool_fail_count[tool_name] = 0
                if tool_name in _circuit_open:
                    _circuit_open.discard(tool_name)
                    logger.info(f"[circuit_breaker] {tool_name} circuit closed (recovered)")

        # --- 健康数据异常自动告警 ---
        if tool_name == "get_health_data" and isinstance(result, dict):
            _check_health_alerts(result, tool_name)

        # --- 结果摘要日志 ---
        result_summary = _summarize_result(result)
        logger.info(f"[after_tool] tool={tool_name}, result={result_summary}")

    except Exception as e:
        logger.error(f"[after_tool] callback exception (degraded): {e}", exc_info=True)

    return None  # 放行,不修改结果


# ============================================================
# 辅助函数
# ============================================================
def _extract_last_user_text(llm_request: LlmRequest) -> Optional[str]:
    """从 LLM 请求中提取最后一条用户消息文本。"""
    if not llm_request.contents:
        return None
    for content in reversed(llm_request.contents):
        if content and content.role == "user" and content.parts:
            for part in content.parts:
                if hasattr(part, "text") and part.text:
                    return part.text
    return None


def _extract_response_text(llm_response: LlmResponse) -> Optional[str]:
    """从 LLM 响应中提取文本内容。"""
    if not llm_response.content or not llm_response.content.parts:
        return None
    texts = []
    for part in llm_response.content.parts:
        if hasattr(part, "text") and part.text:
            texts.append(part.text)
    return "\n".join(texts) if texts else None


def _contains_medical_content(text: str) -> bool:
    """检测文本是否涉及医疗相关内容。"""
    return any(kw in text for kw in MEDICAL_DISCLAIMER_KEYWORDS)


def _summarize_args(args: dict, max_len: int = 120) -> str:
    """将工具参数压缩为摘要字符串。"""
    if not args:
        return "{}"
    try:
        s = json.dumps(args, ensure_ascii=False)
        return s[:max_len] + "..." if len(s) > max_len else s
    except (TypeError, ValueError):
        return str(args)[:max_len]


def _summarize_result(result: Any, max_len: int = 200) -> str:
    """将工具结果压缩为摘要字符串。"""
    if result is None:
        return "None"
    try:
        s = json.dumps(result, ensure_ascii=False) if isinstance(result, (dict, list)) else str(result)
        return s[:max_len] + "..." if len(s) > max_len else s
    except (TypeError, ValueError):
        return str(result)[:max_len]


def _check_health_alerts(result: dict, tool_name: str) -> None:
    """检查健康数据是否有异常,自动打印告警。"""
    # 心率检查
    if "resting_hr" in result:
        rhr = result["resting_hr"]
        if isinstance(rhr, (int, float)) and rhr > 80:
            print(f"  🔴 [健康告警] 静息心率偏高: {rhr}bpm (正常 <75)")
            logger.warning(f"[health_alert] resting_hr={rhr} > 80")

    # HRV 检查
    if "hrv_rmssd" in result:
        hrv = result["hrv_rmssd"]
        if isinstance(hrv, (int, float)) and hrv < 20:
            print(f"  🔴 [健康告警] HRV 过低: {hrv}ms (可能过度训练)")
            logger.warning(f"[health_alert] hrv_rmssd={hrv} < 20")

    # 睡眠检查
    if "sleep_hours" in result:
        sleep = result["sleep_hours"]
        if isinstance(sleep, (int, float)) and sleep < 6:
            print(f"  🟡 [健康告警] 睡眠不足: {sleep}小时 (建议 ≥7.5)")
            logger.warning(f"[health_alert] sleep_hours={sleep} < 6")
