"""ProLift Coach - 训练计算工具集

这些函数会被 veADK 自动注册为 Agent 可调用的 Tool。
函数签名和 docstring 会被模型读取,所以命名和注释要清晰。
"""

import math


def calculate_1rm(weight: float, reps: int) -> dict:
    """根据实际完成的重量和次数,用 Epley 公式估算 1RM(单次最大重量)。

    Args:
        weight: 实际完成的重量,单位 kg
        reps: 完成的次数,范围 1-30

    Returns:
        包含 estimated_1rm 和各百分比对应重量的字典
    """
    if reps <= 0 or weight <= 0:
        return {"error": "重量和次数必须大于0"}
    if reps == 1:
        one_rm = weight
    else:
        one_rm = weight * (1 + reps / 30)

    percentages = {}
    for pct in [100, 95, 90, 85, 80, 75, 70, 65, 60]:
        percentages[f"{pct}%"] = round(one_rm * pct / 100, 1)

    return {
        "estimated_1rm_kg": round(one_rm, 1),
        "formula": "Epley",
        "percentages": percentages,
    }


def rpe_to_percentage(rpe: float) -> dict:
    """将 RPE(自觉用力程度)转换为对应的 %1RM 范围。

    RPE 量表(修改版 Borg):
      10 = 力竭,一个都做不了了
      9  = 还能再做1个
      8  = 还能再做2个
      7  = 还能再做3个

    Args:
        rpe: RPE 值,范围 6-10,支持 0.5 步进(如 8.5)

    Returns:
        包含对应 %1RM 范围和训练建议的字典
    """
    rpe_chart = {
        10.0: {"pct_1rm": "100%", "reps_in_reserve": 0, "适用场景": "测试极限,比赛"},
        9.5: {"pct_1rm": "95-97%", "reps_in_reserve": 0.5, "适用场景": "力量峰值训练"},
        9.0: {"pct_1rm": "92-95%", "reps_in_reserve": 1, "适用场景": "大重量力量训练"},
        8.5: {"pct_1rm": "89-92%", "reps_in_reserve": 1.5, "适用场景": "力量训练主组"},
        8.0: {"pct_1rm": "85-89%", "reps_in_reserve": 2, "适用场景": "常规力量训练"},
        7.5: {"pct_1rm": "82-85%", "reps_in_reserve": 2.5, "适用场景": "力量/肌肥大过渡"},
        7.0: {"pct_1rm": "78-82%", "reps_in_reserve": 3, "适用场景": "肌肥大训练"},
        6.5: {"pct_1rm": "74-78%", "reps_in_reserve": 3.5, "适用场景": "轻松热身/技术训练"},
        6.0: {"pct_1rm": "70-74%", "reps_in_reserve": 4, "适用场景": "热身/恢复训练"},
    }

    rpe = round(rpe * 2) / 2  # 对齐到最近的 0.5
    rpe = max(6.0, min(10.0, rpe))

    result = rpe_chart.get(rpe, rpe_chart[8.0])
    return {"rpe": rpe, **result}


def calculate_training_volume(
    exercise: str,
    sets: int,
    reps: int,
    weight: float,
) -> dict:
    """计算单个动作的训练量(Volume = 组数 × 次数 × 重量)。

    Args:
        exercise: 动作名称,如 "深蹲"、"卧推"、"硬拉"
        sets: 组数
        reps: 每组次数
        weight: 每组重量(kg)

    Returns:
        包含总训练量和强度评估的字典
    """
    total_volume = sets * reps * weight
    total_reps = sets * reps

    if total_reps <= 15:
        intensity_zone = "力量区(低次数高重量)"
    elif total_reps <= 40:
        intensity_zone = "肌肥大区(中等次数中等重量)"
    else:
        intensity_zone = "耐力区(高次数低重量)"

    return {
        "exercise": exercise,
        "sets": sets,
        "reps_per_set": reps,
        "weight_kg": weight,
        "total_volume_kg": round(total_volume, 1),
        "total_reps": total_reps,
        "intensity_zone": intensity_zone,
    }


