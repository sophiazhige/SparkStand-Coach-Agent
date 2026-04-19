import json
import os
from datetime import datetime
from pathlib import Path

"""
ProLift Coach - 长期记忆模块
============================
负责用户画像（User Profile）与结构化数据的长期存储与读取。
包含：用户基本信息、训练成绩（PR/1RM）、体测数据、训练周期、饮食与偏好等。
所有数据以 JSON 格式持久化在本地 `profiles/` 目录下。
"""

def apply_profile_submission(user_id: str, submission_json: str) -> dict:
    try:
        payload = json.loads(submission_json) if submission_json else {}
    except Exception as e:
        return {"user_id": user_id, "ok": False, "error": f"submission_json 不是合法 JSON: {e}"}
    if not isinstance(payload, dict):
        return {"user_id": user_id, "ok": False, "error": "submission_json 必须是 JSON object"}

    payload_type = str(payload.get("type") or "").strip().lower()
    if payload_type not in ("profile_submission", "profile_update"):
        return {"user_id": user_id, "ok": False, "error": "type 仅支持 profile_submission/profile_update"}

    profile = payload.get("profile") or {}
    if not isinstance(profile, dict):
        return {"user_id": user_id, "ok": False, "error": "profile 必须是 object"}

    patch = {}
    for key in ("basic", "training", "training_style", "personality", "medical"):
        section = profile.get(key)
        if isinstance(section, dict) and section:
            patch[key] = section

    if "training_cycle" in profile and isinstance(profile.get("training_cycle"), dict):
        tc = profile.get("training_cycle") or {}
        if tc:
            patch["training_cycle"] = tc

    if patch:
        update_res = update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))
        if not update_res.get("ok"):
            return update_res

    menstrual = profile.get("menstrual")
    if isinstance(menstrual, dict):
        last_start = str(menstrual.get("last_period_start_date") or "").strip()
        if last_start:
            record_menstrual_profile(
                user_id=user_id,
                last_period_start_date=last_start,
                typical_cycle_length_days=int(menstrual.get("typical_cycle_length_days") or 28),
                typical_period_length_days=int(menstrual.get("typical_period_length_days") or 5),
                symptoms=str(menstrual.get("symptoms") or ""),
            )

    prs = profile.get("prs") or payload.get("prs") or []
    pr_added = 0
    if isinstance(prs, list):
        for pr in prs:
            if not isinstance(pr, dict):
                continue
            exercise = str(pr.get("exercise") or "").strip()
            weight_kg = float(pr.get("weight_kg") or 0)
            reps = int(pr.get("reps") or 1)
            if not exercise or weight_kg <= 0 or reps <= 0:
                continue
            record_personal_record(
                user_id=user_id,
                exercise=exercise,
                weight_kg=weight_kg,
                reps=reps,
                date=str(pr.get("date") or ""),
                is_competition=bool(pr.get("is_competition") or False),
                notes=str(pr.get("notes") or ""),
            )
            pr_added += 1

    body = profile.get("body_metrics") or payload.get("body_metrics") or {}
    bm_added = False
    if isinstance(body, dict):
        if any(k in body for k in ("weight_kg", "body_fat_pct", "waist_cm")):
            res = record_body_metrics(
                user_id=user_id,
                date=str(body.get("date") or ""),
                weight_kg=float(body.get("weight_kg") or 0),
                body_fat_pct=float(body.get("body_fat_pct") or 0),
                waist_cm=float(body.get("waist_cm") or 0),
                notes=str(body.get("notes") or ""),
            )
            bm_added = bool(res.get("ok"))

    routine = profile.get("routine") or payload.get("routine") or {}
    routine_ok = False
    if isinstance(routine, dict):
        wt = str(routine.get("workout_time_hhmm") or "").strip()
        b = str(routine.get("breakfast_time_hhmm") or "").strip()
        l = str(routine.get("lunch_time_hhmm") or "").strip()
        d = str(routine.get("dinner_time_hhmm") or "").strip()
        if any([wt, b, l, d]):
            routine_res = record_routine_preferences(
                user_id=user_id,
                workout_time_hhmm=wt,
                breakfast_time_hhmm=b,
                lunch_time_hhmm=l,
                dinner_time_hhmm=d,
            )
            routine_ok = bool(routine_res.get("ok"))

    return {
        "user_id": user_id,
        "ok": True,
        "updated_sections": sorted(list(patch.keys())),
        "personal_records_added": pr_added,
        "body_metrics_recorded": bm_added,
        "routine_recorded": routine_ok,
    }


def get_user_profile(user_id: str) -> dict:
    profile_path = _get_profile_path(user_id)
    if not profile_path.exists():
        return {"user_id": user_id, "exists": False, "profile": {}}
    try:
        with profile_path.open("r", encoding="utf-8") as f:
            profile = json.load(f)
        if not isinstance(profile, dict):
            profile = {}
        return {"user_id": user_id, "exists": True, "profile": profile}
    except Exception as e:
        return {"user_id": user_id, "exists": False, "profile": {}, "error": str(e)}


def update_user_profile(user_id: str, patch_json: str) -> dict:
    try:
        patch = json.loads(patch_json) if patch_json else {}
    except Exception as e:
        return {"user_id": user_id, "error": f"patch_json 不是合法 JSON: {e}"}
    if not isinstance(patch, dict):
        return {"user_id": user_id, "error": "patch_json 必须是 JSON object"}

    current = get_user_profile(user_id).get("profile", {})
    merged = _deep_merge(current, patch)
    merged["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")

    profile_path = _get_profile_path(user_id)
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    with profile_path.open("w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)

    return {"user_id": user_id, "ok": True, "profile": merged}


def record_training_cycle(
    user_id: str,
    cycle_type: str,
    goal: str,
    start_date: str,
    weeks: int,
    training_days_per_week: int,
    deload_every_weeks: int = 4,
    training_weekdays: str = "",
) -> dict:
    patch = {
        "training_cycle": {
            "type": cycle_type,
            "goal": goal,
            "start_date": start_date,
            "weeks": int(weeks),
            "training_days_per_week": int(training_days_per_week),
            "deload_every_weeks": int(deload_every_weeks),
            "training_weekdays": training_weekdays,
        }
    }
    return update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))


def record_menstrual_profile(
    user_id: str,
    last_period_start_date: str,
    typical_cycle_length_days: int = 28,
    typical_period_length_days: int = 5,
    symptoms: str = "",
) -> dict:
    patch = {
        "menstrual": {
            "last_period_start_date": last_period_start_date,
            "typical_cycle_length_days": int(typical_cycle_length_days),
            "typical_period_length_days": int(typical_period_length_days),
            "symptoms": symptoms,
        }
    }
    return update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))


