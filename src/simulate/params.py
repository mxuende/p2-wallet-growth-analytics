"""模拟器的全部可调参数（集中在一个文件，改一处处处生效）。

背景：读者会问"数据怎么生成的、参数为什么这么定"，答案都在这里；
每个参数的依据（行业基准或"假设"）写在 docs/simulation_assumptions.md。
单位约定：概率是 0–1；"logit"表示加在活跃概率对数几率（log-odds）上的量，+0.5 大约让概率翻 1.6 倍。
"""
import numpy as np

# ============ 1. 获客：渠道、国家层级、设备、注册方式 ============
CHANNELS = ["organic", "app_store_search", "paid_social", "kol", "referral", "airdrop_campaign"]
# 平时每天新增里各渠道的占比；空投活动期间 airdrop 再乘 AIRDROP_CAMPAIGN_MULT
CHANNEL_BASE_SHARE = np.array([0.24, 0.19, 0.18, 0.07, 0.12, 0.20])
AIRDROP_CAMPAIGNS = [("2026-01-19", "2026-02-15"), ("2026-05-04", "2026-05-31")]
AIRDROP_CAMPAIGN_MULT = 4.0
SIGNUP_GROWTH_END = 1.35          # 半年内自然增长：日新增从 1.0 线性涨到 1.35 倍
SIGNUP_WEEKEND_MULT = 1.10        # 周末下载更多
SIGNUP_CRASH_MULT = 0.70          # 币价大跌周新增减少 30%
# 单用户获客成本（美元）：organic 没有直接投放记 0；付费渠道里 airdrop 最便宜（发的是小额代币）
CAC_MEAN = np.array([0.0, 3.2, 6.5, 9.0, 4.0, 1.2])
CAC_SIGMA = 0.25                  # 竞价波动：对数正态噪声

TIERS = ["T1", "T2", "T3"]
TIER_P_DEFAULT = [0.25, 0.40, 0.35]
TIER_P_BY_CHANNEL = {"airdrop_campaign": [0.12, 0.35, 0.53], "kol": [0.35, 0.40, 0.25]}
ANDROID_SHARE_BY_TIER = np.array([0.45, 0.62, 0.75])   # 新兴市场安卓占比更高
PHONE_SHARE_BY_TIER = np.array([0.30, 0.50, 0.60])     # 新兴市场更习惯手机号注册
UPGRADE_LAG_MEAN_DAYS = 4.0       # 老用户在新版本发布后平均 4 天升级（指数分布）

# ============ 2. 用户画像（archetype）：渠道决定画像比例，画像决定行为 ============
ARCHETYPES = ["airdrop_hunter", "casual", "saver", "trader", "defi_power"]
#                                     hunter casual saver trader defi
ARCHETYPE_MIX = {
    "organic":          [0.05, 0.45, 0.25, 0.15, 0.10],
    "app_store_search": [0.05, 0.50, 0.25, 0.13, 0.07],
    "paid_social":      [0.10, 0.60, 0.15, 0.10, 0.05],
    "kol":              [0.03, 0.22, 0.22, 0.28, 0.25],
    "referral":         [0.08, 0.42, 0.25, 0.15, 0.10],
    "airdrop_campaign": [0.62, 0.28, 0.04, 0.03, 0.03],
}
ARCH = {  # 每个画像的行为参数（按 ARCHETYPES 顺序）
    "base_logit":    np.array([-1.35, -0.85, -0.10, 0.30, 0.40]),  # 基础活跃倾向
    "extra_sess":    np.array([0.80, 1.20, 1.80, 4.00, 3.50]),     # 活跃日额外会话数（泊松均值）
    "first_dep_p":   np.array([0.13, 0.03, 0.06, 0.07, 0.07]),       # 活跃日内首次充值概率
    "repeat_dep_p":  np.array([0.02, 0.03, 0.06, 0.08, 0.07]),     # 已充值用户活跃日再充值概率
    "dep_median":    np.array([30.0, 200.0, 800.0, 1200.0, 1800.0]),  # 单笔充值中位数（美元）
    "swap_p":        np.array([0.10, 0.04, 0.03, 0.35, 0.18]),
    "bridge_p":      np.array([0.15, 0.03, 0.03, 0.08, 0.20]),
    "dapp_p":        np.array([0.25, 0.02, 0.01, 0.04, 0.15]),
    "earn_p":        np.array([0.00, 0.01, 0.06, 0.01, 0.04]),
    "transfer_p":    np.array([0.10, 0.04, 0.02, 0.05, 0.06]),
    "withdraw_p":    np.array([0.25, 0.04, 0.02, 0.05, 0.05]),     # 羊毛用户拿到奖励就提走
    "crypto_share":  np.array([0.90, 0.60, 0.40, 0.90, 0.85]),     # 资产里波动币的比例（其余是稳定币）
    "onboard_adj":   np.array([-1.00, 0.00, 0.35, 0.15, 0.35]),    # 生物识别/备份引导的完成倾向
}
DEP_SIGMA = 0.9                                   # 充值金额对数正态的离散度
TIER_DEP_MULT = np.array([1.8, 1.0, 0.5])         # T1 用户单笔更大
TIER_LOGIT = np.array([0.10, 0.0, -0.10])
IOS_LOGIT = 0.10
SIGMA_Z = 1.0                                     # 个人潜在投入度 z 的影响（同时影响留存与激活 → 选择偏差）

