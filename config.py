"""全局配置：所有策略参数集中在此，改数字即调策略，无需动逻辑。"""

# ---- 原文窗口 ----
RECENT = 15          # 最近原文进上下文的条数

# ---- 活跃度驱动压缩 ----
COMPRESS_USE = 3     # 原文被检索命中达到此次数才压缩（未活跃不压缩）
COMP_WIN = 30        # 单次压缩窗口最大条数，超出分段压缩

# ---- 检索召回 ----
TOP_K = 5           # 压缩库召回条数
RAW_TOP_K = 8       # 原文库兜底召回条数
DECAY_DAYS = 14     # 时间衰减周期（天）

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
