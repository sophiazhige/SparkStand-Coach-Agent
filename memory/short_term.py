import os

"""
ProLift Coach - 短期记忆模块
============================
负责管理当前对话 Session 的短期记忆（上下文窗口）。
通过修剪旧的对话轮次，防止超过模型上下文上限，并控制 Token 成本。
"""

def trim_short_term_session(session, *args, **kwargs) -> None:
    """
    修剪短期记忆（Session Events）。
    
    规则：
    1. 永远保留 System 消息（如 System Prompt）。
    2. 只保留最近 N 轮（User + Assistant 算一轮）的非 System 消息。
    3. N 的值由环境变量 PROLIFT_SHORT_TERM_TURNS 决定，默认 15 轮。
    """
    # 如果 session 为空或没有 events，直接返回
    if not session or not getattr(session, "events", None):
        return

    # 获取最大保留轮数（每轮包含 user 和 model 各一条，所以 * 2）
    max_turns = int(os.getenv("PROLIFT_SHORT_TERM_TURNS") or 15)
    max_non_system_events = max_turns * 2

    events = list(session.events)
    
    # 提取所有的 system 消息（这些必须永久保留）
    system_events = [e for e in events if getattr(getattr(e, "content", None), "role", None) == "system"]
    
    # 提取非 system 的普通对话消息
    non_system_events = [e for e in events if e not in system_events]

    # 如果普通消息未超限，不需要修剪
    if len(non_system_events) <= max_non_system_events:
        return

    # 重组 events：所有 system 消息 + 最近的 N 条非 system 消息
    session.events = system_events + non_system_events[-max_non_system_events:]