def get_menstrual_phase(user_id: str, date: str = "") -> dict:
    profile = get_user_profile(user_id).get("profile", {})
    menstrual = profile.get("menstrual") or {}
    last_start = menstrual.get("last_period_start_date")
    cycle_len = int(menstrual.get("typical_cycle_length_days") or 0)
    period_len = int(menstrual.get("typical_period_length_days") or 0)
    if not last_start or cycle_len <= 0 or period_len <= 0:
        return {
            "user_id": user_id,
            "ok": False,
            "error": "缺少月经画像: last_period_start_date / cycle_length / period_length",
        }

    query_date = date or datetime.now().strftime("%Y-%m-%d")
    try:
        last_dt = datetime.strptime(last_start, "%Y-%m-%d").date()
        query_dt = datetime.strptime(query_date, "%Y-%m-%d").date()
    except Exception as e:
        return {"user_id": user_id, "ok": False, "error": f"日期格式错误: {e}"}

    days_since = (query_dt - last_dt).days
    if days_since < 0:
        return {"user_id": user_id, "ok": False, "error": "查询日期早于最近一次月经开始日期"}

    day_in_cycle = (days_since % cycle_len) + 1
    ovulation_day = max(1, cycle_len - 14)

    if day_in_cycle <= period_len:
        phase = "menstrual"
        phase_cn = "经期"
        training = "以技术/维持为主,降低强度与冲击性动作;如果疼痛明显,把 RPE 控制在 6-7"
        nutrition = "优先补铁与蛋白,热饮/温热食物;食欲上升可用高纤维主食稳定"
    elif day_in_cycle < ovulation_day:
        phase = "follicular"
        phase_cn = "卵泡期"
        training = "力量输出通常更稳定,适合推进主项强度或做更高质量的训练量"
        nutrition = "保持足量碳水支持训练,蛋白稳定;不必刻意大幅降低脂肪"
    elif ovulation_day <= day_in_cycle <= min(cycle_len, ovulation_day + 2):
        phase = "ovulatory"
        phase_cn = "排卵期"
        training = "可安排高强度/高神经兴奋训练,但重视热身与关节稳定"
        nutrition = "训练前后碳水更集中,电解质与水分到位"
    else:
        phase = "luteal"
        phase_cn = "黄体期"
        training = "易疲劳或体温偏高,可把强度略降,用稳定训练量与动作质量维持"
        nutrition = "容易水肿与食欲波动,碳水分配更均匀,钠摄入保持稳定,睡眠优先"

    return {
        "user_id": user_id,
        "ok": True,
        "date": query_date,
        "day_in_cycle": day_in_cycle,
        "phase": phase,
        "phase_cn": phase_cn,
        "symptoms": menstrual.get("symptoms", ""),
        "recommendations": {"training": training, "nutrition": nutrition},
    }


def get_training_cycle_status(user_id: str, date: str = "") -> dict:
    profile = get_user_profile(user_id).get("profile", {})
    cycle = profile.get("training_cycle") or {}
    start_date = cycle.get("start_date")
    weeks = int(cycle.get("weeks") or 0)
    deload_every = int(cycle.get("deload_every_weeks") or 0)
    days_per_week = int(cycle.get("training_days_per_week") or 0)
    weekdays_raw = (cycle.get("training_weekdays") or "").strip()

    if not start_date or weeks <= 0 or days_per_week <= 0:
        return {"user_id": user_id, "ok": False, "error": "缺少训练周期信息: start_date/weeks/training_days_per_week"}

    query_date = date or datetime.now().strftime("%Y-%m-%d")
    try:
        start_dt = datetime.strptime(start_date, "%Y-%m-%d").date()
        query_dt = datetime.strptime(query_date, "%Y-%m-%d").date()
    except Exception as e:
        return {"user_id": user_id, "ok": False, "error": f"日期格式错误: {e}"}

    days_since = (query_dt - start_dt).days
    if days_since < 0:
        return {"user_id": user_id, "ok": False, "error": "查询日期早于训练周期开始日期"}

    week_in_cycle = (days_since // 7) + 1
    in_cycle = week_in_cycle <= weeks
    is_deload_week = bool(deload_every and week_in_cycle % deload_every == 0)

    weekday_num = query_dt.isoweekday()
    training_weekdays = _parse_weekdays(weekdays_raw)
    if training_weekdays:
        is_training_day = weekday_num in training_weekdays
    else:
        is_training_day = True

    return {
        "user_id": user_id,
        "ok": True,
        "date": query_date,
        "week_in_cycle": week_in_cycle,
        "cycle_weeks_total": weeks,
        "in_cycle": in_cycle,
        "is_deload_week": is_deload_week,
        "training_days_per_week": days_per_week,
        "weekday_num": weekday_num,
        "training_weekdays": training_weekdays,
        "is_training_day": is_training_day,
        "cycle_type": cycle.get("type", ""),
        "goal": cycle.get("goal", ""),
    }


def set_training_planning_mode(user_id: str, mode: str) -> dict:
    normalized = (mode or "").strip().lower()
    if normalized not in ("coach", "user"):
        return {"user_id": user_id, "ok": False, "error": "mode 只支持 coach 或 user"}
    patch = {"planning": {"mode": normalized}}
    result = update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))
    if not result.get("ok"):
        return result
    return {"user_id": user_id, "ok": True, "mode": normalized}


def get_training_planning_mode(user_id: str) -> dict:
    profile = get_user_profile(user_id).get("profile", {})
    mode = ((profile.get("planning") or {}).get("mode") or "").strip().lower() or "coach"
    if mode not in ("coach", "user"):
        mode = "coach"
    return {"user_id": user_id, "ok": True, "mode": mode}


def save_weekly_training_plan(user_id: str, week_start_date: str, plan_json: str, source: str = "") -> dict:
    try:
        plan = json.loads(plan_json) if plan_json else {}
    except Exception as e:
        return {"user_id": user_id, "ok": False, "error": f"plan_json 不是合法 JSON: {e}"}
    if not isinstance(plan, dict):
        return {"user_id": user_id, "ok": False, "error": "plan_json 必须是 JSON object"}

    sessions = plan.get("sessions")
    if sessions is None:
        sessions = []
    if not isinstance(sessions, list):
        return {"user_id": user_id, "ok": False, "error": "sessions 必须是数组"}

    normalized_source = (source or plan.get("source") or "").strip().lower()
    if normalized_source and normalized_source not in ("coach", "user"):
        normalized_source = ""

    plan_record = {
        "week_start": week_start_date,
        "source": normalized_source or get_training_planning_mode(user_id).get("mode", "coach"),
        "sessions": sessions,
    }

    patch = {"planning": {"current_week_plan": plan_record}}
    result = update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))
    if not result.get("ok"):
        return result

    return {
        "user_id": user_id,
        "ok": True,
        "week_start": week_start_date,
        "source": plan_record["source"],
        "sessions_count": len(sessions),
    }