# ============ 3. 注册漏斗（GT2 事故在这里） ============
P_OTP_REQUEST = 0.96                              # 开始注册后真的去请求验证码的比例
OTP_SUCCESS_EMAIL = 0.91                          # 单次验证码尝试成功率
OTP_SUCCESS_PHONE_BY_TIER = np.array([0.90, 0.87, 0.83])   # 短信送达率随地区变差
OTP_SUCCESS_BUG = 0.42                            # GT2：Android v3.2.0 手机号注册的单次成功率
OTP_RETRY_P = [0.70, 0.60]                        # 失败后再试第 2、3 次的概率
P_COMPLETE_AFTER_OTP = 0.97
P_WALLET_AT_SIGNUP = 0.92                         # 注册后立即自动创建 MPC 钱包（免助记词）
OTP_ERRORS_EMAIL = (["OTP_EXPIRED", "OTP_INVALID_CODE"], [0.5, 0.5])
OTP_ERRORS_PHONE = (["SMS_NOT_DELIVERED", "OTP_EXPIRED", "OTP_INVALID_CODE"], [0.4, 0.3, 0.3])
OTP_ERRORS_BUG = (["SMS_OTP_TIMEOUT", "SMS_NOT_DELIVERED", "OTP_EXPIRED"], [0.85, 0.10, 0.05])
GT2_VERSION, GT2_OS, GT2_METHOD = "3.2.0", "Android", "phone"
GT2_SHOCK = -0.75                 # 事故期注册的受影响用户：首日体验差（验证码延迟/反复失败）→ 投入度下降
GT2_FAIL_EXTRA = -0.40            # 其中真的经历过验证码失败的人，再额外下降

# ============ 4. 活跃概率（每天一次伯努利）：logit = 下面各项之和 ============
GAMMA_AGE = 0.45                  # 生命周期衰减：-γ·ln(1+注册天数)，留存曲线呈幂律下降
KAPPA_GAP = 0.65                  # 习惯流失（GT4 长期不打开）：-κ·ln(连续未活跃天数)
WEEKEND_LOGIT = -0.08
CRASH_LOGIT = -0.50               # GT6：币价大跌周整体活跃下降（短期）
BETA_BIO = 0.35                   # GT4：开启生物识别 → 登录更顺 → 更常回来
BETA_AHA = 0.45                   # GT1：72h 内完成"首充+生物识别+恢复备份"的真实因果效应
BETA_HOLD = 0.30                  # 账户净值 ≥ $50 → 有理由回来看资产
HOLD_MIN_USD = 50.0
SHOCK_BRIDGE_FAIL = -0.60         # GT4：每次跨链失败（最多计 2 次）
SHOCK_FEE = -0.35                 # GT4：每次手续费冲击（最多计 2 次）
FEE_SHOCK_RATIO, FEE_SHOCK_MIN_USD = 0.03, 1.5     # (服务费+gas)/金额 ≥3% 且 ≥$1.5 视为冲击
SHOCK_NETWORTH = -0.40            # GT4：14 天内净值下降 ≥30%（起点净值 ≥$20），30 天冷却
NW_DROP_RATIO, NW_MIN_USD, NW_COOLDOWN = 0.30, 20.0, 30
MAX_SESSIONS = 8
# 日内节律：当地时间每小时的相对权重（晚 20–21 点最高、凌晨 3–4 点最低，峰谷约 10 倍）
HOURLY_LOCAL_WEIGHT = [0.9, 0.6, 0.4, 0.3, 0.3, 0.4, 0.7, 1.1, 1.5, 1.7, 1.8, 1.9,
                       2.0, 2.0, 1.9, 1.9, 2.0, 2.2, 2.5, 2.9, 3.2, 3.2, 2.7, 1.7]
