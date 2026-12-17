"""故意压速的对照席。预先锁定休整轮次，不随位次、尾差或实验规则改变。"""
from horse_game.data import CARDS


ROUNDS = {"rest": (8,), "wait": (8, 9, 10)}


def wrapper(driver, mode):
    """包在一名规划或直觉牌手外层。养成、赛前选择及非休整轮全沿用原策略。"""
    if mode not in ROUNDS:
        raise ValueError("压速模式须为 rest 或 wait")
    return _HoldBack(driver, ROUNDS[mode])


class _HoldBack:
    def __init__(self, driver, rounds):
        self.driver = driver
        self.rounds = rounds

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "driver"), name)

    @property
    def rng(self):
        return self.driver.rng

    @rng.setter
    def rng(self, value):
        self.driver.rng = value

    def cover(self, horses, pid, context):
        if context["round"] not in self.rounds:
            return self.driver.cover(horses, pid, context)
        horse = horses[pid]
        # 只选一张，避免稀释存耐。能回耐时优先回复量最大的一张，否则挂临耐。
        def priority(c):
            card = CARDS[c["card_id"]]
            if card["kind"] == "recover" and horse["stamina"]:
                return 2, card["heal"]
            if card["kind"] == "tolerance":
                return 1, card["capacity"]
            return 0, 0

        card = max(horse["hand"], key=priority, default=None)
        return [card["uid"]] if card and priority(card)[0] else []

    def plan(self, horses, pid, context):
        if context["round"] not in self.rounds:
            return self.driver.plan(horses, pid, context)
        covered = context["covered"]
        name = CARDS[covered[0]["card_id"]]["name"] if covered else "空过"
        self.driver.note = f"{self.driver.style}·主动压速，{name}，本轮不前进"
        return {"execute": [c["uid"] for c in covered]}

    def discard(self, horse, round_number):
        toss = self.driver.discard(horse, round_number)
        if round_number not in self.rounds:
            return toss
        # 在原本的留牌习惯上，再保护手中最快的两张 4 速以上普通速度牌。
        speeds = [(CARDS[c["card_id"]].get("speed", 0), c["uid"]) for c in horse["hand"]
                  if CARDS[c["card_id"]]["kind"] == "speed"]
        keep = {uid for speed, uid in sorted(speeds, reverse=True)[:2] if speed >= 4}
        return [uid for uid in toss if uid not in keep]
