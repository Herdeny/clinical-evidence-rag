# 项目代码导航

当前已完成检索、开放式证据QA的HTTP功能验收和SQLite原始轨迹保存。报告抽取已有离线实现及公开数据对照，上传接口7个真实HTTP请求验收通过，原图与SQLite成功／坏图两条轨迹可回查。

当前开发位置、完整历史、合作约定和后续目标见 [PROJECT_CONTEXT.md](../PROJECT_CONTEXT.md)。本文件只说明当前代码职责与阅读顺序。

## 先读一条问答请求怎样执行

```text
api.py：evidence_qa
  → _validate_qa_payload：检查请求和本次服务预算
  → _execute_qa_request：执行请求、记录调用、保存原件
      → retrieval_service.py：run_evidence_qa
          → 普通检索，或 evidence_review.py 的已有LangGraph
          → qa_core.py：answer_evidence_question
      → retrieval_results_io.py：save_api_trace
  → _build_qa_response：返回结论、证据、缺口和用量
```

先读 `evidence_qa` 和 `run_evidence_qa`，再沿调用查看自己关心的检索、图节点或生成函数。模型和数据库由生命周期创建，不在每个业务函数内重新创建。

## 业务与服务

| 文件 | 主要职责 | 优先阅读的函数 |
| --- | --- | --- |
| [api.py](../api.py) | HTTP schema、生命周期、请求追踪和错误响应；把业务结果映射成HTTP响应 | `create_app`、`evidence_qa`、`_execute_qa_request` |
| [retrieval_service.py](../retrieval_service.py) | CLI／HTTP共用模型和检索资源构造；普通RAG与有限补查问答编排 | `build_retriever`、`search_evidence`、`run_evidence_qa` |
| [qa_core.py](../qa_core.py) | 单次生成和批量业务；开放式、选择题与指定说明书各有自己的任务约束 | `answer_evidence_question`、`answer_multiple_choice`、`answer_label_question` |
| [evidence_review.py](../evidence_review.py) | 证据评估、缺口查询、检索图，以及独立的回答审查／修订 | `build_evidence_retrieval_graph`及三个对应节点 |
| [report_extraction.py](../report_extraction.py) | 图片直读、OCR文字抽取、布局区域、字段判分及原响应重校验 | `extract_report_image_file`、`extract_report_items`、`iter_report_extractions` |

开放式QA保留每条结论自己的证据ID及限制。选择题和说明书的旧benchmark提示及评分协议独立保留；引用身份有效不等于医学支持已得到独立验证。

报告上传从`api.extract_report`进入`_execute_report_request`，原件由`retrieval_results_io.save_report_upload`按摘要保存；调用`report_extraction.extract_report_image_file`后写入SQLite的`report_traces`，再由`_build_report_response`返回五字段和整图来源。批量报告图片分支复用同一单图函数，不构建伪评测表来调用HTTP。

## 检索与模型适配

| 文件 | 职责 |
| --- | --- |
| [retrieve_core.py](../retrieve_core.py) | NumPy Dense及Qdrant查询，返回共同的证据字段 |
| [retrieve_bm25.py](../retrieve_bm25.py) | 分词、内存BM25、指定来源BM25及Lucene磁盘索引适配 |
| [retrieve_rrf.py](../retrieve_rrf.py) | 按排名融合；不同查询的原分数不直接比较 |
| [rerank_core.py](../rerank_core.py) · [reranker_adapter.py](../reranker_adapter.py) | 固定候选重排与模型适配 |
| [query_rewrite.py](../query_rewrite.py) | 普通改写或按证据缺口生成一条查询 |
| [embedding_adapter.py](../embedding_adapter.py) | 沿用LangChain接口，集中模型构造及FP32输出归一化 |
| [embedding_index.py](../embedding_index.py) · [embedding_cache_io.py](../embedding_cache_io.py) | 分批编码、缓存身份、恢复、Qdrant入库与完整索引复用 |

## 数据、评测和保存

| 文件 | 职责 |
| --- | --- |
| [benchmark_data.py](../benchmark_data.py) | 各公开数据协议的读取；在线正文读取不依赖查询或gold |
| [benchmark_eval.py](../benchmark_eval.py) | Python检索指标、选择题评分及已有LLM判分结果的聚合 |
| [retrieval_results_io.py](../retrieval_results_io.py) | 流式JSONL、运行记录、防覆盖、SQLite原始轨迹及共同模型调用统计 |
| [run_benchmark_eval.py](../run_benchmark_eval.py) | 选择数据、构造资源、调用业务并保存结果的CLI入口 |
| [run_reranking_eval.py](../run_reranking_eval.py) | 固定候选的重排评测入口 |
| [run_query_rewrite_batch.py](../run_query_rewrite_batch.py) | 批量生成并保存改写；检索对照复用已存改写 |

`run_benchmark_eval.py`仍混有多种任务的配置与执行，是后续按任务整理的重点。此次没有改变它的参数、默认运行命名或评分流程。

## 配置与本地数据

- [configs/api_config.json](../configs/api_config.json)：API语料、检索后端、QA／报告开关、模型选择、输入预算、上传目录和SQLite位置。
- [configs/embedding_profiles.json](../configs/embedding_profiles.json)、[重排配置](../configs/reranker_profiles.json)、[LLM配置](../configs/llm_profiles.json)：公开模型参数和固定版本。
- [scripts/project_env.sh](../scripts/project_env.sh)：把模型、Torch及辅助缓存放在本项目中。
- `data/`：公开原件及其派生输入；来源和处理见[数据说明](data_acquisition_and_processing.md)。
- `cache/`：模型、文档向量、Qdrant数据与 `api/requests.sqlite3`。
- `results/`：真实运行原件、准备清单、逐题轨迹及离线核对附件。

命令继续使用 `--config`、`--model-name` 和可选稳定 `--run-name`。本地数据、缓存及真实实验原件默认不进入Git。

## 代码组织约定

- 路由负责HTTP，服务函数负责业务编排，检索器负责取证据，保存模块负责记录。
- 输入和模型输出在对应边界集中检查；预算、来源、引用和缓存身份保护保留明确归属。
- 相同的调用统计与保存流程共用实现；新增模块需要独立职责。
- 核心业务由学习者编写；配置、格式校验和I/O配套由助手承担。真实模型与服务由学习者运行。
- 函数长度用于发现职责混杂；以读者能否看清输入、步骤、输出判断可读性。

实测效果及其范围见[README](../README.md)、[公开评测记录](benchmark_scope.md)；实际工程问题见[工程复盘](engineering_issues.md)。
