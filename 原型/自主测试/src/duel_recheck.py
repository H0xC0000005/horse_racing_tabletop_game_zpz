"""最终代码整批复跑，含全桌战术牌手的单次封线分支。在本机保存复核结果。"""
from concurrent.futures import ProcessPoolExecutor
import json
import sys

from duel_study import DATA, play, read, write
from block_probe import one_game, summarize
from duel_audit import audit, require


def repeat(entry):
    ident=entry["id"]
    if entry["variant"] in ("duel" if ident.startswith(("pack01_", "pack02_")) else "steady",):
        return one_game(entry)  # 同时核对未改变的主线
    g=read(DATA/"races"/(ident+".json"))
    test=play(g["seed"],g["players"],g["variant"],g.get("layout"))
    require(json.loads(json.dumps(test))=={k:g[k] for k in test},ident,"整场复跑发生分歧")
    return []


if __name__=="__main__":
    batches=sys.argv[1:] or ["pack0"+str(i) for i in range(1,6)]
    with ProcessPoolExecutor(max_workers=5) as pool:
        for batch in batches:
            meta=read(DATA/(batch+".json"))
            out=audit(batch)
            rows=[e for chunk in pool.map(repeat,meta["races"],chunksize=3) for e in chunk]
            out.update(整场复跑=meta["done"],封线=summarize(rows),封线明细=rows)
            write(DATA/(batch+"-复核.json"),out)
            print(batch,meta["done"],"逐场相符",out["封线"].get("intent",0),"次封线分支",flush=True)