# 各地区层级的代表性时区（当地 = UTC + 偏移小时）：T1 近似北美/西欧混合，T2 中东/东欧，T3 东南亚
TIER_UTC_OFFSET_H = [-1, 3, 7]

# ============ 5. 引导行为（GT1 选择偏差：z 越高越容易完成） ============
ONBOARD_Z = 0.80                  # 引导完成概率对 z 的敏感度
BIO_DAY0_LOGIT, BIO_LATER_LOGIT = -0.10, -2.80
BACKUP_DAY0_LOGIT, BACKUP_LATER_LOGIT = -0.30, -3.00
FIRST_DEP_Z = 0.50
FIRST_DEP_DAY0_ADJ = 1.40         # 注册当天引导页"立即充值"：首充概率更高
WALLET_LATER_P = 0.50
AHA_WINDOW_DAYS = 3.0             # 72 小时

# ============ 6. 交易：链、代币、费用、失败 ============
CHAINS = ["ethereum", "arbitrum", "base", "bsc", "polygon", "solana"]
CHAIN_P = np.array([0.22, 0.14, 0.18, 0.20, 0.10, 0.16])
CHAIN_TOKENS = {"ethereum": ["ETH", "USDT", "USDC"], "arbitrum": ["ETH", "USDC", "ARB"],
                "base": ["ETH", "USDC"], "bsc": ["BNB", "USDT"], "polygon": ["POL", "USDC"],
                "solana": ["SOL", "USDC"]}
GAS_MEDIAN_USD = np.array([3.0, 0.10, 0.04, 0.15, 0.03, 0.01])
GAS_DAY_SIGMA, GAS_TX_SIGMA = 0.35, 0.40
ETH_GAS_SPIKE_DAYS, ETH_GAS_SPIKE_MULT, CRASH_GAS_MULT = 8, 3.0, 2.0
SPONSORED_CHAINS = {"arbitrum", "base"}      # L2 上由 Aurora 的 paymaster 代付 gas（账户抽象）
SWAP_FEE_RATE = 0.0085                       # Aurora 兑换服务费 0.85%（收入）
BRIDGE_FEE_RATE, BRIDGE_FEE_MIN = 0.0025, 1.00
BRIDGE_FAIL_P = np.array([0.03, 0.04, 0.04, 0.07, 0.05, 0.10])
FAIL_P = {"deposit": 0.03, "swap": 0.02, "transfer_out": 0.01, "withdraw": 0.01}
FAIL_REASONS = {"deposit": ["ONRAMP_DECLINED"], "swap": ["SLIPPAGE_EXCEEDED"],
                "bridge": ["BRIDGE_TIMEOUT", "INSUFFICIENT_LIQUIDITY"],
                "transfer_out": ["INSUFFICIENT_GAS"], "withdraw": ["RISK_REVIEW_REJECTED"]}
EARN_APY = 0.08
EARN_REDEEM_P = 0.06
CRASH_DEPOSIT_MULT, CRASH_WITHDRAW_MULT, CRASH_REDEEM_MULT = 0.5, 3.0, 3.0

# ============ 7. 市场（GT6） ============
MKT_DRIFT, MKT_VOL = 0.0006, 0.022
CRASH_START, CRASH_DAYS = "2026-03-09", 7
CRASH_RETURNS = [-0.06, -0.09, -0.04, -0.07, 0.02, -0.05, -0.03]   # 一周累计约 -28%
REBOUND_DAYS, REBOUND_DRIFT = 14, 0.008

# ============ 8. Push（不改变活跃概率，只是事件） ============
PUSH_DAILY_P, PUSH_INSTALLED_DAYS, PUSH_CLICK_P = 0.40, 45, 0.25

# ============ 9. 召回实验（GT5） ============
COUPON_VALUE_USD = 5.0            # 跨链服务费减免券：有效期内第一笔成功跨链的服务费最多减 $5（按实际抵扣计成本）
VALUE_TIER_RULE = [("high", 200.0), ("mid", 20.0), ("low", 0.0)]   # 按分组前累计充值金额（美元）
DESIGNED_UPLIFT_PP = {"high": 5.0, "mid": 5.0, "low": 0.0}
TREAT_LOGIT = {"high": 0.34, "mid": 0.60, "low": 0.0}   # 校准后使 14 天回流约 +5pp
REDEEM_P = {"high": 0.60, "mid": 0.50, "low": 0.15}     # 持券用户窗口内每个活跃日"专门去用券跨链"的概率
