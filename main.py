"""ProLift Coach - 云端部署入口（AgentKit Simple App 格式）"""

import asyncio
import json
import logging
import threading

from dotenv import load_dotenv
load_dotenv()

import requests
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from veadk import Runner
from veadk.memory.short_term_memory import ShortTermMemory
from agentkit.apps import AgentkitSimpleApp
from agents.coach import create_coach_agent
from memory.short_term import trim_short_term_session

# ========== RAG 初始化（可选，缺包时降级） ==========
try:
    from knowledge.rag import init_rag
    init_rag()
except Exception as e:
    logging.warning(f"RAG 模块未加载，跳过: {e}")

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

import os

# ========== 飞书 Bot 配置 ==========
FEISHU_APP_ID = os.environ.get("FEISHU_APP_ID", "YOUR_FEISHU_APP_ID")
FEISHU_APP_SECRET = os.environ.get("FEISHU_APP_SECRET", "YOUR_FEISHU_APP_SECRET")


def get_feishu_token() -> str:
    resp = requests.post(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        json={"app_id": FEISHU_APP_ID, "app_secret": FEISHU_APP_SECRET},
        timeout=10,
    )
    return resp.json().get("tenant_access_token", "")


def send_feishu_message(chat_id: str, text: str):
    try:
        token = get_feishu_token()
        requests.post(
            "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json={
                "receive_id": chat_id,
                "msg_type": "text",
                "content": json.dumps({"text": text}),
            },
            timeout=30,
        )
    except Exception as e:
        logger.error(f"[feishu] send_message failed: {e}")


# ========== 初始化 Agent + Memory ==========
coach = create_coach_agent()
short_term_memory = ShortTermMemory(
    backend="local",
    after_load_memory_callback=trim_short_term_session,
)
runner = Runner(
    agent=coach,
    short_term_memory=short_term_memory,
    app_name="prolift_coach",
)


# ========== 飞书长连接（WebSocket 模式，无需公网 Webhook） ==========
def start_feishu_websocket():
    """在独立线程里启动飞书长连接，接收消息并调用 Agent 回复"""
    try:
        import lark_oapi as lark
        from lark_oapi.api.im.v1 import P2ImMessageReceiveV1
    except ImportError:
        logger.warning("[feishu-ws] lark-oapi 未安装，跳过飞书长连接")
        return

    # 每个线程独立事件循环
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    def on_message(data: P2ImMessageReceiveV1):
        message = data.event.message
        if message.message_type != "text":
            return
        try:
            content = json.loads(message.content)
        except Exception:
            return

        text = content.get("text", "").strip()
        # 去掉 @机器人 提及
        if "@" in text:
            text = " ".join(w for w in text.split() if not w.startswith("@")).strip()
        if not text:
            return

        open_id = data.event.sender.sender_id.open_id or "feishu_user"
        chat_id = message.chat_id
        logger.info(f"[feishu-ws] open_id={open_id} text={text[:80]}")

        try:
            response = loop.run_until_complete(
                runner.run(
                    messages=text,
                    user_id=open_id,
                    session_id=f"feishu_{chat_id or open_id}",
                )
            )
            send_feishu_message(chat_id, str(response))
        except Exception as e:
            logger.error(f"[feishu-ws] runner error: {e}")

    event_handler = (
        lark.EventDispatcherHandler.builder("", "")
        .register_p2_im_message_receive_v1(on_message)
        .build()
    )

    ws_client = lark.ws.Client(
        FEISHU_APP_ID,
        FEISHU_APP_SECRET,
        event_handler=event_handler,
        log_level=lark.LogLevel.INFO,
    )

    logger.info("[feishu-ws] 飞书长连接启动...")
    ws_client.start()  # 阻塞，持续监听


# 在后台线程启动飞书长连接
_feishu_thread = threading.Thread(target=start_feishu_websocket, daemon=True)
_feishu_thread.start()


# ========== AgentKit App（HTTP 接口） ==========
app = AgentkitSimpleApp()


@app.entrypoint
async def run(payload: dict, headers: dict) -> str:
    prompt = payload.get("prompt", "")
    user_id = headers.get("user_id", "demo_user")
    session_id = headers.get("session_id", f"session_{user_id}")

    logger.info(f"user={user_id} session={session_id} prompt={prompt[:80]}")
    response = await runner.run(messages=prompt, user_id=user_id, session_id=session_id)
    logger.info(f"response={str(response)[:80]}")
    return str(response)


@app.ping
def ping() -> str:
    return "pong!"


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
