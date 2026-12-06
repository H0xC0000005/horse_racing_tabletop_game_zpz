"""助手整理的首版卡牌、角色、养成与示范赛道数据。"""

# Prototype balance values live here; the original paper design stays separate.
BALANCE_VERSION = "0.7.7-情境引导与出闸配速"
CURVE_HIT_LOSS = 1
OVERFLOW_DAMAGE = 3
LANE_DAMAGE_COST = 2
OPENING_SHIFT_LAST_ROUND = 3
OPENING_SHIFT_PER_ROUND = 4
OPENING_SHIFT_LANES_PER_GRID = 2
INDEPENDENT_ROOT_RATE = 2
INDEPENDENT_ROOT_MAX_BONUS = 2
PACER_SPEED_RANGE = (5, 7)
PACER_FINAL_BONUS = 1
PACER_MAX_SPEED = 8

RACE_MEETING = {
    "course_name": "荃湾竞马场",
    "race_name": "荃湾春季锦标",
    "surface": "草地", "distance_m": 1800,
    "direction_label": "左周（逆时针）",
    "season": "春", "weather": "晴", "going": "稍重",
    "track_note": "雨后放晴，部分内栏仍湿软",
    "fictional": True,
}


def _speed(card_id, name, speed, dice):
    return {
        "id": card_id,
        "name": name,
        "kind": "speed",
        "speed": speed,
        "dice": dice,
        "description": f"固定前进 {speed} 格。牌面额外骰 {dice} 颗。",
    }


def _lane(card_id, name, lane, dice):
    return {
        "id": card_id,
        "name": name,
        "kind": "lane",
        "lane": lane,
        "dice": dice,
        "description": f"向左或向右最多换 {lane} 道。牌面额外骰 {dice} 颗。",
    }


def _recover(card_id, name, heal):
    return {
        "id": card_id,
        "name": name,
        "kind": "recover",
        "retreat": 0,
        "heal": heal,
        "heal_other_card_decay": 1,
        "dice": 0,
        "description": f"原地存耐，基础回复 {heal} 点。每多执行一张其他牌，少回 1 点，最低为 0。不后退，不受后马占位限制。牌面额外骰 0 颗。",
    }


def _tolerance(card_id, name, capacity):
    return {
        "id": card_id,
        "name": name,
        "kind": "tolerance",
        "capacity": capacity,
        "dice": 0,
        "description": f"挂出后提供 {capacity} 个临时耐受空位。牌面额外骰 0 颗。",
    }


def _skill(card_id, name, color, description):
    return {
        "id": card_id,
        "name": name,
        "kind": "skill",
        "effect": card_id,
        "color": color,
        "dice": 0,
        "description": description,
    }


