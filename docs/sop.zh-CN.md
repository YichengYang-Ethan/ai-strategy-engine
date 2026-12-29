# 开发 SOP

写给维护这个项目的人。代码和其他文档用英文，这一份用中文。

## 0. 三条底线

1. 默认是模拟账户。真钱只能由本人在终端里解锁，网页、聊天和脚本都不能解锁。下单只走 `ExchangeDesk` 这一处。
2. 模型只写策略，不启动策略。启动必须由用户输入 `/activate`。
3. 数据缺了就不动作。缺失的价格、成交量、比分不能当成 0。

## 1. 准备环境

需要 Python 3.12 以上、[uv](https://docs.astral.sh/uv/)、Node 22 以上、已登录的 Codex CLI。两个平台的行情都是公开的，不用账号。

```bash
uv sync
```

```bash
make check
```

```bash
make check-web
```

全绿再开始改代码。

## 2. 每次改动的流程

1. **开分支。** `main` 随时要能演示。
2. **先定位在哪一层。** 看下面第 3 节的表。
3. **先写会失败的测试**，再写代码。修 bug 时，测试要先能复现它。
4. **跑 `make fix`，再跑 `make check`。** 它会检查格式、类型、分层和测试。动了 `web/` 就加跑 `make check-web`。CI 两个都跑。
5. **动了平台适配器，加跑 `make live`。** 它会真的去读两个平台，并核对同一场比赛的结算结果是否一致。
6. **动了聊天、网页或 worker，加跑 `make acceptance`。** 它用真模型、真行情，把题目的五个例子和六个部分走一遍，结果写进 `docs/acceptance.md`。约三分钟。跑的时候会和正在运行的 worker 抢限速，不要连着跑。
7. **动了规则、成交或手续费，重跑回测**，和 README 里的数字比。变了就要能说清为什么变。
8. **一次提交只做一件事**，测试和代码放在一起。提交信息写清楚改了什么、为什么。
9. 做了难以回头的选择，就在 `docs/decisions/` 加一页。

## 3. 改什么去哪里

| 我想…… | 改这里 |
|---|---|
| 加一种入场条件 | `domain/strategy.py` 加类型，`domain/rules.py` 加判断，`interfaces/render.py` 加说明文字，`application/drafting.py` 告诉模型什么时候用 |
| 加一种风控限制 | `domain/strategy.py` 的 `Risk`，`application/engine.py` 的 `_blocked_by` |
| 加一个平台 | 见第 4 节 |
| 改下单方式 | `application/desk.py` 管流程，`adapters/kalshi_orders.py` 管发给 Kalshi 的内容 |
| 加一个联赛 | `domain/market.py` 的 `League`，再补三个适配器里的映射表 |
| 换模型 | 新写一个有 `complete()` 的类，在 `interfaces/bootstrap.py` 换上 |
| 改网页显示 | `web/src/`，不在页面里算钱 |
| 改网页接口 | `interfaces/web/`，只调用 `Service`。改完跑 `make api`，重新生成 TypeScript 类型 |
| 改数据库表 | 在 `MIGRATIONS` 末尾加一条，不改已有的 |

新类型漏了某一处时，`make check` 里的类型检查一般会报出来。不要靠它代替测试。

## 4. 加一个新平台

1. 读官方文档，先回答六个问题：一场比赛是几个市场？订单簿怎么排？比赛日期在哪个字段、什么时区？什么状态才算最终结算？手续费怎么算、怎么取整？历史数据有没有买卖价？
2. 用真实数据逐条核对。文档和实际不一致时，以实际为准，并记下日期。
3. 在 `domain/market.py` 的 `Venue` 加名字，在 `adapters/` 新建一个文件，实现 `ports.py` 里的 `MarketData`。
4. 球队代码统一成现有写法。平台自己的字段名不能流出这个文件。
5. 历史数据看不到的东西，写进 `history_limits`，回测结果会自动显示给用户。
6. 在 `interfaces/bootstrap.py` 的 `venues()` 里加一行。
7. 写测试：正常市场、空的一侧、已关闭但没结算、最终结算、历史分页。
8. 在 `tests/test_live.py` 里和现有平台对比同一批比赛。

## 5. 每个数字都要有依据

代码里每个数字常量都要在 [basis.md](basis.md) 里有一行，否则测试不过。依据分四种，不能混：

- **Doc**：官方文档写了，附链接。
- **Measured**：自己跑出来的，附日期。
- **Choice**：我们自己的判断，说明理由。
- **Unconfirmed**：还没看到一手来源。

写不出依据时就标 Choice 或 Unconfirmed，不要硬找一个链接。

## 6. 排查问题

| 现象 | 先看 |
|---|---|
| 策略没动作 | `/status` 看是不是暂停了，`/log` 看扫描记录，`/preview` 看现在会不会买 |
| 日志里写交易所拒单，HTTP 403 | Kalshi 不允许在当前地区交易这类市场。这是平台规则，不要绕过，改用 paper |
| 半场策略不触发 | 比分源可能断了。看 `~/.ai-strategy-engine/worker.log` 里的 `score feed` |
| 提示数据源没响应 | 多半是限速。等一分钟再试，不要调快请求 |
| 两个平台回测不同 | 先看结果末尾的历史数据说明，再对原始价格 |
| 网页打不开 | `uv run se web` 是否在运行，`make web` 是否跑过 |
| 回测结果好得可疑 | 找最大的一笔，去看它前后五分钟的原始价格 |

想用一套干净的数据做实验，就换一个文件夹，不会碰到正式状态：

```bash
SE_HOME=/tmp/se-test uv run se web
```

## 7. 账户与真钱

| 账户 | 行情 | 订单 | 打开 |
|---|---|---|---|
| paper（默认） | 真实，两个平台 | 按真实订单簿在本地成交 | `uv run se web` |
| demo | Kalshi 模拟交易所 | 发到模拟交易所，用假钱 | `uv run se --account demo web` |
| live | 真实，只有 Kalshi | 发到 Kalshi，用真钱 | `uv run se --account live web` |

三个账户的数据库、worker 和网页端口都分开。

**第一次用 demo：**

1. 在 https://demo.kalshi.co 注册，和正式账号分开。在账户设置里新建 API key，记下 Key ID，下载私钥文件。
2. 运行下面的命令，路径换成你下载的文件（可以从 Finder 拖进终端），按提示填 Key ID。它会把私钥存成只有自己能读，并马上查一次余额。

```bash
uv run se --account demo add-key ~/Downloads/key.txt
```

3. 看到 `Ready` 和余额，再打开 demo 网页，启动策略。

**从 paper 到 live 的顺序，不要跳：**

1. paper 跑过至少一晚真实比赛，每笔都能对上原始价格。
2. demo 上买卖各成交过一次，`se --account demo account` 没有提示持仓对不上。
3. live 从最小的额度开始。解锁时要输入每单上限、每日上限和确认文字，12 小时后自动失效。

**出事时：** 先停止新买入。已有持仓仍会按规则卖出。要全部停下，再停 worker，然后去 Kalshi 网站手动处理。

```bash
uv run se --account live lock
```

**改下单代码时守住三条：** 先存单再发送；结果不明只能查，不能重发；成交以交易所返回为准。`tests/test_desk.py` 和 `tests/test_exchange_flow.py` 守着这三条。

## 8. 演示前检查

1. `make check`、`make check-web`、`make live` 和 `make acceptance` 全绿。
2. `uv run se status` 里没有旧策略在跑。
3. 用新的 `SE_HOME` 走一遍：说想法，回答追问，看匹配到的市场和测试结果，启动，再问它表现怎么样。
4. 改一次策略，确认新版本要重新启动才生效。
5. 关掉网页和 `se web`，确认 worker 还在。结束后运行 `uv run se worker stop`。
6. 准备好说清楚限制：样本小，回测假设能成交；下单代码只在 Kalshi 模拟交易所成交过，没有 NBA 或 NFL 的成交。

## 9. 怎么讲这个设计

| 可能被问 | 一句话回答 | 依据 |
|---|---|---|
| 为什么不让模型直接写代码？ | 策略要能给用户看懂、能检查、能重放 | [0002](decisions/0002-spec-not-code.md) |
| 回测和实盘会不会不一致？ | 用的是同一个引擎，只有数据来源不同 | [0003](decisions/0003-one-engine.md) |
| 为什么一个策略只用一个平台？ | 同一个问题，两边规则和手续费可能不同 | [0004](decisions/0004-two-venues.md) |
| 重启会不会重复下单？ | 数据库只允许一个策略在一个市场有一个持仓。强杀测试过 | [0006](decisions/0006-sqlite-worker.md) |
| 做的时候发现过什么坑？ | Polymarket 开赛时清空订单簿，历史价会出现假的腰斩 | [0007](decisions/0007-polymarket-history.md) |
| 自动迭代会不会过拟合？ | 它只修让策略无法交易的默认限制，从不为了收益调参数，改完还要用户批准 | [architecture](architecture.md) |
| 网络断了会不会重复下真单？ | 先存单再发，只发一次。没有回音就按编号去查 | [0010](decisions/0010-accounts-and-orders.md) |
| 用户多了怎么办？ | 换掉 SQLite 那一个适配器，引擎不动 | [0006](decisions/0006-sqlite-worker.md) |