def get_weekly_training_plan(user_id: str, date: str = "") -> dict:
    query_date = date or datetime.now().strftime("%Y-%m-%d")
    week_start = _get_week_start(query_date)
    profile = get_user_profile(user_id).get("profile", {})
    planning = profile.get("planning") or {}
    plan = planning.get("current_week_plan") or {}
    if plan.get("week_start") != week_start:
        return {"user_id": user_id, "ok": True, "week_start": week_start, "exists": False, "plan": {}}
    return {"user_id": user_id, "ok": True, "week_start": week_start, "exists": True, "plan": plan}


def record_training_adherence(
    user_id: str,
    date: str,
    action: str,
    planned_session_id: str = "",
    notes: str = "",
    actual_json: str = "",
) -> dict:
    normalized_action = (action or "").strip().lower()
    if normalized_action not in ("done", "missed", "skipped", "extra", "modified"):
        return {"user_id": user_id, "ok": False, "error": "action 不支持,可选 done/missed/skipped/extra/modified"}

    actual = {}
    if actual_json:
        try:
            actual = json.loads(actual_json)
        except Exception:
            actual = {"raw": actual_json}

    profile = get_user_profile(user_id).get("profile", {})
    planning = profile.get("planning") or {}
    log = planning.get("adherence_log") or []
    if not isinstance(log, list):
        log = []

    entry = {
        "date": date,
        "action": normalized_action,
        "planned_session_id": planned_session_id,
        "notes": notes,
        "actual": actual,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    log.append(entry)

    patch = {"planning": {"adherence_log": log}}
    result = update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))
    if not result.get("ok"):
        return result
    return {"user_id": user_id, "ok": True, "entry": entry, "log_size": len(log)}


def adjust_weekly_training_plan(user_id: str, date: str = "", strategy: str = "simple") -> dict:
    query_date = date or datetime.now().strftime("%Y-%m-%d")
    week_start = _get_week_start(query_date)
    profile = get_user_profile(user_id).get("profile", {})
    planning = profile.get("planning") or {}
    plan = planning.get("current_week_plan") or {}
    if plan.get("week_start") != week_start:
        return {"user_id": user_id, "ok": False, "error": "本周没有已保存的周计划,无法调整", "week_start": week_start}

    sessions = plan.get("sessions") or []
    if not isinstance(sessions, list):
        sessions = []

    log = planning.get("adherence_log") or []
    if not isinstance(log, list):
        log = []

    week_dates = set(_get_week_dates(week_start))
    week_log = [e for e in log if isinstance(e, dict) and e.get("date") in week_dates]

    id_to_idx: dict[str, int] = {}
    for i, s in enumerate(sessions):
        if isinstance(s, dict) and s.get("id"):
            id_to_idx[str(s["id"])] = i

    for e in week_log:
        action = e.get("action")
        sid = str(e.get("planned_session_id") or "")
        if action in ("done", "missed", "skipped") and sid and sid in id_to_idx:
            sessions[id_to_idx[sid]]["status"] = action
            if e.get("notes"):
                sessions[id_to_idx[sid]]["notes"] = e.get("notes")
        if action == "extra":
            extra_id = f"extra-{e.get('date','')}-{len([s for s in sessions if isinstance(s, dict) and str(s.get('id','')).startswith('extra-')]) + 1}"
            sessions.append(
                {
                    "id": extra_id,
                    "name": e.get("notes") or "加练",
                    "planned_date": e.get("date"),
                    "status": "extra",
                }
            )

    carry_over: list[dict] = []
    for s in sessions:
        if not isinstance(s, dict):
            continue
        if s.get("status") in ("missed", "skipped"):
            target_date = _find_next_available_date_in_week(week_start, query_date, sessions)
            if target_date:
                s["planned_date"] = target_date
                s["status"] = "planned"
            else:
                carry_over.append({"id": s.get("id"), "name": s.get("name")})

    plan["sessions"] = sessions
    patch = {
        "planning": {
            "current_week_plan": plan,
            "carry_over": carry_over,
            "last_adjusted_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
    }
    result = update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))
    if not result.get("ok"):
        return result
    return {"user_id": user_id, "ok": True, "week_start": week_start, "strategy": strategy, "carry_over": carry_over, "plan": plan}


def save_rehab_plan(user_id: str, plan_json: str) -> dict:
    try:
        plan = json.loads(plan_json) if plan_json else {}
    except Exception as e:
        return {"user_id": user_id, "ok": False, "error": f"plan_json 不是合法 JSON: {e}"}
    if not isinstance(plan, dict):
        return {"user_id": user_id, "ok": False, "error": "plan_json 必须是 JSON object"}

    patch = {"rehab": {"plan": plan}}
    result = update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))
    if not result.get("ok"):
        return result
    return {"user_id": user_id, "ok": True, "active": bool((plan.get("active") if "active" in plan else True))}


def get_rehab_plan(user_id: str) -> dict:
    profile = get_user_profile(user_id).get("profile", {})
    rehab = profile.get("rehab") or {}
    plan = rehab.get("plan") or {}
    exists = bool(plan)
    active = bool(plan.get("active") if isinstance(plan, dict) and "active" in plan else exists)
    return {"user_id": user_id, "ok": True, "exists": exists, "active": active, "plan": plan}


def get_today_rehab_tasks(user_id: str, date: str = "") -> dict:
    query_date = date or datetime.now().strftime("%Y-%m-%d")
    plan_info = get_rehab_plan(user_id)
    if not plan_info.get("exists") or not plan_info.get("active"):
        return {"user_id": user_id, "ok": True, "date": query_date, "active": False, "tasks": []}

    plan = plan_info.get("plan") or {}
    daily = plan.get("daily") or []
    if isinstance(daily, list) and daily:
        return {"user_id": user_id, "ok": True, "date": query_date, "active": True, "mode": "daily", "tasks": daily}

    sessions = plan.get("sessions") or []
    if not isinstance(sessions, list) or not sessions:
        return {"user_id": user_id, "ok": True, "date": query_date, "active": True, "mode": "empty", "tasks": []}

    try:
        weekday_num = datetime.strptime(query_date, "%Y-%m-%d").date().isoweekday()
    except Exception:
        weekday_num = datetime.now().date().isoweekday()
    idx = (weekday_num - 1) % len(sessions)
    return {"user_id": user_id, "ok": True, "date": query_date, "active": True, "mode": "rotating", "tasks": [sessions[idx]]}


def record_medical_profile(user_id: str, conditions: str = "", medications: str = "", allergies: str = "") -> dict:
    patch = {"medical": {"conditions": conditions, "medications": medications, "allergies": allergies}}
    return update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))


def record_personality_profile(user_id: str, traits: str = "", stress_profile: str = "", preferences: str = "") -> dict:
    patch = {"personality": {"traits": traits, "stress_profile": stress_profile, "preferences": preferences}}
    return update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))