CARDS = {
    card["id"]: card
    for card in (
        _speed("S1", "速度 1", 1, 0),
        _speed("S2", "速度 2", 2, 0),
        _speed("S3", "速度 3", 3, 1),
        _speed("S4", "速度 4", 4, 2),
        _speed("S6", "速度 6", 6, 3),
        _lane("L1", "换线 1", 1, 1),
        _lane("L2", "换线 2", 2, 2),
        _recover("R1", "小幅存耐", 2),
        _recover("R2", "大幅存耐", 4),
        _tolerance("T2", "临时耐受 2", 2),
        _tolerance("T3", "临时耐受 3", 3),
        _speed("BB01", "长步速度", 7, 3),
        _speed("BB02", "稳步速度", 5, 1),
        _lane("BB03", "轻巧换线", 1, 0),
        _speed("BB04", "短步速度", 3, 0),
        _recover("BB05", "长息存耐", 5),
        _tolerance("BB06", "厚实耐受", 4),
        _recover("BB07", "整息存耐", 4),
        _speed("BB08", "从容短步", 3, 0),
        _skill(
            "U-BIG",
            "一鸣惊人",
            "yellow",
            "本轮最大的一张普通速度牌翻倍，同档自选。其余普通速度牌各加 1 格。",
        ),
        _skill(
            "U-SIDE",
            "借过一步",
            "yellow",
            "本轮至少选用一张普通速度或换线牌时，前进加 3 格，每张普通换线牌上限加 1 道。",
        ),
        _skill(
            "U-COOL",
            "从容不迫",
            "blue",
            "回复 4 点基础耐力。若轮初前方和后方 4 格内各有马，再回复 2 点，共 6 点。",
        ),
        _skill(
            "U-ENC",
            "再来一场",
            "blue",
            "回复 3 点基础耐力和 2 点已消耗的根性。本轮投入须先付得起，回复不开第二次加注。",
        ),
        _skill("Y01", "合拍加速", "yellow", "有普通速度牌时前进加 1 格，每张普通速度牌再加 2 格。"),
        _skill("Y02", "集中强化", "yellow", "选择本轮执行的一张普通速度牌，使其速度翻倍。"),
        _skill(
            "Y03",
            "自由步幅",
            "yellow",
            "本轮有普通速度牌时，前进上限加 2 格，并可在承诺时选择 0 至新上限的任意整数。牌面代价照常。",
        ),
        _skill("Y04", "横向伸展", "yellow", "须执行普通换线牌。每张普通换线的上限加 1 道，并免去其中一张的原牌面骰；基础骰照常。"),
        _skill("Y05", "动作连携", "yellow", "前进加 2 格，每张本轮执行的普通基础牌再加 1 格。其他技能不计入连携张数。"),
        _skill("Y06", "借势加力", "yellow", "本轮按正常条件选定前马并支付至少 1 点根性时，技能额外前进 4 格。"),
        _skill("Y07", "再见一步", "yellow", "轮初后方 2 格内有马时，前进加 4 格。"),
        _skill(
            "Y08",
            "头部争先",
            "yellow",
            "轮初距头马至多 4 格，且有上一轮晚于自己结算的马在轮初已追平或超过自己，前进加 5 格。首轮不能发动。",
        ),
        _skill("Y09", "并肩较量", "yellow", "轮初相邻道有马与自己的马身在纵向有至少一格重合时，前进加 4 格。"),
        _skill("Y10", "外区发力", "yellow", "当轮为弯道且轮初身在外侧四道（左弯9–12道、右弯1–4道），前进加 5 格。"),
        _skill("Y11", "空隙开路", "yellow", "执行普通速度，并用普通换线把前进安排在相邻道；轮初图中该道从自己的马鼻向前 1 至 4 格无马身时，前进加 4 格。实际路线仍检查当前占位。"),
        _skill("Y12", "松紧有度", "yellow", "执行至少两张普通速度。前进加 2 格；最低速一张免牌面骰及自身烂地骰，且它和本技能都不计基础骰张数。同速可自选。"),
        _skill("Y13", "押上余力", "yellow", "执行普通速度，准备回复后占用 2 个基础耐力空位，前进加 8 格。须付得起，不能用临时耐受代付。"),
        _skill("Y14", "天宽路阔", "yellow", "执行普通速度，轮初本道及左右相邻道、马鼻相距至多 4 格的其他马合计至多一匹时，前进加 4 格。"),
        _skill("Y15", "调息起势", "yellow", "同时执行普通存耐和普通速度时，前进加 5 格。存耐原地回复，递减照常；回复为 0 也可触发。"),
        _skill("Y16", "落脚有余", "yellow", "执行普通速度时，前进加 2 格，并在全部前进与普通换线之后向选定方向横移 1 道。仍检查占位与换线妨害。"),
        _skill("Y17", "留牌藏锋", "yellow", "执行普通速度，且至少一张翻开的普通速度不执行时，前进加 4 格。未执行牌照常弃掉。"),
        _skill("Y18", "碎步成势", "yellow", "有牌面不超过 3 格的普通速度时，前进加 2 格，每张这种小速度牌再加 2 格。"),
        _skill("Y19", "一箭之距", "yellow", "执行普通速度，且轮初本道或相邻道有一匹马的马鼻在自己前方 3 至 6 格时，前进加 4 格。"),
        _skill("Y20", "弯中贴线", "yellow", "弯道指定一张向内普通换线：永久牌面上限翻倍后再加其他增益，免其牌面骰，并不计该牌的基础骰张数。照常检查整条换线路径。"),
        _skill("Y21", "直路放步", "yellow", "直道上执行普通速度，且整轮不安排任何换线时，前进加 4 格。"),
        _skill("Y22", "决胜一挡", "yellow", "第 15 至 18 轮，恰执行一张普通速度时，前进加 6 格。可同时用其他类型的牌。"),
        _skill(
            "B01",
            "化险为夷",
            "blue",
            "回复 2 点基础耐力，并忽略本次个人结算第一个有效溢出命中的 3 点妨害。",
        ),
        _skill("B02", "摆脱烂地", "blue", "回复 2 点基础耐力，并清除本轮生效的烂地状态。轮末仍可能重新染上。"),
        _skill(
            "B03",
            "忙中有序",
            "blue",
            "回复 2 点基础耐力。若轮初前后各有马在 4 格内，且侧方 1 至 2 道内有马鼻相差至多 2 格的马，再回复 3 点，共 5 点。",
        ),
        _skill("B04", "整理下轮", "blue", "回复 2 点基础耐力。可以将自己弃牌堆中已有的一张基础牌放到抽牌堆顶，通过正常补牌取得。"),
        _skill("B05", "匀息", "blue", "回复 4 点基础耐力。"),
        _skill("B06", "后直道调息", "blue", "回复 2 点基础耐力；当前赛段为后直道时再回复 3 点，共 5 点。"),
        _skill("B07", "留一口气", "blue", "回复 2 点基础耐力；承诺时基础耐力空位不超过 3 格，再回复 3 点，共 5 点。"),
        _skill("B08", "轻步换气", "blue", "回复 2 点基础耐力；执行了牌面 1 或 2 格的普通速度时，前进另加 2 格，仅一次。"),
        _skill("B09", "顺脚归线", "blue", "回复 2 点基础耐力；计划向前推进时，指定一张排在前进后的普通换线，少掷至多 2 颗该牌原牌面骰。"),
        _skill("B10", "护具轮换", "blue", "回复 2 点基础耐力，并可清除一张仍挂着的临时耐受牌上的全部旧命中。不能取回已弃掉的耐受牌。"),
        _skill("B11", "余招留后", "blue", "回复 2 点基础耐力；可将本轮执行的一张速度、换线或存耐牌在归弃时改放抽牌堆顶，通过正常补牌取得。"),
        _skill("B12", "复振", "blue", "回复 2 点基础耐力和 1 点已消耗根性。本轮投入仍须先付得起，回复不能追加投入。"),
        _skill("B13", "从容调步", "blue", "回复 2 点基础耐力；恰一张普通速度且其牌面至少 4 格时，可选择少前进 1 格，并少掷至多 2 颗该牌原牌面骰。"),
        _skill("B14", "收步整线", "blue", "回复 2 点基础耐力；承诺前进为零且执行普通换线时，再回复 3 点，共 5 点。"),
        _skill(
            "R01",
            "近线施压",
            "red",
            "自身前进加 2 格。选目前尚未行动、轮初同道或相邻道且纵距至多 4 格的目标，指定自己轮初所在或相邻一道；目标若沿该道正向前进，加掷 2 颗行动骰。陪跑按该线少 2 格移动许可。",
        ),
        _skill(
            "R02",
            "扰乱节奏",
            "red",
            "回复 2 点基础耐力。选目前尚未行动、轮初同道或相邻道且纵距至多 4 格的目标；它本轮正向前进时加掷 2 颗行动骰。陪跑按少 2 格移动许可处理。",
        ),
        _skill(
            "R03",
            "切断借势",
            "red",
            "自身前进加 3 格。选尚未行动、轮初可向自己借势的近后马；目标本轮不能从任何来源借势发力，仍可跟跑省耐。陪跑按少 2 格移动许可处理。",
        ),
        _speed("M01", "平稳提步", 2, 0),
        _speed("M02", "省力加速", 3, 0),
        _speed("M03", "顺脚加速", 4, 1),
        _speed("M04", "舒展步幅", 5, 1),
        _speed("M05", "爆发加练", 5, 2),
        _speed("M06", "放开长步", 7, 2),
        _lane("M07", "轻盈跨线", 2, 1),
        _lane("M08", "顺势切线", 1, 0),
        _lane("M09", "宽幅跨线", 3, 2),
        _recover("M10", "匀息存耐", 3),
        _recover("M11", "长歇存耐", 5),
        _tolerance("M12", "加厚耐受", 3),
        _tolerance("M13", "备用护具", 4),
        _speed("M14", "加练速度", 3, 1),
        _lane("M15", "邻道练习", 1, 1),
    )
}


