"""全局配置：所有策略参数集中在此，改数字即调策略，无需动逻辑。

魔改自 NMAFC 神经形态记忆机制：
  · 三层分类衰减（CoreAnchor 永不衰减 / ActiveContext 中速 / EphemeralState 快速）
  · LTP 强化（命中时权重重置、巩固指数 k+1、衰减时钟重置）
  · 巩固晋升（k 达阈值晋升永久层）
  · 连续权重驱动检索排序，活跃度越高越易浮到前列
"""

# ---- 原文窗口 ----
RECENT = 15          # 最近原文进上下文的条数

# ---- 三层衰减参数（按轮次，NMAFC 原值） ----
LAMBDA_CORE = 0.0       # CoreAnchor：永不衰减
LAMBDA_ACTIVE = 0.005  # ActiveContext：~139 轮半衰期
LAMBDA_EPHEMERAL = 0.69  # EphemeralState：~1 轮半衰期
ETA = 0.15             # 巩固减速系数：λ_eff = λ_base · e^(-η·k)

# ---- 巩固晋升 ----
REM_INTERVAL = 10     # 每多少轮跑一次巩固
K_PROMOTE = 10        # 巩固指数达到此值晋升 CoreAnchor

# ---- 压缩触发（活跃度驱动，保留原文） ----
COMPRESS_USE = 3     # 原文命中次数达到此值触发压缩（兜底阈值）
COMP_WIN = 30        # 单次压缩窗口最大条数

# ---- 检索召回 ----
TOP_K = 5           # 压缩库召回条数
RAW_TOP_K = 8       # 原文库兜底召回条数

# ---- 少 token 模式 ----
TOKEN_BUDGET = 2000  # 上下文 token 预算，超出先裁对话再裁摘要

# ---- 本地向量 ----
VEC_DIM = 128       # 字符 bigram 哈希向量维度

# ---- 模型分工 ----
SUMMARY_MODEL = "CHAT_MODEL"    # 主模型：摘要，保角色扮演质量
EXTRACT_MODEL = "SMALL_MODEL"   # 小模型：条目抽取与触发判断，省成本

# ---- API ----
API_BASE = "https://API_BASE/v1/chat/completions"
API_KEY = "API_KEY"