def record_training_style(user_id: str, style: str = "", likes: str = "", dislikes: str = "") -> dict:
    patch = {"training_style": {"style": style, "likes": likes, "dislikes": dislikes}}
    return update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))


def record_routine_preferences(
    user_id: str,
    workout_time_hhmm: str = "",
    breakfast_time_hhmm: str = "",
    lunch_time_hhmm: str = "",
    dinner_time_hhmm: str = "",
    timezone: str = "Asia/Shanghai",
) -> dict:
    """记录用户训练/用餐偏好时间(用于提前推送)。

    Args:
        user_id: 用户ID(飞书私聊场景可用 open_id)
        workout_time_hhmm: 训练时间,如 "19:00"
        breakfast_time_hhmm: 早餐时间,如 "08:00"
        lunch_time_hhmm: 午餐时间,如 "12:00"
        dinner_time_hhmm: 晚餐时间,如 "19:00"
        timezone: 时区,默认 Asia/Shanghai
    """
    patch = {
        "routine": {
            "timezone": timezone,
            "workout_time_hhmm": workout_time_hhmm,
            "meal_times_hhmm": {
                "breakfast": breakfast_time_hhmm,
                "lunch": lunch_time_hhmm,
                "dinner": dinner_time_hhmm,
            },
        }
    }
    return update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))


def get_routine_preferences(user_id: str) -> dict:
    profile = get_user_profile(user_id).get("profile", {})
    routine = profile.get("routine") or {}
    if not isinstance(routine, dict):
        routine = {}
    meal_times = routine.get("meal_times_hhmm") or {}
    if not isinstance(meal_times, dict):
        meal_times = {}
    return {
        "user_id": user_id,
        "ok": True,
        "timezone": routine.get("timezone") or "Asia/Shanghai",
        "workout_time_hhmm": routine.get("workout_time_hhmm") or "",
        "meal_times_hhmm": {
            "breakfast": meal_times.get("breakfast") or "",
            "lunch": meal_times.get("lunch") or "",
            "dinner": meal_times.get("dinner") or "",
        },
    }


def list_profile_users(limit: int = 500) -> dict:
    """列出本地 profiles 目录下的用户ID(用于定时推送扫描)。"""
    base_dir = _get_profile_path("default").parent
    if not base_dir.exists():
        return {"ok": True, "users": []}
    users = []
    for p in base_dir.glob("*.json"):
        if len(users) >= int(limit):
            break
        users.append(p.stem)
    return {"ok": True, "users": users}


def record_push_sent(user_id: str, date: str, kind: str) -> dict:
    """记录某天某类推送已发送,用于去重。

    kind 示例: workout_pre, breakfast_pre, lunch_pre, dinner_pre
    """
    if not date:
        date = datetime.now().strftime("%Y-%m-%d")
    kind = (kind or "").strip()
    if not kind:
        return {"user_id": user_id, "ok": False, "error": "kind 不能为空"}

    profile = get_user_profile(user_id).get("profile", {})
    push_log = profile.get("push_log") or {}
    if not isinstance(push_log, dict):
        push_log = {}
    day = push_log.get(date) or []
    if not isinstance(day, list):
        day = []
    if kind not in day:
        day.append(kind)
    push_log[date] = day
    patch = {"push_log": push_log}
    res = update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))
    if not res.get("ok"):
        return res
    return {"user_id": user_id, "ok": True, "date": date, "kind": kind}


def was_push_sent(user_id: str, date: str, kind: str) -> dict:
    if not date:
        date = datetime.now().strftime("%Y-%m-%d")
    kind = (kind or "").strip()
    profile = get_user_profile(user_id).get("profile", {})
    push_log = profile.get("push_log") or {}
    if not isinstance(push_log, dict):
        push_log = {}
    day = push_log.get(date) or []
    if not isinstance(day, list):
        day = []
    return {"user_id": user_id, "ok": True, "date": date, "kind": kind, "sent": kind in day}


def get_due_pushes(user_id: str, now_yyyymmdd_hhmm: str, lead_minutes: int = 10) -> dict:
    """计算该用户在给定时刻是否需要推送(提前 lead_minutes 分钟)。

    Returns:
        pushes: [{"kind":"workout_pre","target_time":"19:00"} ...]
    """
    try:
        now_dt = datetime.strptime(now_yyyymmdd_hhmm, "%Y-%m-%d %H:%M")
    except Exception:
        now_dt = datetime.now()
    today = now_dt.strftime("%Y-%m-%d")
    now_minutes = now_dt.hour * 60 + now_dt.minute
    lead = int(lead_minutes)
    prefs = get_routine_preferences(user_id)
    meal_times = (prefs.get("meal_times_hhmm") or {}) if isinstance(prefs, dict) else {}
    pushes = []

    def _check(kind: str, hhmm: str):
        if not hhmm or ":" not in hhmm:
            return
        try:
            h, m = hhmm.split(":", 1)
            target = int(h) * 60 + int(m)
        except Exception:
            return
        if now_minutes == max(0, target - lead):
            if not was_push_sent(user_id, today, kind).get("sent"):
                pushes.append({"kind": kind, "target_time": hhmm})

    _check("workout_pre", prefs.get("workout_time_hhmm") or "")
    _check("breakfast_pre", meal_times.get("breakfast") or "")
    _check("lunch_pre", meal_times.get("lunch") or "")
    _check("dinner_pre", meal_times.get("dinner") or "")

    return {"user_id": user_id, "ok": True, "date": today, "now": now_dt.strftime("%Y-%m-%d %H:%M"), "pushes": pushes}

def save_daily_plan(
    user_id: str,
    date: str,
    training_plan_json: str = "",
    nutrition_plan_json: str = "",
    rehab_plan_json: str = "",
    source: str = "",
    status: str = "planned",
    notes: str = "",
) -> dict:
    try:
        training_plan = json.loads(training_plan_json) if training_plan_json else {}
    except Exception:
        training_plan = {"raw": training_plan_json}
    try:
        nutrition_plan = json.loads(nutrition_plan_json) if nutrition_plan_json else {}
    except Exception:
        nutrition_plan = {"raw": nutrition_plan_json}
    try:
        rehab_plan = json.loads(rehab_plan_json) if rehab_plan_json else {}
    except Exception:
        rehab_plan = {"raw": rehab_plan_json}

    normalized_source = (source or "").strip().lower()
    if normalized_source and normalized_source not in ("coach", "user"):
        normalized_source = ""

    normalized_status = (status or "").strip().lower() or "planned"
    if normalized_status not in ("planned", "updated", "final"):
        return {"user_id": user_id, "ok": False, "error": "status 仅支持 planned/updated/final"}

    profile = get_user_profile(user_id).get("profile", {})
    daily_plans = profile.get("daily_plans") or {}
    if not isinstance(daily_plans, dict):
        daily_plans = {}

    existing = daily_plans.get(date) or {}
    container = _normalize_daily_plan_container(date, existing)

    entry = {
        "date": date,
        "source": normalized_source,
        "status": normalized_status,
        "training": training_plan,
        "nutrition": nutrition_plan,
        "rehab": rehab_plan,
        "notes": notes,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    entry["version"] = len(container["versions"]) + 1

    container["versions"].append(entry)
    container["latest"] = entry
    if normalized_status == "final":
        container["final"] = entry

    daily_plans[date] = container

    daily_plans = _cap_daily_plans(daily_plans, max_days=int(os.getenv("PROLIFT_DAILY_PLANS_MAX") or 120))
    patch = {"daily_plans": daily_plans, "schema_version": 1}
    return update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))