SKILL_DRAFT_ROUNDS = 3
SKILL_DRAFT_POOL = tuple(
    card_id for card_id, card in CARDS.items()
    if card["kind"] == "skill" and card["color"] in ("yellow", "blue")
    and not card_id.startswith("U-")
)


PUBLIC_DECK = [
    card_id
    for card_id, count in (
        ("S1", 2), ("S2", 4), ("S3", 4), ("S4", 4), ("S6", 2),
        ("L1", 5), ("L2", 2), ("R1", 3), ("R2", 1), ("T2", 2), ("T3", 1),
    )
    for _ in range(count)
]


ROLES = {
    "big": {
        "id": "big",
        "name": "大步扬威",
        "en": "Big Statement",
        "unique": "U-BIG",
        "special": ["BB01", "BB01", "BB02", "BB02"],
        "description": "大步幅在开阔位置容易兑现。固有技能能把一手速度牌组织成一次高上限爆发。",
    },
    "side": {
        "id": "side",
        "name": "穿街过巷",
        "en": "Side Street",
        "unique": "U-SIDE",
        "special": ["BB03", "BB03", "BB04", "BB04"],
        "description": "轻巧换线和短步速度便于在马群找空间。固有技能同时支援换线和前进。",
    },
    "cool": {
        "id": "cool",
        "name": "气定神闲",
        "en": "Cool Customer",
        "unique": "U-COOL",
        "special": ["BB05", "BB05", "BB06", "BB06"],
        "description": "以大幅原地存耐与厚实耐受支持持续跑动。固有技能擅长在马群中恢复。",
    },
    "encore": {
        "id": "encore",
        "name": "好戏在后",
        "en": "Grand Encore",
        "unique": "U-ENC",
        "special": ["BB07", "BB07", "BB08", "BB08"],
        "description": "短步和整息存耐便于维持位置。固有技能可回复耐力与根性，给后程留下机会。",
    },
}


