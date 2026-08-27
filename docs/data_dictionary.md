# 数据字典（Aurora Wallet 模拟数据仓库）

> **这是模拟数据**：Aurora Wallet 是虚构产品，所有数据由 `src/simulate/` 按 `SEED = 2026` 生成，
> 生成逻辑与参数依据见 [simulation_assumptions.md](simulation_assumptions.md)。

- 仓库文件：`data/warehouse.duckdb`（由 `python -m src.simulate.generate` 后再 `python -m src.warehouse.build_warehouse` 生成，不提交 git）
- 浏览样例：`data/sample/*.csv`（每张表 ≤ 1000 行）。样例是**约 18 个用户的全部数据**，各表之间可以 join：每个渠道 2 人（一个充过值、一个没充值）、GT2 事故窗口内 Android 手机号注册的 2 人（一个注册成功、一个放弃）、召回实验 3 人（用了券的实验组、没用券的实验组、对照组）、1 个正常放弃注册的人；`app_releases`、`market_index_daily` 是全表
- 时间范围：2026-01-01 至 2026-06-30（181 天）；**所有时间都是 UTC**；金额单位都是 **美元（USD）**
- 两个 schema：`main`（业务表，分析只用这里）和 `gt`（标准答案，**只在评估方法时读**）
- 列名是下游任务依赖的契约：可以加列，不能改名

## 常用口径（写 SQL 前先看）

| 口径 | 定义 |
|---|---|
| 新用户 / 注册用户 | `users.is_registered = TRUE`（完成了 `register_complete`）。`users` 里还包含**开始注册但放弃**的人，算漏斗时要用，算留存时要排除 |
| 注册日（D0） | 注册用户（留存、漏斗之后的指标）用 `CAST(register_complete_ts AS DATE)`（完成注册那天）；`register_ts` 是开始注册的时刻，通常在 1–15 分钟前，偶尔跨午夜 |
| 活跃 | 当天有 `app_open` 事件 |
| Dn 留存 | 注册用户中，`CAST(event_ts AS DATE) - CAST(register_complete_ts AS DATE) = n` 那天有 `app_open` 的比例；只统计观察期满 n 天的注册队列 |
| 首充 | `transactions` 中该用户第一笔 `tx_type='deposit' AND status='success'` |
| 手续费收入（净） | `SUM(fee_usd - coupon_discount_usd)`，只统计 `status='success'`（失败交易两列都是 0）。`fee_usd` 是标价服务费（毛收入），召回券抵扣记在 `coupon_discount_usd`；**gas_usd 不是收入** |
| 召回券成本 | `SUM(coupon_discount_usd)`（只有真正被抵扣的金额才是成本，发出去没用的券不花钱） |
| 净充值 | 成功充值金额 − 成功提现金额（转出 `transfer_out` 是否计入看分析目的，需写明） |

---

## main.users — 用户（每个"开始注册"的人一行）

| 列 | 类型 | 含义 |
|---|---|---|
| user_id | BIGINT, 主键 | 用户 ID（按开始注册的先后编号，从 100001 开始） |
| register_ts | TIMESTAMP | 开始注册的时间（= 注册会话的 `app_open` 时间） |
| signup_method | VARCHAR | 注册方式：`email` / `phone`（两种都要输验证码） |
| channel | VARCHAR | 获客渠道：`organic` 自然、`app_store_search` 应用商店搜索广告、`paid_social` 社媒投放、`kol` 博主合作、`referral` 邀请、`airdrop_campaign` 空投活动 |
| country_tier | VARCHAR | 地区层级：`T1` 发达市场 / `T2` / `T3` 新兴市场 |
| device_os | VARCHAR | `iOS` / `Android`（每个用户固定一种） |
| app_version_at_signup | VARCHAR | 注册时安装的 App 版本（新装用户拿到的是当时最新版） |
| acquisition_cost_usd | DOUBLE | 获客成本（美元/人）；`organic` 记 0 |
| register_complete_ts | TIMESTAMP, 可空 | 完成注册的时间；NULL = 注册流程中放弃 |
| is_registered | BOOLEAN | 是否完成注册（`register_complete_ts IS NOT NULL`） |

## main.events — 埋点事件流水（约 359 万行）