def get_daily_plan(user_id: str, date: str = "") -> dict:
    query_date = date or datetime.now().strftime("%Y-%m-%d")
    profile = get_user_profile(user_id).get("profile", {})
    daily_plans = profile.get("daily_plans") or {}
    if not isinstance(daily_plans, dict):
        daily_plans = {}
    raw = daily_plans.get(query_date) or {}
    exists = bool(raw)
    if not exists:
        return {"user_id": user_id, "ok": True, "date": query_date, "exists": False, "plan": {}}

    container = _normalize_daily_plan_container(query_date, raw)
    return {
        "user_id": user_id,
        "ok": True,
        "date": query_date,
        "exists": True,
        "plan": container,
        "latest": container.get("latest") or {},
        "final": container.get("final") or {},
        "versions_count": len(container.get("versions") or []),
    }


def list_recent_daily_plans(user_id: str, days: int = 7) -> dict:
    profile = get_user_profile(user_id).get("profile", {})
    daily_plans = profile.get("daily_plans") or {}
    if not isinstance(daily_plans, dict):
        daily_plans = {}

    items = []
    for _, plan in daily_plans.items():
        if not isinstance(plan, dict):
            continue
        date_key = str(plan.get("date") or "")
        container = _normalize_daily_plan_container(date_key, plan)
        latest = container.get("latest") or {}
        items.append(
            {
                "date": date_key,
                "latest_status": latest.get("status", ""),
                "latest_source": latest.get("source", ""),
                "versions_count": len(container.get("versions") or []),
                "has_final": bool(container.get("final")),
                "latest_created_at": latest.get("created_at", ""),
            }
        )
    items.sort(key=lambda x: x.get("date", ""), reverse=True)
    return {"user_id": user_id, "ok": True, "days": int(days), "plans": items[: int(days)]}


def record_wearable_snapshot(user_id: str, date: str = "", data_type: str = "daily_summary") -> dict:
    query_date = date or datetime.now().strftime("%Y-%m-%d")
    try:
        from tools.health_data import get_health_data
    except Exception as e:
        return {"user_id": user_id, "ok": False, "error": f"无法导入 get_health_data: {e}"}

    snapshot = get_health_data(user_id=user_id, data_type=data_type)

    profile = get_user_profile(user_id).get("profile", {})
    daily_plans = profile.get("daily_plans") or {}
    if not isinstance(daily_plans, dict):
        daily_plans = {}

    raw = daily_plans.get(query_date) or {}
    container = _normalize_daily_plan_container(query_date, raw)
    latest = container.get("latest") or {}
    wearable = latest.get("wearable") or {}
    if not isinstance(wearable, dict):
        wearable = {}
    wearable[str(data_type)] = snapshot
    latest["wearable"] = wearable
    container["latest"] = latest
    if container.get("final") and container.get("final") == container.get("latest"):
        container["final"] = latest
    if container.get("versions"):
        container["versions"][-1] = latest
    daily_plans[query_date] = container

    daily_plans = _cap_daily_plans(daily_plans, max_days=int(os.getenv("PROLIFT_DAILY_PLANS_MAX") or 120))
    patch = {"daily_plans": daily_plans, "schema_version": 1}
    result = update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))
    if not result.get("ok"):
        return result
    return {"user_id": user_id, "ok": True, "date": query_date, "data_type": data_type, "snapshot": snapshot}


###############################################################################
# ========================  P0: 1RM / PR 历史  ================================
###############################################################################


def record_personal_record(
    user_id: str,
    exercise: str,
    weight_kg: float,
    reps: int = 1,
    date: str = "",
    is_competition: bool = False,
    notes: str = "",
) -> dict:
    """记录用户某个动作的个人最好成绩(PR)。

    每次调用都追加到该动作的 PR 时间线,不会覆盖历史记录。
    Coach 在"等级更新触发"时会用 get_personal_records 对比新旧成绩。

    Args:
        user_id: 用户ID
        exercise: 动作名称,如 "深蹲"/"卧推"/"硬拉"/"抓举"/"挺举"
        weight_kg: 完成重量(kg)
        reps: 完成次数,默认 1(即 1RM)
        date: 日期 YYYY-MM-DD,为空则默认今天
        is_competition: 是否比赛成绩
        notes: 备注(如 "有腰带"/"裸装")

    Returns:
        包含更新后该动作 PR 列表和 estimated_1rm 的字典
    """
    record_date = date or datetime.now().strftime("%Y-%m-%d")

    # 估算 1RM (Epley)
    if reps <= 0 or weight_kg <= 0:
        return {"user_id": user_id, "ok": False, "error": "weight_kg 和 reps 必须 > 0"}
    estimated_1rm = weight_kg if reps == 1 else round(weight_kg * (1 + reps / 30), 1)

    entry = {
        "date": record_date,
        "weight_kg": float(weight_kg),
        "reps": int(reps),
        "estimated_1rm": estimated_1rm,
        "is_competition": bool(is_competition),
        "notes": notes,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }

    profile = get_user_profile(user_id).get("profile", {})
    pr_records = profile.get("personal_records") or {}
    if not isinstance(pr_records, dict):
        pr_records = {}

    exercise_key = exercise.strip()
    history = pr_records.get(exercise_key) or []
    if not isinstance(history, list):
        history = []
    history.append(entry)
    # 只保留最近 50 条
    history = history[-50:]
    pr_records[exercise_key] = history

    patch = {"personal_records": pr_records}
    result = update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))
    if not result.get("ok"):
        return result

    # 找出该动作历史最高 1RM
    best = max(history, key=lambda x: x.get("estimated_1rm", 0))
    return {
        "user_id": user_id,
        "ok": True,
        "exercise": exercise_key,
        "new_entry": entry,
        "all_time_best_1rm": best.get("estimated_1rm"),
        "all_time_best_date": best.get("date"),
        "total_records": len(history),
    }


