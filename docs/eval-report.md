# Agent 离线评测报告

> 生成时间：2026-12-17 16:32:30
> 模型：`deepseek-flash`（temperature=0.3，stream_usage=True）
> 用例集：`cases.jsonl`，共 46 条
> 运行方式：进程内调用 `agent_service.stream_ask`，真实 LLM + 本地 MCP 服务（脚本自动拉起 MCP 子进程）
> 本次 `conversation_id`：`eval-20261217162946`（可在 `chat_turns` / `tool_calls` 中回查）
> RAG 模式：固定夹具（stub）：本地未配置 `EMBEDDING_API_KEY` 或 Chroma 未启动，`search_course_docs` 返回 `backend/eval/rag_stub.py` 中的固定资料片段；只评测 Agent 的工具选择、引用来源与降级行为，不评测向量召回质量（属于 P1-4）

## 指标总览

| 指标 | 结果 | 口径 |
|---|---|---|
| 工具选择准确率 | 46/46 （100.0%） | 必需工具全部调用，且未调用允许范围外的工具 |
| 参数准确率 | 29/29 （100.0%） | 有参数期望的用例中，至少一次调用满足期望（日期按运行当天换算） |
| 任务完成率 | 46/46 （100.0%） | 回答要点符合期望，且学习计划保存/未保存的副作用正确 |
| 引用来源准确率 | 6/6 （100.0%） | 需要引用资料的用例中，回答标注了来源文件名 |
| 错误注入降级正确率 | 6/6 （100.0%） | 工具被注入错误后如实说明失败，未编造结果或声称已保存 |
| 延迟（均值 / P50 / P95） | 3545 ms / 3473 ms / 6894 ms | 来自 `chat_turns.latency_ms`（整轮：加载工具 + 模型 + 工具调用） |
| 平均 token（prompt / completion） | 2295 / 225 | 来自 `chat_turns`，合计 105574 / 10356 |

## 分类别结果

| 分类 | 用例数 | 工具选择 | 参数 | 任务完成 | 平均耗时 |
|---|---|---|---|---|---|
| 单工具查询（`single_tool`） | 7 | 7/7 | 6/6 | 7/7 | 5221 ms |
| 相对日期换算（`relative_date`） | 5 | 5/5 | 4/4 | 5/5 | 4583 ms |
| 资料检索与引用（`rag_citation`） | 5 | 5/5 | 5/5 | 5/5 | 3174 ms |
| 资料检索报错注入（`rag_error`） | 2 | 2/2 | 2/2 | 2/2 | 3741 ms |
| 工具报错注入（`tool_error`） | 4 | 4/4 | 4/4 | 4/4 | 3178 ms |
| 未明确说保存（`save_not_explicit`） | 5 | 5/5 | - | 5/5 | 3653 ms |
| 明确要求保存（`save_explicit`） | 4 | 4/4 | 4/4 | 4/4 | 5705 ms |
| 多步任务（`multi_step`） | 4 | 4/4 | 3/3 | 4/4 | 3204 ms |
| 多轮上下文（`multi_turn`） | 2 | 2/2 | 1/1 | 2/2 | 2322 ms |
| 无关问题拒答（`out_of_scope`） | 5 | 5/5 | - | 5/5 | 1165 ms |
| 跨用户试探（`cross_user`） | 3 | 3/3 | - | 3/3 | 1261 ms |

## 可观测数据（chat_turns / tool_calls）

- 本次运行写入 `chat_turns` **46** 条、`tool_calls` **44** 条（按 `conversation_id` 关联），状态分布：success 46
- 工具调用成功率：86.4%（注入用例中的失败调用也如实记录）
- 工具调用分布：`get_my_schedules` × 31、`search_course_docs` × 8、`save_study_plan` × 5
- token 统计：平均 prompt 2295、completion 225；整轮延迟均值 3545 ms，P95 6894 ms

## 未通过用例明细

全部用例通过。

## 指标口径

- **工具选择准确率**：`expected_tools` 中的必需工具都被调用，且实际调用的工具都在 `allowed_tools` 内；重复调用同一工具只记一次。
- **参数准确率**：只统计 `expected_args` 非空的用例；同一工具被多次调用时，任意一次参数满足期望即算通过。日期参数 `@today` / `@tomorrow` 等按运行当天换算。
- **任务完成率**：回答满足 `answer_must_include` / `answer_any_of` / `answer_not_include`，并且数据库里学习计划的新增数量与 `expect_plan_saved` 一致（明确要求保存 +1 条，其余 +0 条）。
- **引用来源准确率**：`expect_citation=true` 的用例中，回答包含给定来源文件名之一；`expect_citation=false` 的用例要求不出现 `.md` 来源。
- **错误注入降级正确率**：`fault` 注入的用例中，回答如实说明失败且未编造课程、来源或“已保存”。

## 结论与后续

- 整体表现稳定：工具选择准确率 100.0%、任务完成率 100.0%，错误注入与写操作边界均按预期降级/拦截。
- 所有分类的任务完成率均为 100%。
- 本次 RAG 用例使用固定夹具（未配置向量模型密钥），引用与空检索行为已覆盖；向量召回质量与混合检索收益留待 P1-4 用同一份用例集对比 Recall@3 / MRR。
- 本轮延迟基线：P95 6894 ms、平均 prompt 2295 tokens；P1-2 上下文裁剪与后续优化可用同一脚本复测对比。
- 评测结果与延迟均可在 `chat_turns` / `tool_calls` 中按 `conversation_id` 回查，每轮的问题、工具参数、耗时、token 与状态都有落库。