| 列 | 类型 | 含义 |
|---|---|---|
| event_id | BIGINT, 主键 | 事件 ID，按时间先后编号 |
| user_id | BIGINT | 用户 ID |
| event_ts | TIMESTAMP | 事件时间（精确到秒） |
| event_name | VARCHAR | 事件名，见下表 |
| app_version | VARCHAR | 事件发生时用户装的版本（老用户在新版本发布后平均约 4 天才升级） |
| device_os | VARCHAR | 系统 |
| session_id | BIGINT, 可空 | 会话 ID（一次打开 App = 一个会话，按时间编号）；`push_received` 是服务器发的，不属于会话，为 NULL |
| error_code | VARCHAR, 可空 | 失败原因。`otp_sent` 上表示这次验证码尝试失败的原因；交易类事件上等于对应交易的 `fail_reason` |

**event_name 取值**

| 事件 | 含义 |
|---|---|
| app_open | 打开 App（一个会话的开始）——**活跃、留存都以它为准** |
| register_start | 开始注册 |
| otp_sent | 发送了一次验证码（邮箱或短信）；失败的尝试带 `error_code`（`OTP_EXPIRED`、`OTP_INVALID_CODE`、`SMS_NOT_DELIVERED`、`SMS_OTP_TIMEOUT`） |
| otp_verified | 验证码验证通过 |
| register_complete | 完成注册 |
| wallet_created | 创建钱包（免助记词，注册后自动创建；少数人之后补建） |
| biometric_enabled | 开启生物识别（指纹/面容）；**只会发生在 `wallet_created` 之后** |
| backup_completed | 完成钱包恢复备份设置；**只会发生在 `wallet_created` 之后**（没有钱包就没有东西可备份） |
| deposit / withdraw / transfer_out / swap / bridge / earn_subscribe | 对应的资金操作（与 transactions 一一对应，同一时间戳） |
| connect_dapp | 连接外部 dApp |
| push_received | 收到运营推送（包括召回实验组在分组时刻收到的召回推送）。日常运营推送只发给"还装着 App"的注册用户：以推送当天为准，距离**此前**最后一次 `app_open` ≤ 45 天（只用到推送当时已知的信息） |
| push_clicked | 点击推送打开 App（与紧随其后的 `app_open` 同一会话、同一时间戳） |

## main.transactions — 资金交易

| 列 | 类型 | 含义 |
|---|---|---|
| tx_id | BIGINT, 主键 | 交易 ID，按时间编号 |
| user_id | BIGINT | 用户 ID（都是已注册用户） |
| tx_ts | TIMESTAMP | 交易时间 |
| tx_type | VARCHAR | `deposit` 充值、`withdraw` 提现、`transfer_out` 转出、`swap` 兑换、`bridge` 跨链、`earn_subscribe` 理财申购、`earn_redeem` 理财赎回（后台交易，没有对应前端事件） |
| chain | VARCHAR | 链：ethereum / arbitrum / base / bsc / polygon / solana |
| token | VARCHAR | 代币：ETH、USDT、USDC、ARB、BNB、POL、SOL |
| amount_usd | DOUBLE | 交易金额（美元） |
| fee_usd | DOUBLE | **Aurora 的标价服务费（毛收入，未扣券）**（兑换 0.85%；跨链 0.25%、最低 $1；其他类型 0；失败为 0） |
| gas_usd | DOUBLE | 用户付给区块链网络的 gas 成本（不是收入；由 Aurora 代付时为 0） |
| gas_sponsored | BOOLEAN | 是否由 Aurora 的 paymaster 代付 gas（arbitrum、base 上的兑换/跨链/转出） |
| status | VARCHAR | `success` / `failed` |
| fail_reason | VARCHAR, 可空 | 失败原因：`ONRAMP_DECLINED`、`SLIPPAGE_EXCEEDED`、`BRIDGE_TIMEOUT`、`INSUFFICIENT_LIQUIDITY`、`INSUFFICIENT_GAS`（只出现在 gas 不由 Aurora 代付的交易上）、`RISK_REVIEW_REJECTED` |
| coupon_discount_usd | DOUBLE | 召回券抵扣的服务费（美元）：只出现在实验组用户用券的那一笔**成功跨链**上，= min(fee_usd, $5)；其余交易为 0。净收入 = `fee_usd - coupon_discount_usd` |

## main.app_releases — 版本发布记录

| 列 | 类型 | 含义 |
|---|---|---|
| version | VARCHAR | 版本号 |
| device_os | VARCHAR | 系统（同一版本两端可能不同日发布） |
| release_ts | TIMESTAMP | 上架时间（10:00 UTC） |
| notes | VARCHAR | 发布说明 |