def get_personal_records(user_id: str, exercise: str = "") -> dict:
    """获取用户的 PR 历史记录。

    Args:
        user_id: 用户ID
        exercise: 动作名称,为空则返回所有动作的 PR 摘要

    Returns:
        如果指定了 exercise,返回该动作的完整时间线;
        否则返回每个动作的最高 1RM 摘要
    """
    profile = get_user_profile(user_id).get("profile", {})
    pr_records = profile.get("personal_records") or {}
    if not isinstance(pr_records, dict):
        pr_records = {}

    if exercise and exercise.strip():
        exercise_key = exercise.strip()
        history = pr_records.get(exercise_key) or []
        if not history:
            return {"user_id": user_id, "ok": True, "exercise": exercise_key, "exists": False, "history": []}
        best = max(history, key=lambda x: x.get("estimated_1rm", 0))
        return {
            "user_id": user_id,
            "ok": True,
            "exercise": exercise_key,
            "exists": True,
            "best_1rm": best.get("estimated_1rm"),
            "best_date": best.get("date"),
            "history": history,
        }

    # 所有动作摘要
    summary = {}
    for ex, history in pr_records.items():
        if not isinstance(history, list) or not history:
            continue
        best = max(history, key=lambda x: x.get("estimated_1rm", 0))
        latest = history[-1]
        summary[ex] = {
            "best_1rm": best.get("estimated_1rm"),
            "best_date": best.get("date"),
            "latest_1rm": latest.get("estimated_1rm"),
            "latest_date": latest.get("date"),
            "total_records": len(history),
        }
    return {"user_id": user_id, "ok": True, "exercises": summary}


###############################################################################
# =====================  P0: 体重 / 体测趋势  ================================
###############################################################################


def record_body_metrics(
    user_id: str,
    date: str = "",
    weight_kg: float = 0,
    body_fat_pct: float = 0,
    waist_cm: float = 0,
    notes: str = "",
) -> dict:
    """记录一次体测数据(体重/体脂/腰围)。

    每次调用追加到时间线,最多保留 365 条。
    Nutrition 和 Coach 用 get_body_metrics_trend 分析趋势。

    Args:
        user_id: 用户ID
        date: 日期 YYYY-MM-DD,为空则默认今天
        weight_kg: 体重(kg),0 表示本次不记录
        body_fat_pct: 体脂率(%),0 表示本次不记录
        waist_cm: 腰围(cm),0 表示本次不记录
        notes: 备注(如 "晨起空腹"/"训练后")

    Returns:
        包含本次记录和最近趋势摘要的字典
    """
    record_date = date or datetime.now().strftime("%Y-%m-%d")

    entry = {"date": record_date, "created_at": datetime.now().strftime("%Y-%m-%d %H:%M")}
    if weight_kg > 0:
        entry["weight_kg"] = round(float(weight_kg), 1)
    if body_fat_pct > 0:
        entry["body_fat_pct"] = round(float(body_fat_pct), 1)
    if waist_cm > 0:
        entry["waist_cm"] = round(float(waist_cm), 1)
    if notes:
        entry["notes"] = notes

    if len(entry) <= 2:  # 只有 date 和 created_at
        return {"user_id": user_id, "ok": False, "error": "至少需要填写 weight_kg / body_fat_pct / waist_cm 之一"}

    profile = get_user_profile(user_id).get("profile", {})
    metrics = profile.get("body_metrics") or []
    if not isinstance(metrics, list):
        metrics = []
    metrics.append(entry)
    metrics = metrics[-365:]

    patch = {"body_metrics": metrics}
    result = update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))
    if not result.get("ok"):
        return result
    return {"user_id": user_id, "ok": True, "entry": entry, "total_records": len(metrics)}


def get_body_metrics_trend(user_id: str, days: int = 30) -> dict:
    """获取体测趋势数据。

    Args:
        user_id: 用户ID
        days: 查看最近多少天,默认 30

    Returns:
        包含时间线、趋势方向和统计摘要的字典
    """
    profile = get_user_profile(user_id).get("profile", {})
    metrics = profile.get("body_metrics") or []
    if not isinstance(metrics, list):
        metrics = []

    if not metrics:
        return {"user_id": user_id, "ok": True, "exists": False, "timeline": [], "summary": {}}

    # 取最近 N 天
    cutoff = (datetime.now().date() - __import__("datetime").timedelta(days=days)).strftime("%Y-%m-%d")
    recent = [m for m in metrics if isinstance(m, dict) and m.get("date", "") >= cutoff]
    if not recent:
        recent = metrics[-5:]  # 至少返回最近 5 条

    # 计算趋势
    weights = [m["weight_kg"] for m in recent if "weight_kg" in m]
    summary = {}
    if len(weights) >= 2:
        summary["weight_first"] = weights[0]
        summary["weight_latest"] = weights[-1]
        summary["weight_change_kg"] = round(weights[-1] - weights[0], 1)
        summary["weight_trend"] = "下降" if weights[-1] < weights[0] - 0.3 else "上升" if weights[-1] > weights[0] + 0.3 else "平稳"
        summary["weight_avg"] = round(sum(weights) / len(weights), 1)
    elif len(weights) == 1:
        summary["weight_latest"] = weights[0]
        summary["weight_trend"] = "数据不足"

    fats = [m["body_fat_pct"] for m in recent if "body_fat_pct" in m]
    if len(fats) >= 2:
        summary["bf_first"] = fats[0]
        summary["bf_latest"] = fats[-1]
        summary["bf_change"] = round(fats[-1] - fats[0], 1)

    return {"user_id": user_id, "ok": True, "exists": True, "days": days, "timeline": recent, "summary": summary}


###############################################################################
# ====================  P1: 训练周期历史归档  =================================
###############################################################################


def archive_training_cycle(user_id: str, review_notes: str = "") -> dict:
    """将当前训练周期归档到 cycle_history,并清空 training_cycle。

    在开始新周期前调用。Planner/Coach 可用 get_cycle_history 回顾往期。

    Args:
        user_id: 用户ID
        review_notes: 周期回顾(效果怎么样、学到什么)

    Returns:
        归档结果
    """
    profile = get_user_profile(user_id).get("profile", {})
    current = profile.get("training_cycle") or {}
    if not current or not current.get("start_date"):
        return {"user_id": user_id, "ok": False, "error": "没有活跃的训练周期可归档"}

    current["archived_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    if review_notes:
        current["review_notes"] = review_notes

    history = profile.get("cycle_history") or []
    if not isinstance(history, list):
        history = []
    history.append(current)
    history = history[-20:]  # 保留最近 20 个周期

    patch = {
        "cycle_history": history,
        "training_cycle": {},  # 清空当前周期
    }
    result = update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))
    if not result.get("ok"):
        return result
    return {
        "user_id": user_id,
        "ok": True,
        "archived_cycle": current.get("type", ""),
        "archived_goal": current.get("goal", ""),
        "total_archived": len(history),
    }


