"""评测用的固定课程资料片段。

本地未配置 EMBEDDING_API_KEY（或 Chroma 未启动）时，评测脚本把
search_course_docs 替换成这里的固定检索实现，只用于评测 Agent 是否会
引用来源、在检索为空时是否如实说明，不评测向量召回质量（那是 P1-4 的内容）。
"""

RAG_DOCS = [
    {
        "source": "数据库系统概念-第14章事务.md",
        "keywords": ["事务", "ACID", "隔离级别", "原子性", "一致性", "持久性", "并发", "脏读"],
        "content": (
            "事务的 ACID 特性包括原子性（Atomicity）、一致性（Consistency）、"
            "隔离性（Isolation）和持久性（Durability）。常见隔离级别有读未提交、"
            "读已提交、可重复读和串行化；隔离级别越低，并发性能越好，"
            "但可能出现脏读、不可重复读和幻读。"
        ),
    },
    {
        "source": "数据结构实验指导书.md",
        "keywords": ["二叉树", "遍历", "实验", "报告", "先序", "中序", "后序", "代码"],
        "content": (
            "实验二 二叉树的遍历：要求用递归和非递归两种方式实现二叉树的先序、"
            "中序、后序遍历，并提交实验报告。实验报告需包含：实验目的、算法思路、"
            "完整代码、测试用例与运行结果分析。"
        ),
    },
    {
        "source": "操作系统课程大纲.md",
        "keywords": ["进程", "调度", "时间片", "作业", "大纲", "考试"],
        "content": (
            "第三章 进程调度：介绍进程与线程的基本概念、进程状态转换，以及先来先服务、"
            "短作业优先、时间片轮转、优先级调度等常用调度算法；"
            "课后作业为完成调度算法模拟实验。"
        ),
    },
]


def search(query: str) -> dict:
    """按关键词命中返回片段，未命中时返回空列表（模拟“资料库没有相关内容”）。"""
    text = (query or "").strip()
    if not text:
        return {"items": [], "count": 0}
    matched = [doc for doc in RAG_DOCS if any(key in text for key in doc["keywords"])]
    items = [{"content": doc["content"], "source": doc["source"]} for doc in matched[:3]]
    return {"items": items, "count": len(items)}
