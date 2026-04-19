import json
import os
import time
import urllib.parse
import urllib.request


def amap_search_hospitals(
    city: str,
    keywords: str,
    district: str = "",
    location: str = "",
    radius_m: int = 8000,
    limit: int = 10,
) -> dict:
    """使用高德 Web 服务 API 搜索医院/科室相关地点(用于就医推荐)。

    Args:
        city: 城市(如 "上海" / "北京市")
        keywords: 关键词(如 "三甲 运动医学" / "骨科" / "康复医学科" / "疼痛科" / "急诊")
        district: 区县(可选,如 "浦东新区")
        location: 当前位置 "lng,lat"(可选,如 "121.4737,31.2304");提供则优先用周边搜索并返回距离
        radius_m: 周边搜索半径(米),默认 8000
        limit: 返回条数(1-50),默认 10

    Returns:
        候选医院列表(含名称、地址、电话、位置、距离等)
    """
    key = os.getenv("AMAP_API_KEY") or ""
    if not key:
        return {"ok": False, "error": "缺少环境变量 AMAP_API_KEY"}

    limit = max(1, min(int(limit), 50))
    radius_m = max(500, min(int(radius_m), 50000))
    city_text = city.strip()
    if district.strip():
        city_text = f"{city_text}{district.strip()}"

    if location.strip():
        url = "https://restapi.amap.com/v3/place/around"
        params = {
            "key": key,
            "location": location.strip(),
            "keywords": f"医院 {keywords}".strip(),
            "radius": str(radius_m),
            "sortrule": "distance",
            "offset": str(limit),
            "page": "1",
            "extensions": "base",
        }
    else:
        url = "https://restapi.amap.com/v3/place/text"
        params = {
            "key": key,
            "keywords": f"医院 {keywords}".strip(),
            "city": city_text,
            "citylimit": "true",
            "offset": str(limit),
            "page": "1",
            "extensions": "base",
        }

    resp = _http_get_json(url, params=params, timeout_s=10)
    if not resp.get("ok"):
        return resp

    data = resp.get("data") or {}
    if str(data.get("status")) != "1":
        return {"ok": False, "error": data.get("info") or "高德返回失败", "raw": data}

    pois = data.get("pois") or []
    results = []
    for p in pois:
        if not isinstance(p, dict):
            continue
        name = (p.get("name") or "").strip()
        address = (p.get("address") or "").strip()
        tel = (p.get("tel") or "").strip()
        loc = (p.get("location") or "").strip()
        dist = p.get("distance")
        results.append(
            {
                "name": name,
                "address": address,
                "tel": tel,
                "location": loc,
                "distance_m": int(dist) if isinstance(dist, str) and dist.isdigit() else dist,
                "city": p.get("cityname") or "",
                "adname": p.get("adname") or "",
                "type": p.get("type") or "",
                "amap_id": p.get("id") or "",
            }
        )

    return {
        "ok": True,
        "query": {
            "city": city,
            "district": district,
            "keywords": keywords,
            "location": location,
            "radius_m": radius_m,
            "limit": limit,
        },
        "results": results,
    }


_LARK_TOKEN_CACHE: dict = {}


def lark_send_text_message(
    text: str,
    open_id: str = "",
    chat_id: str = "",
    receive_id_type: str = "open_id",
) -> dict:
    """通过飞书开放平台发送文本消息(需要在飞书后台配置应用与权限)。

    Args:
        text: 文本内容
        open_id: 接收人 open_id(与 receive_id_type=open_id 配套)
        chat_id: 群聊 chat_id(与 receive_id_type=chat_id 配套)
        receive_id_type: "open_id" 或 "chat_id"

    Returns:
        发送结果
    """
    app_id = os.getenv("LARK_APP_ID") or ""
    app_secret = os.getenv("LARK_APP_SECRET") or ""
    if not app_id or not app_secret:
        return {"ok": False, "error": "缺少环境变量 LARK_APP_ID / LARK_APP_SECRET"}

    receive_id_type = (receive_id_type or "").strip().lower()
    if receive_id_type not in ("open_id", "chat_id"):
        return {"ok": False, "error": "receive_id_type 仅支持 open_id/chat_id"}

    receive_id = open_id.strip() if receive_id_type == "open_id" else chat_id.strip()
    if not receive_id:
        return {"ok": False, "error": "缺少接收人标识(open_id/chat_id)"}

    token = _lark_get_tenant_access_token(app_id, app_secret)
    if not token:
        return {"ok": False, "error": "获取 tenant_access_token 失败"}

    base_url = (os.getenv("LARK_BASE_URL") or "https://open.feishu.cn").rstrip("/")
    url = f"{base_url}/open-apis/im/v1/messages?receive_id_type={urllib.parse.quote(receive_id_type)}"
    body = {
        "receive_id": receive_id,
        "msg_type": "text",
        "content": json.dumps({"text": text}, ensure_ascii=False),
    }
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=utf-8"}
    return _http_post_json(url, body=body, headers=headers, timeout_s=10)


def _lark_get_tenant_access_token(app_id: str, app_secret: str) -> str:
    cache = _LARK_TOKEN_CACHE.get(app_id) or {}
    now = int(time.time())
    if cache.get("token") and cache.get("expire_at", 0) > now + 60:
        return str(cache["token"])

    base_url = (os.getenv("LARK_BASE_URL") or "https://open.feishu.cn").rstrip("/")
    url = f"{base_url}/open-apis/auth/v3/tenant_access_token/internal"
    body = {"app_id": app_id, "app_secret": app_secret}
    resp = _http_post_json(url, body=body, headers={"Content-Type": "application/json; charset=utf-8"}, timeout_s=10)
    if not resp.get("ok"):
        return ""
    data = resp.get("data") or {}
    token = data.get("tenant_access_token") or ""
    expire = int(data.get("expire") or 0)
    if not token:
        return ""
    _LARK_TOKEN_CACHE[app_id] = {"token": token, "expire_at": now + expire}
    return token


def _http_get_json(url: str, params: dict, timeout_s: int = 10) -> dict:
    try:
        query = urllib.parse.urlencode(params or {})
        full_url = url if not query else f"{url}?{query}"
        req = urllib.request.Request(full_url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw)
        except Exception:
            data = {"raw": raw}
        return {"ok": True, "data": data}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def _http_post_json(url: str, body: dict, headers: dict, timeout_s: int = 10) -> dict:
    try:
        payload = json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=payload, method="POST")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw)
        except Exception:
            data = {"raw": raw}
        return {"ok": True, "data": data}
    except Exception as e:
        return {"ok": False, "error": str(e)}