## main.market_index_daily — 市场指数（虚构）

| 列 | 类型 | 含义 |
|---|---|---|
| date | DATE, 主键 | 日期 |
| crypto_index | DOUBLE | 虚构的加密市场指数（2026-01-01 前一日 = 1000），当日收盘值 |

## main.exp_assignment — 召回实验分组

| 列 | 类型 | 含义 |
|---|---|---|
| user_id | BIGINT, 主键 | 入组用户 |
| experiment_id | VARCHAR | `recall_bridge_coupon_2026_05` |
| exp_group | VARCHAR | `control`（什么都不发）/ `treatment`（推送 + 跨链服务费减免券） |
| assigned_ts | TIMESTAMP | 分组时间：2026-05-15 00:00 UTC |
| value_tier | VARCHAR | 价值分层（按分组前累计成功充值）：`high` ≥ $200，`mid` $20–200，`low` < $20 |
| coupon_value_usd | DOUBLE | 券的抵扣上限（实验组 $5，对照组 0）。券的规则：14 天有效期内**第一笔成功跨链**的服务费最多减 $5 |
| coupon_redeemed_ts | TIMESTAMP, 可空 | 用券那笔跨链的时间（= 那笔交易的 `tx_ts`，其 `coupon_discount_usd > 0`）；NULL = 未用券。**券成本 = 实际抵扣额，见 transactions.coupon_discount_usd** |

## main.balance_daily — 每日净值快照

| 列 | 类型 | 含义 |
|---|---|---|
| user_id | BIGINT | 用户 ID |
| date | DATE | 日期（当日收盘按市场重估后） |
| net_worth_usd | DOUBLE | 钱包余额 + 理财余额（美元）；只记录 ≥ $1 的用户日 |

（主键：`user_id, date`）

---

## gt schema — 标准答案（只在评估时读）

| 表 | 内容 |
|---|---|
| gt.user_labels | 每个用户一行：`archetype`（用户画像）、`latent_z`（潜在投入度）、`base_logit`、`is_incident_affected`（GT2 受影响人群）、`otp_failed_attempts`、`aha_completed_72h`、`aha_ts`、`biometric_enabled`、`backup_completed`、`lifetime_deposit_usd`、`bridge_fail_count`、`fee_shock_count`、`networth_shock_count`、`total_shock_logit`、`d1/d7/d14/d30_active`、`w4_active`（第 28–34 天任意活跃）、`d30_active_cf_no_aha`（反事实：没有 aha 效应时）、`d30_active_cf_no_behavior_effects`、`exp_eligible`、`exp_return_if_control` / `exp_return_if_treated`（同一用户两种情况下 14 天是否回流） |
| gt.incidents | GT2 版本事故、GT6 币价大跌周：起止时间、影响范围（系统/注册方式/版本/漏斗步骤/错误码）、机制与参数 |
| gt.incident_impact | 上述事件的真实影响：基线值、事件期值、差值与变化百分比（GT2：验证码通过率、注册完成率、D1；GT6：DAU、人均充值/提现笔数） |
| gt.aha_effect | GT1：aha 组 vs 非 aha 组的留存差距拆解（`naive_gap_pp` = `causal_att_pp` + `selection_pp`；另有 `bundle_att_pp`、`pure_selection_pp`） |
| gt.churn_drivers | GT4：生成器里每个流失驱动的 logit 效应、生效条件、在哪张表里能观测到 |
| gt.channel_truth | GT3：各渠道的设计参数（CAC、羊毛用户占比）与真实 D30、人均净充值；回报口径：`cac_per_registered_usd`（买量总成本 ÷ 完成注册人数）、`fee_rev_30d_per_registered_usd` / `fee_rev_90d_per_registered_usd`（注册后 30 / 90 天内的人均净手续费，LTV 代理）、`registered_90d_cohorts` 与 `cac_per_registered_90d_cohorts_usd`（2026-04-01 及以前注册、能观察满 90 天的 cohort）、`ltv90_to_cac`（organic 无买量成本记 NULL） |
| gt.experiment_truth | GT5：每个价值层的设计效应 `designed_uplift_pp`、真实效应 `true_uplift_pp`（反事实逐人相减）、样本量、两组回流率、用券率（`redeem_rate_treatment` 占实验组，`redeem_rate_among_returners` 占实验组回流者）、`total_coupon_cost_usd`（= 该层实验组 Σ coupon_discount_usd）、`coupon_rule`、流失与回流口径 |