def get_cycle_history(user_id: str, limit: int = 5) -> dict:
    """获取历史训练周期列表。

    Args:
        user_id: 用户ID
        limit: 返回最近几个周期,默认 5

    Returns:
        包含历史周期列表的字典
    """
    profile = get_user_profile(user_id).get("profile", {})
    history = profile.get("cycle_history") or []
    if not isinstance(history, list):
        history = []
    recent = history[-int(limit):]
    recent.reverse()
    return {"user_id": user_id, "ok": True, "total": len(history), "cycles": recent}


###############################################################################
# ====================  P1: 动作偏好黑白名单  =================================
###############################################################################


def record_exercise_preference(
    user_id: str,
    exercise: str,
    preference: str,
    reason: str = "",
) -> dict:
    """记录用户对特定动作的偏好。

    Planner 出计划时会读取偏好列表,避免推荐用户讨厌或有伤病禁忌的动作。

    Args:
        user_id: 用户ID
        exercise: 动作名称,如 "罗马尼亚硬拉"/"史密斯深蹲"
        preference: "prefer"(喜欢) / "avoid"(不喜欢) / "ban"(伤病禁忌,绝对不做)
        reason: 原因(如 "膝盖不舒服"/"感觉发力不对"/"更喜欢哑铃版本")

    Returns:
        更新后的偏好列表
    """
    normalized = (preference or "").strip().lower()
    if normalized not in ("prefer", "avoid", "ban"):
        return {"user_id": user_id, "ok": False, "error": "preference 只支持 prefer/avoid/ban"}

    exercise_key = exercise.strip()
    if not exercise_key:
        return {"user_id": user_id, "ok": False, "error": "exercise 不能为空"}

    profile = get_user_profile(user_id).get("profile", {})
    prefs = profile.get("exercise_preferences") or {}
    if not isinstance(prefs, dict):
        prefs = {}

    prefs[exercise_key] = {
        "preference": normalized,
        "reason": reason,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }

    patch = {"exercise_preferences": prefs}
    result = update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))
    if not result.get("ok"):
        return result
    return {"user_id": user_id, "ok": True, "exercise": exercise_key, "preference": normalized}


def get_exercise_preferences(user_id: str) -> dict:
    """获取用户的动作偏好列表(分类为 prefer/avoid/ban)。

    Args:
        user_id: 用户ID

    Returns:
        按 prefer/avoid/ban 分类的动作列表
    """
    profile = get_user_profile(user_id).get("profile", {})
    prefs = profile.get("exercise_preferences") or {}
    if not isinstance(prefs, dict):
        prefs = {}

    grouped = {"prefer": [], "avoid": [], "ban": []}
    for ex, info in prefs.items():
        if not isinstance(info, dict):
            continue
        cat = info.get("preference", "avoid")
        if cat not in grouped:
            cat = "avoid"
        grouped[cat].append({"exercise": ex, "reason": info.get("reason", "")})

    return {"user_id": user_id, "ok": True, "preferences": grouped}


###############################################################################
# ====================  P2: 饮食执行记录  ====================================
###############################################################################


def record_meal(
    user_id: str,
    date: str = "",
    meal_type: str = "",
    description: str = "",
    estimated_calories: int = 0,
    protein_g: float = 0,
    carb_g: float = 0,
    fat_g: float = 0,
    notes: str = "",
) -> dict:
    """记录一餐饮食。

    Nutrition 用于对比计划 vs 实际摄入,Coach 用于偏差检测。

    Args:
        user_id: 用户ID
        date: 日期 YYYY-MM-DD,为空则默认今天
        meal_type: 餐别,"breakfast"/"lunch"/"dinner"/"snack"/"post_workout"/"other"
        description: 饮食描述,如 "鸡胸肉200g+米饭150g+西兰花"
        estimated_calories: 估算热量(kcal),0 表示未估算
        protein_g: 蛋白质(g)
        carb_g: 碳水(g)
        fat_g: 脂肪(g)
        notes: 备注

    Returns:
        当日饮食汇总
    """
    record_date = date or datetime.now().strftime("%Y-%m-%d")
    normalized_type = (meal_type or "other").strip().lower()

    entry = {
        "meal_type": normalized_type,
        "description": description,
        "time": datetime.now().strftime("%H:%M"),
    }
    if estimated_calories > 0:
        entry["calories"] = int(estimated_calories)
    if protein_g > 0:
        entry["protein_g"] = round(float(protein_g), 1)
    if carb_g > 0:
        entry["carb_g"] = round(float(carb_g), 1)
    if fat_g > 0:
        entry["fat_g"] = round(float(fat_g), 1)
    if notes:
        entry["notes"] = notes

    profile = get_user_profile(user_id).get("profile", {})
    meal_log = profile.get("meal_log") or {}
    if not isinstance(meal_log, dict):
        meal_log = {}

    day_meals = meal_log.get(record_date) or []
    if not isinstance(day_meals, list):
        day_meals = []
    day_meals.append(entry)
    meal_log[record_date] = day_meals

    # 只保留最近 60 天
    meal_log = _cap_dict_by_key(meal_log, max_items=60)

    patch = {"meal_log": meal_log}
    result = update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))
    if not result.get("ok"):
        return result

    # 当日汇总
    day_total = _sum_day_meals(day_meals)
    return {"user_id": user_id, "ok": True, "date": record_date, "entry": entry, "day_total": day_total}


def get_nutrition_adherence(user_id: str, days: int = 7) -> dict:
    """获取最近几天的饮食执行情况汇总。

    Args:
        user_id: 用户ID
        days: 查看最近几天,默认 7

    Returns:
        每日热量/蛋白/碳水/脂肪汇总,以及与计划对比(如果有)
    """
    profile = get_user_profile(user_id).get("profile", {})
    meal_log = profile.get("meal_log") or {}
    if not isinstance(meal_log, dict):
        meal_log = {}
    daily_plans = profile.get("daily_plans") or {}
    if not isinstance(daily_plans, dict):
        daily_plans = {}

    cutoff = (datetime.now().date() - __import__("datetime").timedelta(days=days)).strftime("%Y-%m-%d")
    day_summaries = []

    for d in sorted(meal_log.keys(), reverse=True):
        if d < cutoff:
            break
        meals = meal_log[d]
        if not isinstance(meals, list):
            continue
        total = _sum_day_meals(meals)
        total["date"] = d
        total["meals_count"] = len(meals)

        # 对比计划
        plan = daily_plans.get(d)
        if isinstance(plan, dict) and plan.get("nutrition"):
            total["has_planned"] = True
        else:
            total["has_planned"] = False

        day_summaries.append(total)

    return {"user_id": user_id, "ok": True, "days": days, "daily": day_summaries[:days]}


###############################################################################
# =======================  P2: 补剂使用记录  ==================================
###############################################################################