def _replace(result, *targets):
    target_label = "或".join(targets)
    card = CARDS[result]
    return {
        "label": f"将 {target_label} 替换为 {card['name']}。{card['description']}",
        "kind": "replace",
        "targets": list(targets),
        "result": result,
    }


def _add(result):
    card = CARDS[result]
    return {
        "label": f"把一张{card['name']}加入抽牌堆顶。{card['description']}",
        "kind": "add",
        "result": result,
    }


def _delete():
    return {"label": "移出一张本轮翻开并已进入弃牌堆的基础操作牌。", "kind": "delete"}


def _resource(kind, amount):
    labels = {
        "stamina_capacity": f"基础耐力容量增加 {amount}。",
        "guts_capacity": f"根性容量增加 {amount}。",
        "heal": f"回复最多 {amount} 点基础耐力。",
        "guts_heal": f"回复最多 {amount} 点已消耗的根性。",
    }
    return {"label": labels[kind], "kind": kind, "amount": amount}


def _learn(*skills):
    names = "／".join(CARDS[skill]["name"] for skill in skills)
    return {"label": f"学习 {names}，从中锁定一张。", "kind": "learn", "skills": list(skills)}


def _event(event_id, name, *options):
    return {"id": event_id, "name": name, "options": list(options)}


EVENTS = [
    _event("E01", "晨间节奏练习", _replace("M02", "S2"), _replace("M05", "S2", "S3"), _learn("Y01", "Y02", "Y12", "Y18")),
    _event("E02", "河堤长跑", _resource("stamina_capacity", 3), _replace("M10", "R1"), _resource("heal", 4)),
    _event("E03", "绕标训练", _replace("M07", "L1", "L2"), _replace("M08", "L1"), _learn("Y03", "Y04", "Y11", "Y16")),
    _event("E04", "末段对跑", _resource("guts_capacity", 1), _resource("guts_heal", 2), _learn("Y07", "Y08", "Y19", "Y22")),
    _event("E05", "赛前笔记", _learn("Y05", "Y09", "Y14", "Y17"), _learn("B01", "B02", "B05", "B09"), _learn("R01", "R02")),
    _event("E06", "轻装整备", _delete(), _add("M14"), _replace("M12", "T2")),
    _event("E07", "晨光起步", _replace("M01", "S1"), _add("M15"), _resource("stamina_capacity", 2)),
    _event("E08", "顺风长直", _replace("M04", "S4"), _replace("M06", "S6"), _learn("Y02", "Y05", "Y21")),
    _event("E09", "雨夜灯房", _replace("M13", "T3"), _learn("B02", "B04", "B10"), _resource("heal", 3)),
    _event("E10", "午间茶歇", _resource("heal", 3), _resource("guts_capacity", 1), _learn("B03", "B04", "B06", "B07")),
    _event("E11", "追上铃声", _replace("M03", "S3"), _learn("Y06", "Y07", "Y13"), _learn("R02", "R03")),
    _event("E12", "两圈内栏", _replace("M08", "L1"), _resource("stamina_capacity", 2), _learn("Y04", "Y10", "Y20")),
    _event("E13", "马房长椅", _resource("stamina_capacity", 2), _learn("B01", "B03", "B08"), _add("M01")),
    _event("E14", "转角相逢", _replace("M09", "L2"), _learn("Y09", "Y10"), _learn("R01", "R03")),
    _event("E15", "磨平脚步", _replace("M03", "S3"), _add("M01"), _delete()),
    _event("E16", "跑完慢走", _replace("M11", "R2"), _resource("heal", 4), _learn("Y06", "B03", "Y15", "B14")),
    _event("E17", "靠栏等风", _replace("M12", "T2"), _resource("guts_capacity", 1), _learn("Y06", "Y09", "B13")),
    _event("E18", "岔道练习", _add("M15"), _replace("M09", "L2"), _delete()),
    _event("E19", "短程起步", _replace("M01", "S1"), _replace("M05", "S2", "S3"), _learn("Y01", "Y08", "Y18")),
    _event("E20", "巷口会车", _replace("M07", "L1", "L2"), _learn("R01", "R02")),
    _event("E21", "夜里打点", _add("M03"), _replace("M13", "T3"), _learn("B01", "B04", "B11")),
    _event("E22", "午后回场", _replace("M10", "R1"), _resource("stamina_capacity", 3), _learn("Y03", "Y16")),
    _event("E23", "雨后试地", _add("M14"), _replace("M08", "L1"), _learn("B02", "Y10", "B09")),
    _event("E24", "静场起跑", _replace("M04", "S4"), _replace("M11", "R2"), _learn("B03", "R03", "B12")),
    _event("E25", "同伴带跑", _resource("guts_heal", 1), _learn("Y06", "Y07", "Y19"), _replace("M02", "S2")),
    _event("E26", "返程小路", _delete(), _resource("stamina_capacity", 2), _learn("R02", "R03")),
    _event("E27", "备用护具", _replace("M12", "T2"), _add("M15"), _learn("B01", "B02", "B10")),
    _event("E28", "看台前试跑", _replace("M06", "S6"), _replace("M09", "L2"), _learn("Y08", "Y22")),
]


