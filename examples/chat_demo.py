#!/usr/bin/env python3
"""聊天循环接入示例：拼上下文 + 工具兜底。"""
from memory_store import MemoryStore

store = MemoryStore("memory")
store.set_persona("s1", "你是傲娇剑灵少女，语气带嫌弃但心软")


def call_chat_model(ctx, tools=None):
    """替换成你的聊天模型调用。tools 为记忆工具，模型主动要求时调用。"""
    # 示例：直接返回，真实环境接你的 LLM
    return "（剑灵少女别过头）哼，约定我可没忘。"


def chat(session_id, user_msg):
    # 两级触发：关键词 + 模型判断
    recall = store.should_recall(user_msg)
    ctx = store.build_context(session_id, user_msg, recall=recall)
    # memory_tool 注册为工具，模型主动要求时查更深
    reply = call_chat_model(ctx, tools={"memory": store.memory_tool})
    store.add_text(session_id, "user", user_msg)
    store.add_text(session_id, "assistant", reply)
    return reply


if __name__ == "__main__":
    # 写入若干轮对话
    for i in range(20):
        chat("s1", f"第{i}轮 用户说我们约定一起去海边看日出")
    # 触发回忆
    print(chat("s1", "还记得去海边的约定吗"))
    # 导出 MD 查看
    print("\n--- 记忆库导出 ---")
    print(store.export_md("s1"))