def record_supplement(
    user_id: str,
    name: str,
    dosage: str = "",
    timing: str = "",
    start_date: str = "",
    status: str = "active",
) -> dict:
    """记录用户正在使用的补剂。

    Args:
        user_id: 用户ID
        name: 补剂名称,如 "肌酸"/"蛋白粉"/"咖啡因"/"鱼油"
        dosage: 用量,如 "5g/天"/"30g/次"/"200mg 训练前"
        timing: 服用时机,如 "训练前"/"训练后"/"晨起"/"随餐"
        start_date: 开始日期 YYYY-MM-DD,为空则默认今天
        status: "active"(在用) / "stopped"(已停) / "planned"(计划用)

    Returns:
        更新后的补剂列表
    """
    sup_name = name.strip()
    if not sup_name:
        return {"user_id": user_id, "ok": False, "error": "name 不能为空"}

    normalized_status = (status or "active").strip().lower()
    if normalized_status not in ("active", "stopped", "planned"):
        normalized_status = "active"

    profile = get_user_profile(user_id).get("profile", {})
    supplements = profile.get("supplements") or {}
    if not isinstance(supplements, dict):
        supplements = {}

    supplements[sup_name] = {
        "dosage": dosage,
        "timing": timing,
        "start_date": start_date or datetime.now().strftime("%Y-%m-%d"),
        "status": normalized_status,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }

    patch = {"supplements": supplements}
    result = update_user_profile(user_id, json.dumps(patch, ensure_ascii=False))
    if not result.get("ok"):
        return result

    active_count = sum(1 for s in supplements.values() if isinstance(s, dict) and s.get("status") == "active")
    return {"user_id": user_id, "ok": True, "supplement": sup_name, "status": normalized_status, "active_supplements": active_count}


def get_supplements(user_id: str) -> dict:
    """获取用户的补剂列表。

    Args:
        user_id: 用户ID

    Returns:
        按 active/stopped/planned 分类的补剂列表
    """
    profile = get_user_profile(user_id).get("profile", {})
    supplements = profile.get("supplements") or {}
    if not isinstance(supplements, dict):
        supplements = {}

    grouped = {"active": [], "stopped": [], "planned": []}
    for name, info in supplements.items():
        if not isinstance(info, dict):
            continue
        cat = info.get("status", "active")
        if cat not in grouped:
            cat = "active"
        grouped[cat].append({"name": name, **{k: v for k, v in info.items() if k != "status"}})

    return {"user_id": user_id, "ok": True, "supplements": grouped}


###############################################################################
# ========================  内部工具函数  =====================================
###############################################################################


def _sum_day_meals(meals: list) -> dict:
    """汇总一天的餐食数据"""
    total_cal = 0
    total_p = 0.0
    total_c = 0.0
    total_f = 0.0
    for m in meals:
        if not isinstance(m, dict):
            continue
        total_cal += m.get("calories", 0)
        total_p += m.get("protein_g", 0)
        total_c += m.get("carb_g", 0)
        total_f += m.get("fat_g", 0)
    return {
        "total_calories": total_cal,
        "total_protein_g": round(total_p, 1),
        "total_carb_g": round(total_c, 1),
        "total_fat_g": round(total_f, 1),
    }


def _cap_dict_by_key(d: dict, max_items: int = 60) -> dict:
    """按 key 排序保留最近 N 条"""
    items = sorted(d.items(), key=lambda x: str(x[0]), reverse=True)
    return dict(items[:max_items])


def _normalize_daily_plan_container(date: str, raw: dict) -> dict:
    if not isinstance(raw, dict):
        raw = {}
    if "versions" in raw:
        versions = raw.get("versions") or []
        if not isinstance(versions, list):
            versions = []
        latest = raw.get("latest") if isinstance(raw.get("latest"), dict) else (versions[-1] if versions else {})
        final = raw.get("final") if isinstance(raw.get("final"), dict) else {}
        return {"date": date, "versions": versions, "latest": latest, "final": final}

    if any(k in raw for k in ("training", "nutrition", "rehab", "status", "source", "created_at")):
        entry = dict(raw)
        entry.setdefault("date", date)
        entry.setdefault("status", entry.get("status") or "planned")
        entry.setdefault("version", 1)
        return {"date": date, "versions": [entry], "latest": entry, "final": entry if entry.get("status") == "final" else {}}

    return {"date": date, "versions": [], "latest": {}, "final": {}}

def _get_profile_path(user_id: str) -> Path:
    repo_root = Path(__file__).resolve().parents[1]
    safe_user_id = "".join(c for c in user_id if c.isalnum() or c in ("_", "-")) or "default"
    base_dir = Path(os.getenv("PROLIFT_PROFILE_DIR") or (repo_root / "memory" / "profiles"))
    return base_dir / f"{safe_user_id}.json"


def _deep_merge(base: dict, patch: dict) -> dict:
    merged = dict(base) if isinstance(base, dict) else {}
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = v
    return merged


def _parse_weekdays(raw: str) -> list[int]:
    if not raw:
        return []
    tokens = [t.strip() for t in raw.split(",") if t.strip()]
    mapping = {"mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6, "sun": 7}
    weekdays: list[int] = []
    for t in tokens:
        key = t.lower()
        if key.isdigit():
            n = int(key)
            if 1 <= n <= 7:
                weekdays.append(n)
            continue
        if key in mapping:
            weekdays.append(mapping[key])
    return sorted(set(weekdays))


def _get_week_start(date_str: str) -> str:
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
    except Exception:
        d = datetime.now().date()
    start = d.fromisocalendar(d.isocalendar().year, d.isocalendar().week, 1)
    return start.strftime("%Y-%m-%d")


def _get_week_dates(week_start_date: str) -> list[str]:
    try:
        start = datetime.strptime(week_start_date, "%Y-%m-%d").date()
    except Exception:
        start = datetime.now().date()
    return [(start.fromordinal(start.toordinal() + i)).strftime("%Y-%m-%d") for i in range(7)]


def _find_next_available_date_in_week(week_start_date: str, after_date: str, sessions: list) -> str:
    week_dates = _get_week_dates(week_start_date)
    used = set()
    for s in sessions:
        if isinstance(s, dict) and s.get("planned_date"):
            used.add(str(s["planned_date"]))
    try:
        after_dt = datetime.strptime(after_date, "%Y-%m-%d").date()
    except Exception:
        after_dt = datetime.now().date()
    for ds in week_dates:
        try:
            d = datetime.strptime(ds, "%Y-%m-%d").date()
        except Exception:
            continue
        if d <= after_dt:
            continue
        if ds in used:
            continue
        return ds
    return ""


def _cap_daily_plans(daily_plans: dict, max_days: int = 120) -> dict:
    if max_days <= 0:
        return {}
    items = []
    for d, plan in daily_plans.items():
        items.append((str(d), plan))
    items.sort(key=lambda x: x[0], reverse=True)
    capped = dict(items[:max_days])
    return capped
