"""仅作用于实验局的专属牌对照。保留每个卡槽的 uid、手牌顺序和固有。"""
from horse_game.data import PUBLIC_DECK, ROLES, CARDS

RULES = {
    "base": ("现行规则", "base", "standard"),
    "A": ("逐马截停", "A", "standard"),
    "B": ("轮末收拢", "B", "standard"),
    "swap": ("互换专属", "base", "swap"),
    "fit": ("同类替换", "base", "fit"),
    "fitB": ("替换＋收拢", "B", "fit"),
    "two": ("最多弃二", "base", "standard"),
    "twoB": ("弃二＋收拢", "B", "standard"),
    "common": ("仅留固有", "base", "common"),
    "commonB": ("固有＋收拢", "B", "common"),
}


def discard_choice(driver, own, number, experiment):
    nominations = driver.discard(own, number)
    eligible = set(nominations)
    assert eligible <= {c["uid"] for c in own["hand"]}
    if experiment not in ("two", "twoB") or len(eligible) <= 2:
        return eligible
    # 只处理牌手原本愿意扔的牌。先去重复用途、低面值或暂时用不上的牌。
    # 测试牌手仍可保留全部、主动弃一张或两张。未执行的盖牌照原规则离手。
    hand = own["hand"]
    left = own["stamina_max"] - own["stamina"]

    def value(c):
        card = CARDS[c["card_id"]]
        kind = card["kind"]
        duplicates = sum(CARDS[i["card_id"]]["kind"] == kind for i in hand)
        if kind == "speed":
            strength = card["speed"]
        elif kind == "skill":
            strength = 4
        elif kind == "lane":
            strength = card["lane"] + 1
        elif kind == "tolerance":
            strength = card["capacity"] + (1 if left < 6 else 0)
        else:
            strength = (card["heal"] if left < 12 else 1) if number < 17 else 0
        return strength - (duplicates > 1), c["uid"]

    return {c["uid"] for c in sorted((c for c in hand if c["uid"] in eligible), key=value)[:2]}

# 34 个共用槽位，每个角色仍有两种各两张专属。按同类覆盖以保留用途比例。
COMMON = [*PUBLIC_DECK, "S4", "S4", "L1", "R1"]
OUT = {
    "big": ["S6", "S6", "S4", "S4"],
    "side": ["L1", "L1", "S2", "S2"],
    "cool": ["R2", "R1", "T3", "T2"],
    "encore": ["R1", "R1", "S2", "S2"],
}


def packet(role, mode):
    if mode in ("stride", "plain", "breath"):
        from .signatures import PACKETS
        pair = ["PL", "PL"] if mode == "plain" and role == "side" else PACKETS[role]
        if mode == "breath" and role == "cool":
            pair = ["DC", "DC"]
        return [*PUBLIC_DECK, *pair, "L1", "R1"]
    if mode == "common":
        return COMMON.copy()
    if mode in ("standard", "swap"):
        other = {"big": "side", "side": "big"}.get(role, role) if mode == "swap" else role
        return [*PUBLIC_DECK, *ROLES[other]["special"]]
    if mode != "fit":
        raise ValueError("未知的牌组实验")
    deck = COMMON.copy()
    for j, (before, after) in enumerate(zip(OUT[role], ROLES[role]["special"])):
        assert CARDS[before]["kind"] == CARDS[after]["kind"]
        # 把共同补牌移到腾出的槽位，四张专属仍在 31–34 号槽，便于配对。
        deck[deck.index(before, 0, 30)] = COMMON[30 + j]
        deck[30 + j] = after
    return deck


def prepare(horse, mode):
    cards = packet(horse["role"], mode)
    assert len(cards) == len(horse["deck"]) == 34
    for c in horse["deck"]:
        c["card_id"] = cards[int(c["uid"].rsplit(":", 1)[-1]) - 1]
