"""全局配置：所有策略参数集中在此，改数字即调策略，无需动逻辑。

魔改自 NMAFC 神经形态记忆机制：
  · 三层分类衰减（CoreAnchor 永不衰减 / ActiveContext 中速 / EphemeralState 快速）
  · LTP 强化（命中时权重重置、巩固指数 k+1、衰减时钟重置）
  · 巩固晋升（k 达阈值晋升永久层）
  · 连续权重驱动检索排序，活跃度越高越易浮到前列
"""

# ---- 原文窗口 ----
RECENT = 15          # 最近原文进上下文的条数
RAW_MAX = 500        # 原文库单会话上限，超出自动轮转（已压缩的旧原文优先淘汰）

# ---- 三层衰减参数（按轮次，NMAFC 原值） ----
LAMBDA_CORE = 0.0       # CoreAnchor：永不衰减
LAMBDA_ACTIVE = 0.005  # ActiveContext：~139 轮半衰期
LAMBDA_EPHEMERAL = 0.69  # EphemeralState：~1 轮半衰期
ETA = 0.15             # 巩固减速系数：λ_eff = λ_base · e^(-η·k)

# ---- 巩固晋升 ----
REM_INTERVAL = 10     # 每多少轮跑一次巩固
K_PROMOTE = 10        # 巩固指数达到此值晋升 CoreAnchor
CORE_DEMOTE_K = 0     # Core 降级阈值：0=永不降级；设为正数时，Core 条目 k 经衰减降到此值以下降回 Active，防 Core 无限膨胀

# ---- 压缩触发（活跃度驱动，保留原文） ----
COMPRESS_USE = 3     # 原文命中次数达到此值触发压缩（兜底阈值）
COMP_WIN = 30        # 单次压缩窗口最大条数

# ---- 梦境主动整理（参考 DSH compaction 锁式压缩） ----
DREAM_INTERVAL = 50  # 每多少轮触发一次主动梦境（比 REM 更深层整理）
DREAM_MERGE = True   # 梦境时合并重叠摘要区间
DREAM_PRUNE = True   # 梦境时清理极低权重 Ephemeral 条目

# ---- 检索召回 ----
TOP_K = 5           # 压缩库召回条数
RAW_TOP_K = 8       # 原文库兜底召回条数

# ---- 少 token 模式 ----
TOKEN_BUDGET = 2000  # 上下文 token 预算，超出先裁对话再裁摘要
SUMMARY_CHAR_CAP = 100  # 单条摘要在上下文中最大字符数，超出截断，避免单条过长吃掉预算

# ---- 记忆去重 ----
MEM_DEDUP_THRESHOLD = 0.80  # 余弦相似度超过此值视为重复，不重复写入

# ---- 回忆触发快速路径 ----
RECALL_FAST_HINTS = [
    # 显式回忆
    "还记得", "记得吗", "之前", "上次", "说过", "那个", "之前说",
    "之前聊", "之前提", "你说过", "我们说", "约定",
    # 模糊指代
    "他", "她", "它", "那件事", "那个人", "那个",
    # 追问
    "为什么", "怎么", "后来", "然后呢", "继续说",
]

# ---- 本地向量 ----
VEC_DIM = 128       # 字符 bigram 哈希向量维度
COS_MIN = 0.05      # 向量余弦最低门槛，低于此值且无关键词命中视为无关，直接过滤

# ---- 倒排索引 + 编号回溯 ----
INDEX_AUTO = True    # 写入时自动维护倒排索引，加速关键词检索
INDEX_FILE = "index.json"  # 倒排索引持久化文件名

# ---- 停用字 ----
# 高频通用字（模板、助词、标点）在所有条目中都出现，不区分主题，从索引和评分中排除
STOP_CHARS = set("的第件事详细内容回应我们你们他她它们和与及或是在有没不也都很就还要去来能会做说看给带")

# ---- 模型分工 ----
SUMMARY_MODEL = "CHAT_MODEL"    # 主模型：摘要，保角色扮演质量
EXTRACT_MODEL = "SMALL_MODEL"   # 小模型：条目抽取与触发判断，省成本

# ---- API ----
API_BASE = "https://API_BASE/v1/chat/completions"
API_KEY = "API_KEY"