STOCKS = {
    "M01": 4, "M02": 2, "M03": 3, "M04": 2, "M05": 2,
    "M06": 2, "M07": 2, "M08": 3, "M09": 3, "M10": 2,
    "M11": 2, "M12": 3, "M13": 2, "M14": 2, "M15": 3,
}

# Each public event can be drawn only once and can grant only one skill.
# Derive stock from distinct offering events, including mixed-color choices.
STOCKS.update({
    card_id: sum(any(card_id in option.get("skills", ()) for option in event["options"])
                 for event in EVENTS)
    for card_id, card in CARDS.items()
    if card["kind"] == "skill" and not card_id.startswith("U-")
})


TRACK = [
    {
        "round": round_number,
        "segment": segment,
        "curve": curve,
        "direction": "left" if curve else None,
        "mud": list(mud),
    }
    for round_number, (segment, curve, mud) in enumerate(
        (
            ("起跑直道", 0, ()),
            ("起跑直道", 0, ()),
            ("第一左弯", 1, ()),
            ("第一左弯", 2, (1, 2)),
            ("第一左弯", 1, (1, 2)),
            ("后直道", 0, (1, 2)),
            ("后直道", 0, ()),
            ("后直道", 0, ()),
            ("后直道", 0, ()),
            ("后直道", 0, ()),
            ("后直道", 0, ()),
            ("最终左弯", 1, ()),
            ("最终左弯", 2, (1, 2)),
            ("最终左弯", 1, (1, 2)),
            ("冲刺直道", 0, ()),
            ("冲刺直道", 0, ()),
            ("冲刺直道", 0, ()),
            ("冲线直道", 0, ()),
        ),
        start=1,
    )
]
