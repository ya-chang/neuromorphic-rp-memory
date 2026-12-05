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
CORE_DEMOTE_K = 50    # Core 降级阈值：Core 条目长期未命中超过此轮数降回 Active，防膨胀

# ---- 压缩触发（活跃度驱动，保留原文） ----
COMPRESS_USE = 3     # 原文命中次数达到此值触发压缩（兜底阈值）
COMP_WIN = 30        # 单次压缩窗口最大条数
SUMMARY_UPDATE_INTERVAL = 50  # 每多少轮尝试增量更新已有摘要，补充新信息

# ---- 梦境主动整理（参考 DSH compaction 锁式压缩） ----
DREAM_INTERVAL = 50  # 基础梦境间隔
DREAM_MIN_INTERVAL = 20  # 数据量小时的最小间隔
DREAM_MAX_INTERVAL = 100  # 数据量大时的最大间隔
DREAM_MERGE = True   # 梦境时合并重叠摘要区间
DREAM_PRUNE = True   # 梦境时清理极低权重 Ephemeral 条目
DREAM_SEMANTIC_MERGE = True  # 梦境时语义相似摘要也合并（不只按区间）

# ---- 检索召回 ----
TOP_K = 5           # 压缩库召回条数
RAW_TOP_K = 8       # 原文库兜底召回条数

# ---- 评分权重（可配置，无需改代码） ----
KW_WEIGHT = 0.5     # 关键词命中权重（单字计）
COS_WEIGHT = 1.5    # 向量余弦权重
IMP_WEIGHT = 0.1    # 重要性加成权重
K_WEIGHT = 0.05     # 巩固指数加成权重

# ---- 少 token 模式 ----
TOKEN_BUDGET = 2000  # 上下文 token 预算，超出先裁对话再裁摘要
SUMMARY_CHAR_CAP = 100  # 单条摘要在上下文中最大字符数

# ---- 记忆去重 ----
MEM_DEDUP_THRESHOLD = 0.80  # 余弦相似度超过此值视为重复

# ---- 回忆触发快速路径 ----
RECALL_FAST_HINTS = [
    # 显式回忆
    "还记得", "记得吗", "之前", "上次", "说过", "那个", "之前说",
    "之前聊", "之前提", "你说过", "我们说", "约定",
    # 模糊指代
    "他", "她", "它", "那件事", "那个人", "那个",
    # 追问
    "为什么", "怎么", "后来", "然后呢", "继续说",
    # 扩展：委婉回忆
    "那时候", "那时候的事", "当时", "从前", "早先", "之前的事",
    "那回", "那阵", "上次聊的", "之前聊的", "提到的", "说过的",
]

# ---- 本地向量 ----
VEC_DIM = 256       # 字符 bigram 哈希向量维度（提升减少碰撞）
COS_MIN = 0.05      # 向量余弦最低门槛

# ---- 倒排索引 + 编号回溯 ----
INDEX_AUTO = True    # 写入时自动维护倒排索引
INDEX_FILE = "index.json"  # 倒排索引持久化文件名
INDEX_PER_SESSION = False  # True=按会话分文件索引，大库时减少全量序列化

# ---- 停用字 ----
STOP_CHARS = set("的第件事详细内容回应我们你们他她它们和与及或是在有没不也都很就还要去来能会做说看给带")

# ---- 文件/图片库衰减 ----
FILE_LAMBDA = 0.003  # 文件库衰减率（比 Active 稍慢，文件条目长期有效）
IMAGE_LAMBDA = 0.005  # 图片库衰减率（与 Active 一致）

# ---- 批量写入 ----
BATCH_INDEX_SAVE = True  # 批量写入时延迟索引落盘，最后一次性保存

# ---- 原子写 ----
ATOMIC_WRITE = True  # JSON 写入用临时文件+rename，防崩溃损坏

# ---- 会话归档 ----
ARCHIVE_THRESHOLD = 200  # 原文超过此条数时提示可归档

# ---- 本地摘要 ----
LOCAL_SUMMARY_MAX_CHARS = 120  # 本地摘要最大字符数

# ---- 模型分工 ----
SUMMARY_MODEL = "CHAT_MODEL"    # 主模型：摘要
EXTRACT_MODEL = "SMALL_MODEL"   # 小模型：条目抽取与触发判断

# ---- API ----
API_BASE = "https://API_BASE/v1/chat/completions"
API_KEY = "API_KEY"
