# 荃湾竞马场 · 自主测试

这是独立于[单人试玩](../单人试玩/README.md)的本地实验。由 Codex 建立，首轮讨论见[第 20 稿](../../机制设计/20-自主试玩与第一轮取舍.md)。

## 战术对战与第二轮自主测试

双击 [战术对战.bat](战术对战.bat) 打开 [8770 战术桌](http://127.0.0.1:8770/)。默认「战术牌手 · 调息递减」，一名玩家、三名策略对手、八匹陪跑。对手会预备换线、分次借势、尝试封线，也可能判断失误。想比较时，在新比赛沿用本局种子，选择「原牌手 · 调息递减」，保持人数、角色和赛前选择相同。对战桌只用现行竞赛规则。随行和催策仅供观察席对照。

这个入口有独立存档格式与 `实验记录/战术对战/`。不读取或覆盖 8769 的存档。双击 [观察测试.bat](观察测试.bat) 打开 [只读回放](http://127.0.0.1:8766/)。精选片段可以看撤掉一次封线后目标的选择。按批次选开局，再切换对照按钮，可停在同一轮。观察页的马号从 1 开始，与真人桌的「你」及 1 号电脑分别编号。详见[第 24 稿](../../机制设计/24-马群竞争与终直攻防.md)。

模拟入口 `src/duel_study.py` 使用调息递减牌组，四人、六人各半数规划与直觉牌手。策略在 `racelab/duelist.py`，场地判断在 `terrain.py`，修正策略在 `prudent.py` 和 `escape.py`，两个可选追赶规则在 `pack.py`。正式单人原型不加载这批实验。赛道测试只在模拟子进程内更换公开数据。

### 复跑第 24 稿

在本目录打开 PowerShell，先激活 `tabletop_game`。下面五个批次仅供新工作区复现，已有同名结果时不会覆盖，直接跳到复核即可。各批按开局并行，单场串行。默认 5 个批次共 240 组 1,392 场。另加 `--size 4` 可缩为四人 4 组、六人 2 组，调试请另取批次名。

```powershell
conda activate tabletop_game
$env:PYTHONUTF8 = "1"
python -B src/duel_study.py duel01 --name pack01
python -B src/duel_study.py duel02 --name pack02
python -B src/duel_study.py duel03 --name pack03
python -B src/duel_study.py duel04 --name pack04
python -B src/duel_study.py duel05 --name pack05
```

依次比较全桌和单席换策略、极端偏好、两项追赶机制、异场复测与单席弃用。`duel_audit.py` 独立读档检查，可加 `--replay` 分层抽样。`duel_recheck.py` 逐场复跑并调用 `block_probe.py` 分析封线，输出到本机 `实验记录/packXX-复核.json`。最后一步需要前五批默认规模齐备且 pack05 仍是最新批次，只更新观察席索引。

```powershell
python -B src/duel_audit.py pack01 pack02 pack03 pack04 pack05
python -B src/duel_recheck.py
python -B src/duel_publish.py
```

[第二轮讨论](../../机制设计/21-尾马压速与保留实距.md)已将 B 列为反例。B 手测保留供对照，折叠与远距借势仅在实验和回放里提供。

## 只想看比赛

Windows 下双击 **观察测试.bat**，已有观察服务时会直接打开它。默认网址为 [http://127.0.0.1:8766/](http://127.0.0.1:8766/)。重启电脑后也可这样打开已保存在这台电脑上的回放。新启动的服务保留命令行窗口，按 Ctrl+C 停止。

- 页面顶端显示所选批次的进度。每场保存完整后才上屏，正常速度的回放会慢于实际计算。跟随最新会在一场播完后跳到最新完整对局。
- 选批次和种子，切换规则会留在同一轮。拖时间条或点马号可看该马的动作与资源。虚线表示轮初，棋盘向右前进，纵向第一道在上方。坐标会随马群调整，用格数比较实际差距。
- 点「本轮链接」可固定场次、规则、轮次和马号。所有操作只影响浏览器。观察席没有远程控制和写入接口，只监听本机。
- 完成后不再自动发新局。重新打开观察席不会启动模拟。比赛记录由运行批次的程序写入，关闭网页不影响运行。新克隆的仓库不含任何历史记录，先按下方命令跑一批即可。

## 和策略牌手同桌

Windows 下双击 **[牌手对战.bat](牌手对战.bat)**，打开 [http://127.0.0.1:8769/](http://127.0.0.1:8769/)。再次打开会回到当前比赛。三个入口各自保留自己的状态。8766 看模拟回放，8768 只和陪跑马比赛，8769 和完整牌手同桌。

- 默认你、3 名策略牌手和 8 匹陪跑，共 12 匹。可选 4 或 5 名策略牌手，陪跑数量相应减少。四人桌四个角色各一匹。多出的两席从现有角色中抽取，允许重名。按马号区分，玩家标为「你」。
- 1 号攻先、2 号跟随、3 号后发，增加的 4 号机变、5 号强攻。1、3、4 号用规划程序，比较多种合法出牌和走位。2、5 号用直觉程序，按局势取舍。都是本地策略程序，不调用模型服务，也不跨局学习。
- 每名牌手从公共事件堆逐轮养成，三轮独立二选一，起跑前各有 37 张牌。所有牌手共用同一套所选角色规则。程序只使用自己的牌、公开跑位、盖牌张数和已行动结果。它们会换线、借势、跟跑省耐和弃补牌，独立争夺名次。
- 彩色为牌手，灰色为陪跑。马群下方的「策略牌手」区域在每匹马行动前只显示其公开状态，结算后展示执行牌、行动骰、根性和场地结算前的净前进。点开摘要能看借势目标、回耐和换线结果。完整的赛后复盘请看日志。
- 新比赛中「沿用本局种子」可保留角色、桌上人数和种子。改变人数会改变事件分配。操作日志在 `实验记录/牌手对战/` 自动分局保存。导出存档可供下次续玩，仅本入口可读。存档和详细日志包含所有席的内部状态，复盘时再看。

实现见 `src/play_mixed.py`，沿用单人版的结算时点与原型引擎，复用 `racelab/policy.py`、`casual.py`、`race.py` 和 `step_choice.py` 的决策与信息限制。对战入口不依赖观察席服务。

## 亲自试第 23 稿的角色牌

Windows 下双击 **[角色手测.bat](角色手测.bat)**，浏览器会打开 [http://127.0.0.1:8768/](http://127.0.0.1:8768/)。保留服务窗口，关闭前可导出存档。重复打开会回到当前比赛。8766 仍是只读观察席。

1. 默认「调息递减」和穿街过巷。你操纵一匹，默认另有 11 匹通用陪跑马。四次养成、三次选技、十八轮比赛和冲线照常进行。
2. 想直接看穿花步，可填种子 **5**，保持默认人数、陪跑自主，养成和选技都取第一项。首轮只盖穿花步，翻开后点选执行。在「穿花步」下选「前进后」向内一道，预览会显示从七道落到六道。也可不换道，只取速度。
3. 要对比气定神闲，在「新比赛」点「沿用本局种子」，切换「调息递减」和「固定回复」。这两版只改变调息步的回复条件。选「原版对照」可试四张旧专属。重新确认后才开新局，养成和选技要重新选。同种子、同人数、同角色可复用开局，出牌改变后后续骰点和抽牌也可能分岔。
4. 日志自动分局保存在 `实验记录/角色手测/`，也可点「导出操作日志」。继续未完的对局请用「导出存档」和「导入存档」。手测入口的三个模式共用存档格式，与普通试玩和旧试验 B 分开。

这里复用单人版的陪跑规则和[第 23 稿](../../机制设计/23-角色与策略选择.md)的角色牌，适合亲自试出牌、资源和跑位。四人及六人模拟桌在观察席回放。手测没有加入轮末收拢或 50 格实体折叠。

## 想亲自试试 B

双击 **手测B.bat**，命令行显示就绪后打开 [http://127.0.0.1:8767/](http://127.0.0.1:8767/)。只有在手动启动时这个端口才会使用。按 Ctrl+C 停止。

此入口为普通的单人试玩加轮末收拢。每轮包括冲线轮，全员移动和场地结算完成后，若首尾鼻差超过 50 格，按原始长度从长到短收掉全道空白，同长优先靠前的一段。日志列出受影响马的马号与前后位置。其余牌组、弃牌、陪跑不变。试验 B 有独立的存档格式，不能与普通试玩互载。手测日志保存在本目录的 `实验记录/手测B/`。

## 运行新批次

在本目录用 PowerShell。默认 Conda 环境为 `tabletop_game`，不需要额外的 Python 第三方包。启动器也可用 `HORSE_GAME_PYTHON` 指定解释器。观察页与批次可以分别运行。

```powershell
conda activate tabletop_game
python -B src/campaign.py --batch demo01 --title "新局面" --start 9100 --sets 2
```

批次名不可复用。默认一组包含现行规则、A、B，分别跑 4 人混合、6 人混合、4 人同角、6 人同角。每一类按种子递增，类间偏移 10000，示例共 24 场。`--normal-only` 只跑前两类。`--policy casual` 切换成直觉牌手。`--variants base B fit` 可指定变体列表。一次只启动一个批次，使用串行结算，尤其 A 会在行动期间临时替换路径检查。

若只需启动观察服务，可运行 `python -B src/racelab/observer.py --port 8766`。手测入口为 `python -B src/play_b.py`。

### 首轮实验参数

以下是复现参数，已跑过的电脑请另用批次名。各组内赛前选择与闸位相同，两类牌手之间只共享种子和随机流，不强求相同选择。

| 批次 | 起始种子 | sets | 牌手 | 场型 | 变体 |
|---|---:|---:|---|---|---|
| field01 | 2200 | 16 | planner | 全部 | base A B |
| deck01 | 2200 | 16 | planner | 混合 | base swap fit fitB |
| casual01 | 4300 | 12 | casual | 全部 | base A B fit fitB |
| hold01 / hold02 | 6400 | 16 | planner / casual | 混合 | base B fit fitB two twoB |
| fixed01 / fixed02 | 7800 | 16 | planner / casual | 混合 | base B common commonB |

`swap` 交换大步与穿街的四张专属牌。`fit` 从共同的 34 张中按相同功能替换四张。`two` 限制每轮主动弃牌至多两张，未执行的盖牌照常弃掉。`common` 共用 34 张，只区分固有。后缀 B 再应用轮末收拢。所有角色完成四次育成与三轮选技，陪跑按原型配速行动并参与排名。

### 分工和复核

- `src/campaign.py` 和 `src/racelab/experiments.py` 编排配对、实验开关和归档。`race.py`、`limits.py` 负责多人调度和限距，结算复用单人原型。个人出牌、抽牌与骰子使用按座位、轮次和用途划分的随机流。牌手可见自己的牌库构成，不能读顺序与对手手牌。
- `policy.py` 和 `casual.py` 负责选择。规划牌手在有限候选中估价，直觉牌手优先使用首份合法计划。不同偏好复用决策方法。两者均为模拟程序，非真人或逐回合语言模型。
- `observer.py` 和 `web/` 只读，`play_b.py` 单独负责手测。`实验记录/` 保存本机数据，包含批次索引、逐场 JSON、复核报告和手测日志，Git 忽略整个目录。存档不依赖服务进程。
- `audit.py` 用于原版与 A、B 三项对照。`deck_audit.py` 支持其他组合。`tail_check.py` 只做冻结行动的静态推演。`style_check.py` 复跑固定的 hold01。另有 36 场早期试跑，不进入正式统计。

```powershell
python -B src/racelab/audit.py 实验记录/field01.json
python -B src/racelab/tail_check.py 实验记录/field01.json
python -B src/racelab/deck_audit.py 实验记录/hold01.json
python -B src/racelab/style_check.py
python -B src/review_first.py
```

最后一个命令只适用于上表七批齐备的本地目录，生成跨批次对照。附加 `--publish` 可为最后一批发布复核标记和四个回放书签。日常跑新批次直接用对应的复核脚本即可。

### 第二轮的尾马压速实验

观察页先选「尾马压速」批次，再在同一场切换正常跑、休一轮或休三轮，点带菱形的马号可回到观察对象。折叠视角只改展示，可以随时展开真实距离。原有页面若一直开着，刷新后能看到新增按钮。

```powershell
python -B src/window_study.py --batch window01
python -B src/window_study.py --batch window02 --policy casual
python -B src/window_review.py
```

以上使用固定归档名和 6400 起的 16 组种子，已存在时不覆盖。每个批次含 32 局面，每局面四套规则各跑三种策略。保留实距的折叠回放直接用原版动作生成。实验用 `hold_back.py` 改变一名牌手的中段行动，`limits.py` 只在对应实验中放宽根性追赶距离。归档记录从队尾开始折叠的摆法，网页优先折叠长空档以减少所需标记。两者的真实坐标相同。

第一轮记录还在时，可用 `python -B src/racelab/rear_audit.py` 复核旧 B 的末马激励。第二轮两批跑完且 window02 仍为最新时，`python -B src/window_review.py --publish` 会附加观察页书签和第 10 轮的配速骰对照，需要本机保留 hold01。

### 第三轮的中盘选择

见[第 22 稿](../../机制设计/22-中盘选择与比赛悬念.md)。观察页选「中盘选择」，切换 1 号第 8–14 轮的偏好。现行与终直远借的对照从第 15 轮起才改变规则。仍沿用 50 格折叠视角，实际距离不变。

```powershell
python -B src/tactics.py planner
python -B src/tactics.py casual
python -B src/tactic_review.py
```

两个固定批次名是 tactic01 与 tactic02，已完成的批次不覆盖。两个批次都在且最新为 tactic02 时，复核可附加 `--publish` 更新观察页书签。上轮全程远借的分析另见 `src/racelab/pursuit_review.py`。

### 第四轮的角色与打法

见[第 23 稿](../../机制设计/23-角色与策略选择.md)。四个批次依次为 role01 至 role04。前两批比较现行、专属步法和平步，后两批换一组开局复核现行、专属步法和调息递减。平步只跑抢位。其余牌组均可在同轮切换 1 号的三种中盘偏好。牌组间闸位和育成相同，从手牌起就可以分岔。

```powershell
python -B src/tactics.py planner --roles
python -B src/tactics.py casual --roles
python -B src/role_review.py
python -B src/racelab/step_value.py
python -B src/tactics.py planner --breath
python -B src/tactics.py casual --breath
python -B src/role_review.py --breath --publish
```

批次已存在时无需重跑。最后一行去掉 `--publish` 只生成复核报告，保留该选项要求最新批次为已完成的 role04，且前几批回放在本机。旧轻巧换线的分析另运行 `python -B src/racelab/lane_value.py`，依赖 hold01、hold02、fixed01、fixed02。报告和回放存入本地的 `实验记录/`。

专属牌和结算在 `src/racelab/signatures.py`，仅限实验进程串行启用。`step_choice.py` 在原有预排上尝试附带换线。`tactics.py` 管理同开局分支，`role_review.py` 检查完整性并按开局汇总。单人试玩不会加载这些规则。

### 回归测试

```powershell
$env:PYTHONPATH="$PWD\src;$PWD\..\单人试玩\src"
python -B -m unittest discover -s tests -q
python -B -m unittest discover -s ../单人试玩/tests -q
```
