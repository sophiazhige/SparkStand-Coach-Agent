"""ProLift Coach - MCP 健康数据服务器

通过 MCP (Model Context Protocol) 协议暴露穿戴设备健康数据工具。
Agent 端使用 google.adk.tools.mcp_tool.mcp_toolset.McpToolset 连接本服务器,
即可像调用普通函数一样获取健康数据和训练记录。

说明:
  - 本文件是标准的 MCP Server 实现,使用 stdio 传输协议
  - 当前返回 Mock 数据,生产环境会对接 Apple HealthKit / Whoop 等真实 API
  - 展示了 MCP 工具定义、参数校验、数据返回的完整链路
"""

import random
from datetime import datetime

from mcp.server.fastmcp import FastMCP

# ========== 创建 MCP Server 实例 ==========
# 服务器名称会在 Agent 侧的工具列表中显示
mcp = FastMCP("ProLift Health Data Server")


# ========== 内部辅助函数 ==========

def _calculate_readiness(resting_hr: int, hrv: int, sleep_hours: float) -> str:
    """内部函数:综合评估训练准备度(不暴露为 MCP 工具)"""
    score = 0
    score += 30 if resting_hr < 65 else 20 if resting_hr < 70 else 10
    score += 40 if hrv > 60 else 25 if hrv > 45 else 10
    score += 30 if sleep_hours >= 7.5 else 20 if sleep_hours >= 6.5 else 10

    if score >= 80:
        return "状态极佳,可以冲击大重量"
    elif score >= 60:
        return "状态一般,建议按计划训练不加量"
    else:
        return "状态较差,建议减量或休息"


# ========== MCP 工具定义 ==========


@mcp.tool()
def get_health_data(data_type: str) -> dict:
    """获取用户的穿戴设备健康数据。

    通过 MCP 协议提供心率、睡眠、HRV、每日综合等健康指标。
    当前为 Demo 模式返回模拟数据,生产环境对接真实穿戴设备 API。

    Args:
        data_type: 数据类型,可选值:
            - "heart_rate": 心率数据(静息/最大/平均心率及恢复状态)
            - "sleep": 睡眠数据(时长/深睡/REM/浅睡比例及质量评分)
            - "hrv": 心率变异性数据(HRV值/7日均值/训练准备度)
            - "daily_summary": 每日综合汇总(心率+HRV+睡眠+步数+卡路里)

    Returns:
        对应类型的健康数据字典
    """
    # 模拟用户ID,实际场景从认证上下文获取
    user_id = "demo_user"
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    if data_type == "heart_rate":
        resting_hr = random.randint(55, 72)
        return {
            "user_id": user_id,
            "timestamp": now,
            "resting_heart_rate_bpm": resting_hr,
            "max_heart_rate_today_bpm": random.randint(140, 185),
            "avg_heart_rate_bpm": random.randint(65, 85),
            "recovery_status": "良好" if resting_hr < 65 else "一般" if resting_hr < 70 else "疲劳",
            "data_source": "mock_wearable",
        }

    elif data_type == "sleep":
        total_hours = round(random.uniform(5.5, 9.0), 1)
        deep_pct = random.randint(15, 25)
        return {
            "user_id": user_id,
            "date": datetime.now().strftime("%Y-%m-%d"),
            "total_sleep_hours": total_hours,
            "deep_sleep_pct": deep_pct,
            "rem_sleep_pct": random.randint(18, 25),
            "light_sleep_pct": 100 - deep_pct - random.randint(18, 25),
            "sleep_quality_score": min(100, int(total_hours * 12 + deep_pct)),
            "recommendation": "睡眠充足" if total_hours >= 7 else "睡眠不足,建议减轻训练强度",
            "data_source": "mock_wearable",
        }

    elif data_type == "hrv":
        hrv = random.randint(30, 85)
        return {
            "user_id": user_id,
            "timestamp": now,
            "hrv_ms": hrv,
            "7day_avg_hrv_ms": hrv + random.randint(-5, 5),
            "readiness_score": min(100, hrv + random.randint(10, 30)),
            "training_readiness": "可以高强度" if hrv > 60 else "建议中等强度" if hrv > 45 else "建议休息",
            "data_source": "mock_wearable",
        }

    elif data_type == "daily_summary":
        resting_hr = random.randint(55, 72)
        hrv = random.randint(30, 85)
        sleep_hours = round(random.uniform(5.5, 9.0), 1)
        return {
            "user_id": user_id,
            "date": datetime.now().strftime("%Y-%m-%d"),
            "resting_hr_bpm": resting_hr,
            "hrv_ms": hrv,
            "sleep_hours": sleep_hours,
            "steps": random.randint(3000, 15000),
            "active_calories_kcal": random.randint(200, 800),
            "stress_level": "低" if hrv > 60 else "中" if hrv > 40 else "高",
            "overall_readiness": _calculate_readiness(resting_hr, hrv, sleep_hours),
            "data_source": "mock_wearable",
        }

    return {"error": f"不支持的数据类型: {data_type}, 可选: heart_rate/sleep/hrv/daily_summary"}


@mcp.tool()
def get_training_log(user_id: str) -> dict:
    """获取用户最近的训练记录。

    返回最近一周的训练日志,包括每次训练的动作、组数、重量、RPE,
    以及整体的训练量和强度统计汇总。

    Args:
        user_id: 用户ID,用于查询对应用户的训练记录

    Returns:
        包含训练记录列表和统计汇总的字典
    """
    days = 7
    exercises = ["深蹲", "硬拉", "卧推", "高翻", "抓举", "推举", "划船"]
    logs = []

    for i in range(min(days, 5)):  # 模拟一周练5天
        day_exercises = random.sample(exercises, random.randint(2, 4))
        session = {
            "day": f"第{i + 1}天",
            "exercises": [],
            "session_rpe": round(random.uniform(6.5, 9.5), 1),
            "duration_min": random.randint(45, 90),
        }
        for ex in day_exercises:
            session["exercises"].append({
                "name": ex,
                "sets": random.randint(3, 5),
                "reps": random.randint(3, 8),
                "weight_kg": round(random.uniform(40, 140), 1),
                "set_rpe": round(random.uniform(7.0, 9.5), 1),
            })
        logs.append(session)

    total_volume = sum(
        e["sets"] * e["reps"] * e["weight_kg"]
        for s in logs
        for e in s["exercises"]
    )
    avg_rpe = sum(s["session_rpe"] for s in logs) / max(len(logs), 1)

    return {
        "user_id": user_id,
        "period_days": days,
        "sessions": logs,
        "summary": {
            "total_sessions": len(logs),
            "total_volume_kg": round(total_volume),
            "avg_session_rpe": round(avg_rpe, 1),
            "volume_trend": "上升" if random.random() > 0.5 else "平稳",
        },
    }


# ========== 服务器启动入口 ==========
# 使用 stdio 传输协议,Agent 通过子进程方式启动本服务器
# 在 ADK 侧配置: McpToolset(connection_params=StdioServerParameters(command="python", args=["mcp_server/health_server.py"]))
if __name__ == "__main__":
    mcp.run(transport="stdio")