def calculate_tdee(
    weight_kg: float,
    height_cm: float,
    age: int,
    gender: str,
    activity_level: str,
) -> dict:
    """计算每日总能量消耗(TDEE),用于营养计划制定。

    Args:
        weight_kg: 体重(kg)
        height_cm: 身高(cm)
        age: 年龄(岁)
        gender: 性别,"male" 或 "female"
        activity_level: 活动水平,"sedentary"(久坐)/"light"(轻度)/"moderate"(中度)/"heavy"(重度)/"athlete"(运动员)

    Returns:
        包含 BMR、TDEE 和三大营养素建议的字典
    """
    # Mifflin-St Jeor 公式
    if gender.lower() in ("male", "男", "m"):
        bmr = 10 * weight_kg + 6.25 * height_cm - 5 * age + 5
    else:
        bmr = 10 * weight_kg + 6.25 * height_cm - 5 * age - 161

    multipliers = {
        "sedentary": 1.2,
        "light": 1.375,
        "moderate": 1.55,
        "heavy": 1.725,
        "athlete": 1.9,
    }
    multiplier = multipliers.get(activity_level.lower(), 1.55)
    tdee = bmr * multiplier

    # 力量训练者的宏量营养素建议
    protein_g = round(weight_kg * 1.8, 0)  # 1.8g/kg
    fat_g = round(weight_kg * 1.0, 0)  # 1.0g/kg
    remaining_cal = tdee - (protein_g * 4 + fat_g * 9)
    carb_g = round(max(remaining_cal / 4, 0), 0)

    return {
        "bmr_kcal": round(bmr),
        "tdee_kcal": round(tdee),
        "activity_multiplier": multiplier,
        "macros_recommendation": {
            "protein_g": protein_g,
            "fat_g": fat_g,
            "carb_g": carb_g,
            "protein_pct": round(protein_g * 4 / tdee * 100),
            "fat_pct": round(fat_g * 9 / tdee * 100),
            "carb_pct": round(carb_g * 4 / tdee * 100),
        },
        "note": "力量训练者建议蛋白质 1.6-2.2g/kg, 此处取 1.8g/kg",
    }


def calculate_sinclair(
    bodyweight_kg: float,
    total_kg: float,
    gender: str,
    cycle: str = "2021-2024",
    coefficient_a: float = 0.0,
    coefficient_b: float = 0.0,
) -> dict:
    """计算举重 Sinclair 系数与 Sinclair Total(按性别区分)。

    公式:
      若 体重 >= b: 系数 = 1
      否则: 系数 = 10^( a * ( log10(体重 / b) )^2 )
      Sinclair Total = 实际总成绩(total_kg) × 系数

    Args:
        bodyweight_kg: 运动员体重(kg)
        total_kg: 总成绩(kg)=抓举最好 + 挺举最好
        gender: 性别,"male"/"female"(也支持 "男"/"女")
        cycle: 系数周期,默认 "2021-2024"
        coefficient_a: 自定义 a 系数(可选,>0 时覆盖默认)
        coefficient_b: 自定义 b(最大体重)(可选,>0 时覆盖默认)

    Returns:
        包含 sinclair_coefficient 与 sinclair_total_kg 的字典
    """
    if bodyweight_kg <= 0 or total_kg <= 0:
        return {"error": "体重和总成绩必须大于0"}

    gender_key = (gender or "").strip().lower()
    if gender_key in ("男", "male", "m"):
        sex = "male"
    elif gender_key in ("女", "female", "f"):
        sex = "female"
    else:
        return {"error": "gender 仅支持 male/female/男/女"}

    cycles = {
        "2021-2024": {
            "male": {"a": 0.722762521, "b": 193.609},
            "female": {"a": 0.787004341, "b": 153.757},
        }
    }

    if coefficient_a > 0 and coefficient_b > 0:
        a = float(coefficient_a)
        b = float(coefficient_b)
        used_cycle = "custom"
    else:
        cycle_data = cycles.get((cycle or "").strip())
        if not cycle_data:
            return {
                "error": f"不支持的 cycle: {cycle}. 可用: {', '.join(cycles.keys())} 或传入 coefficient_a/coefficient_b",
            }
        a = cycle_data[sex]["a"]
        b = cycle_data[sex]["b"]
        used_cycle = cycle

    if bodyweight_kg >= b:
        coef = 1.0
    else:
        x = bodyweight_kg / b
        exponent = a * (math.log10(x) ** 2)
        coef = 10 ** exponent

    sinclair_total = total_kg * coef
    return {
        "gender": sex,
        "cycle": used_cycle,
        "coefficient_a": a,
        "coefficient_b": b,
        "bodyweight_kg": round(bodyweight_kg, 3),
        "total_kg": round(total_kg, 3),
        "sinclair_coefficient": round(coef, 6),
        "sinclair_total_kg": round(sinclair_total, 3),
    }
