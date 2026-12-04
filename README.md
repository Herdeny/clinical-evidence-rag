<h1 align="center">Clinical Evidence RAG</h1>

<p align="center"><strong>基于多源循证检索与多模态报告解析的医疗辅助决策系统</strong></p>
<p align="center">面向临床证据查询：找到依据、核对适用条件、定位原文，并说明还缺什么。</p>

<p align="center">
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="LangChain" src="https://img.shields.io/badge/LLM-LangChain-1C3C3C">
  <img alt="Qwen3 Embedding and Reranker" src="https://img.shields.io/badge/Retrieval-Qwen3-7C3AED">
  <img alt="Development in progress" src="https://img.shields.io/badge/Status-In%20Development-F59E0B">
</p>

<p align="center">
  <a href="#overview">项目概览</a> ·
  <a href="#architecture">系统架构</a> ·
  <a href="#quickstart">快速开始</a> ·
  <a href="#evaluation">实测结果</a> ·
  <a href="#docs">文档导航</a> ·
  <a href="#roadmap">开发路线</a>
</p>

---

> **当前阶段 · 2026-12-05**：已完成23,898,701条MedRAG/PubMed的Lucene索引及LangGraph有限补查链路。FDARxBench已适配699份有效说明书、32,245段及17,207题：项目开发3,696题上，普通Top-10问答83.82%，带评估的1轮／最多2轮检索为83.79%／86.96%，全标签对照90.91%。2轮相对1轮净增加117题、总tokens增加17.29%；改善主要集中于引入新段落的问题，仍保留退步与离线判分波动。PubMedQA 500题补查无净收益。MedRepBench报告图像对照已实测：可读686份上，图片直读／OCR原文的LLM五字段平均召回80.07%／55.37%，保留图片直读默认及OCR负结果。FastAPI检索及开放式证据QA、SQLite轨迹均已真实联调；QA的10个HTTP请求共3次Flash调用、10,598 tokens，逐结论引用、请求追踪与原始响应保存通过。本例首轮充分、未触发补查，不作为准确率或补查收益。报告图片上传另完成7个HTTP请求：1次Flash、1,878 tokens，4个项目及2条SQLite轨迹可回查，仅验证接口功能。产品识别、三源核对、PDF报告、字段精确定位、报告到证据链及MIRAGE最终对标仍待完成。

<a id="overview"></a>

## ✨ 项目概览

临床证据查询需要同时判断“材料说了什么”和“材料是否适用于当前问题”。同样是一份发现肺结节的胸部 CT 报告，筛查、偶发发现和检查目的缺失，会影响应该查阅的框架与需要确认的条件。

本项目从**报告与指南匹配**切入，逐步扩展到**药品说明书与医学文献核对**。目标是让每条判断对应可回查的证据，并区分三种情况：已有材料能够回答、病例条件需要确认、来源证据需要补查。

| 验证任务 | 重点检查 | 当前进度 |
|:---|:---|:---|
| **CT 报告与指南匹配** | 筛查／偶发场景、适用条件、必要澄清和证据位置 | 已有来源快照与原型联调；公开专项benchmark待选，自建题已退出评测 |
| **用药证据核对** | 正确产品、说明书章节、特殊人群与合并用药条件 | FDARxBench给定标签内位置检索、3,696题问答／拒答及有限补查对照已实测；产品识别及三源核对待完成 |
| **三类来源共同查证** | 区分指南推荐、产品说明和论文研究发现 | 历史多源解析原型保留；当前公开PubMed单库有限补查已实测，跨来源任务与补查待完成 |
| **报告多模态输入** | PDF／扫描件／截图的字段、数字、单位、否定词与原文位置 | MedRepBench完整818条直读／OCR对照已实测；可读686份主LLM平均字段召回80.07%／55.37%，保留OCR失败与布局区域；PDF及精确字段定位待完成 |

<a id="features"></a>

## 🎯 核心设计与实现

| 设计重点 | 已有实现或实验 | 代码与记录 |
|:---|:---|:---|
| **多源数据与统一证据格式** | HTML、PDF、JATS、SPL 分别解析，统一保存证据 ID、来源身份及位置 | [数据处理流程](docs/data_acquisition_and_processing.md) · [解析模块](scripts/data/medical_corpus_parsing.py) |
| **可比较的检索策略** | 自行实现 Dense 相似度与 Top-K、BM25 检索封装、RRF 融合 | [Dense](retrieve_core.py) · [BM25](retrieve_bm25.py) · [RRF](retrieve_rrf.py) |
| **固定候选重排** | 在相同 Dense Top-100 上比较 Qwen3 4B／8B 与 BGE，保留原排名和候选身份 | [重排核心](rerank_core.py) · [候选加载](frozen_candidates_io.py) |
| **可选查询改写** | LangChain＋DeepSeek 结构化输出；BM25、Dense、RRF 共用原问题／改写对照入口 | [改写核心](query_rewrite.py) · [统一评测入口](run_benchmark_eval.py) |
| **证据充分性评估** | 显式区分临床决策、文献研究和说明书问答，不用gold路由；模型充分性不是独立医学真值 | [评估核心](evidence_review.py) · [说明书开发对照](docs/benchmark_scope.md#fdarxbench-label-agent-dev-result) |
| **有限检索补查** | LangGraph最多2轮、缺口查询、原始排名融合与停止；说明书1／2轮83.79%／86.96%，PubMedQA无净收益，均保留可选开关 | [检索图与节点](evidence_review.py) · [QA入口](run_benchmark_eval.py) |
| **回答后证据审查** | 完整02轮455/499可用；同499份返回按可回映格式规则离线重校验490/499，9条仍拒绝；模型医学判断尚未经独立人工复核 | [审查核心](evidence_review.py) · [复盘记录](docs/benchmark_scope.md#pubmedqa-bm25-rag-dev) |
| **受控审查图** | 500条原回答同轮验收：9题各修正一次，挽回2条；最终492／499审查可用，保留7失败及完整成本 | [图构建与节点](evidence_review.py) |
| **有限答案修订** | 同500题14触发，带反馈76.8%／无反馈76.6%，均无净收益；保留原／候选／最终结果、引用及新增成本 | [修订图与迭代器](evidence_review.py) · [配对对照](docs/benchmark_scope.md#answer-revision-no-feedback-dev-500) |
| **说明书开放式问答** | Top-10／全标签及补查预算对照；合法拒答、生成后独立判分、分阶段成本；支持有界题目并发与有序保存 | [问答核心](qa_core.py) · [评分核心](benchmark_eval.py) · [3,696题实测](docs/benchmark_scope.md#fdarxbench-label-agent-dev-result) |
| **报告图像字段抽取** | 完整818条已实测：可读686图作者协议61.72%；判分提示更新后44失败，零API格式重校验恢复35、保留9；原响应及LLM判断不改，修改事件与成本可回查 | [报告抽取](report_extraction.py) · [实测与评价限制](docs/benchmark_scope.md#medrepbench-offline-revalidation-result) |
| **OCR原文与区域溯源** | 完整818对照已实测；77截断／27空返回、位置解析与LLM错误独立归因，可读字段召回低于图片直读，保留负结果；布局框不作字段定位准确率 | [报告解析](report_extraction.py) · [完整对照](docs/benchmark_scope.md#medrepbench-ocr-818-result) |
| **向量缓存与恢复** | 按数据及模型配置识别缓存，分批提交，支持中断后继续编码 | [编码编排](embedding_index.py) · [缓存 I/O](embedding_cache_io.py) |
| **共享服务与HTTP问答** | CLI／HTTP共用资源；FastAPI单次装配Qwen8B／Qdrant／LLM，检索、普通／有限补查QA及报告图片上传均已联调，分别保留结论引用或原图身份及调用成本 | [共享服务](retrieval_service.py) · [API入口](api.py) · [配置](configs/api_config.json) |
| **SQLite请求轨迹** | 按trace_id保存原始AIMessage、完整执行历史及运行身份；真实3条QA及2条报告轨迹与HTTP／日志逐值核对，错误与中断保存通过离线检查 | [轨迹保存](retrieval_results_io.py) · [问答核心](qa_core.py) |
| **可回查的离线实验** | 保存逐题排名、原始问题、配置、指标、用量及运行记录，分别分析漏检与排序变化 | [评测核心](benchmark_eval.py) · [实测报告](docs/nfcorpus_retrieval_baselines.md) |

当前实验表明，**模型更大、增加 RRF 或增加改写，都需要在固定条件下验证**。例如，当前 BGE 重排降低了强 Dense 基线的排序指标，通用查询改写的收益也很小；这些负向结果与有效结果一起保留。

<a id="architecture"></a>

## 🏗️ 系统架构

下面是**当前已实现的离线检索与评测流程**。检索策略共用数据和评测接口，重排使用已固定的候选，查询改写可以独立开启。

```mermaid
flowchart TD
    Q["原始问题／报告＋问题"] --> V["原查询或已保存的改写表达"]
    W["DeepSeek 结构化查询改写"] --> V
    C["统一语料：id · text · source_id · locator"] --> B["BM25"]
    C --> D["Dense：Embedding＋NumPy／Qdrant Top-K"]
    V --> B
    V --> D
    B --> F["可选 RRF 融合"]
    D --> F
    B --> E["共同评测接口"]
    D --> E
    F --> E
    D --> S["固定 Dense Top-100 候选"]
    S --> R["Cross-Encoder 重排"]
    R --> E
    E --> O["逐题结果＋指标＋配置与来源记录"]
```

**当前医学QA链路**：普通RAG直接检索后作答；可选证据图先评估，必要时按缺口再查一次、融合原始排名并重新评估。每题预算包含初查，重复查询、无新增证据或预算耗尽明确停止，保留实际查询、原始排名与各阶段成本。PubMedQA选择题分支只有generate才调用QA，clarify／stop及技术错误均保存轨迹；500题未证明补查净收益。说明书分支由图管理给定标签内的取材，停止取材后仍按最终实际段落执行一次回答，由回答函数合法作答或拒答；3,696题预算对照已完成。检索与开放式证据QA已通过HTTP功能验收，CLI与HTTP共用检索及模型构造，调用原始响应按trace_id写入SQLite；报告字段到下游证据链、交互式追问及跨来源工具仍待完成。下图展示PubMedQA分支。

```mermaid
flowchart TD
    Q2["医学问题"] --> L["BM25初查：Top-32"]
    L --> G{"启用证据图？"}
    G -->|关闭| A["原问题＋选项＋最终证据作答"]
    G -->|开启| V2["评估当前证据与缺口"]
    V2 -->|充分| A
    V2 -->|缺病例事实| U["记录需澄清／停止原因"]
    V2 -->|缺证据且有预算| W2["生成缺口查询"]
    W2 --> S2["补查并融合各轮原始排名"]
    S2 -->|有新证据| V2
    S2 -->|无新增或失败| U
    V2 -->|预算耗尽或失败| U
    A --> O2["逐题结果、评分、完整历史及成本"]
    U --> O2
```

回答后的审查与答案修订是独立可选流程，本轮未与检索图叠加。此前14条触发题的带反馈／无反馈修订均未超过原RAG，相关负结果继续保留。

| 层次 | 当前使用 | 计划接入 |
|:---|:---|:---|
| 数据解析 | requests、BeautifulSoup、pypdf、XML、JSONL；报告图像直读与DeepSeek OCR对照 | PDF报告输入、字段精确位置与下游证据判断 |
| 检索与排序 | NumPy、rank-bm25、完整PubMed Lucene索引；BGE／Qwen3；Qdrant持久化Dense已在NFCorpus实测 | 医学来源类型、地区、适用场景过滤；大语料Dense验证 |
| LLM 与流程 | LangChain、DeepSeek、Pydantic；LangGraph 证据评估、有限补查、答案审查与修订 | 文献问答评估目标校正、交互式追问与跨来源工具 |
| 运行与交付 | Python CLI、缓存、逐题记录；Qdrant Docker；FastAPI检索／证据QA／报告图片上传及SQLite原始轨迹 | PDF报告、运行记录查询、完整应用Docker交付 |

<a id="quickstart"></a>

## 🚀 快速开始

当前交付入口包括 **CLI 检索与医学QA评测，以及 FastAPI 证据检索与问答服务**。以下命令用于已配置依赖的 Python 3.12 开发环境；本地已验证的环境名为 `all-in-rag`。主要依赖包括 pandas、NumPy、rank-bm25、pytrec-eval、PyTorch、Sentence Transformers、langchain-huggingface、langchain-deepseek 和 tqdm。完整依赖锁定与开箱部署属于后续交付项。

### 1. 获取代码与准备数据

```bash
# 获取项目代码。
git clone https://github.com/Herdeny/clinical-evidence-rag.git
# 进入项目目录。
cd clinical-evidence-rag
# 在本机已有该开发环境时激活它。
conda activate all-in-rag
# 从 BEIR 官方 Hugging Face 镜像准备 NFCorpus，并保存来源记录。
python -m scripts.data.prepare_nfcorpus --source huggingface
```

规范数据目录为 `data/external/nfcorpus/prepared/nfcorpus/`，包含 `corpus.jsonl`、`queries.jsonl` 和 `qrels/`。已有完整数据时，可用 `python -m scripts.data.prepare_nfcorpus --verify-only` 只做复验。

医学主语料的采集、解析、许可筛选与失败记录见[数据处理说明](docs/data_acquisition_and_processing.md)。`data/`、`cache/` 和 `results/` 默认不进入 Git，克隆代码不会自动取得本机语料、模型权重或实验原件。

### 2. 运行 BM25 开发集

```bash
# 使用项目缓存目录运行 BM25，结果保存到 results/。
bash scripts/project_env.sh python -u run_benchmark_eval.py \
  --method bm25 \
  --config configs \
  --data-dir data/external/nfcorpus/prepared/nfcorpus \
  --split dev \
  --run-name nfcorpus_bm25_dev_readme_01
```

该模式不调用生成 API，也不加载 Embedding 权重。每轮保存三份文件：`*_results.jsonl`（逐题结果）、`*_run.json`（文档排名）和 `*_summary.json`（汇总与配置）。同名输出存在时会拒绝覆盖，重跑请使用新的运行编号。

### 3. 切换 Dense、RRF 或改写对照

Dense 与 RRF 需要先准备配置中固定版本的模型快照。当前 Qwen3 配置使用 CUDA；模型与运行设置见 [Embedding 配置](configs/embedding_profiles.json)。包装脚本将 Hugging Face、Torch 等缓存放在项目 `cache/` 下。

| 目的 | 在 BM25 命令基础上调整 |
|:---|:---|
| Qwen3-Embedding-8B Dense | `--method dense --embedding-model qwen3_8b`，并更换 `--run-name` |
| BM25＋Qwen3 Dense RRF | `--method rrf --embedding-model qwen3_8b`，并更换 `--run-name` |
| 比较原问题和保存的改写 | 追加 `--rewrite-results <已保存的改写JSONL路径>`；同一入口输出两组结果 |

改写对照复用保存记录，不会在检索过程中重新请求 API。生成改写记录的入口是 [run_query_rewrite_batch.py](run_query_rewrite_batch.py)，需要可用的 DeepSeek 配置与凭证。固定候选重排使用 [run_reranking_eval.py](run_reranking_eval.py)，完整准备与运行步骤见[重排说明](docs/reranking_runtime_task.md)。

Qdrant后端使用[固定客户端依赖](configs/qdrant_requirements.txt)、[连接配置](configs/qdrant_profiles.json)和根目录Compose文件；当前验证版本为client 1.20.0／server 1.20.3。在已配置的项目环境中准备服务：

```bash
# 在当前项目环境安装固定Qdrant客户端，缓存由项目包装脚本管理。
bash scripts/project_env.sh python -m pip install -r configs/qdrant_requirements.txt
# 启动本项目Qdrant服务，将数据保存到cache/qdrant；Docker权限按本机账户配置执行。
docker compose --env-file /dev/null -f docker-compose.yml up -d qdrant
```

Dense／RRF命令追加`--dense-backend qdrant`即可选数据库后端，`--collection`可指定稳定集合名。同进程迁移对照使用`--method dense --embedding-model qwen3_8b --compare-dense-backends`，复用原评分与保存接口。若已有完整文档缓存，可用`--completed-cache`明确指定含`manifest.json`和`vectors.npy`的目录；省略时按当前环境创建或恢复缓存。集合身份不匹配时会停止，须明确选择对应缓存或另一个集合名。

### 4. 公开医学QA与可选有限补查

先按[公开数据说明](docs/benchmark_scope.md#2026-11-27检索语料也只采用公开发布的数据集)准备PubMedQA独立开发池、完整PubMed索引及索引旁清单，并在项目`.env`配置`DEEPSEEK_API_KEY`；克隆代码不会自动下载完整语料或索引。以下先运行三题普通RAG联调：

```bash
# OpenAI占位值只处理Pyserini导入时未使用的客户端；DeepSeek仍读取自己的密钥。
OPENAI_API_KEY="${OPENAI_API_KEY:-unused-by-local-bm25}" \
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 JAVA_TOOL_OPTIONS="-Xms512m -Xmx4g" \
  bash scripts/project_env.sh python -u run_benchmark_eval.py \
  --config configs \
  --benchmark data/external/pubmedqa_development/prepared/benchmark.json \
  --model-name deepseek_flash \
  --mode rag --task pubmedqa --limit 3 \
  --method bm25 --index cache/indexes/medrag_pubmed/lucene_full_01 --k 32 \
  --run-name pubmedqa_bm25_lucene_rag_dev_readme_01
```

启用有限补查时追加`--agentic-retrieval --max-retrieval-rounds 2`并更换运行名；预算包含初查。评估准则默认`clinical_decision`；文献研究问答可显式追加`--review-task research_qa`。`--task`只选择题库子任务，两个参数职责不同。完整开发比较去掉`--limit 3`，两组保持同问题／模型／索引／k。每轮仍保存逐题结果、汇总及运行配置三份JSON文件；图记录额外包含各轮原始排名、缺口、查询及停止原因。未作答与技术错误均保留在全部题目分母，不以maybe代替未作答。三题只用于联调，效果结论来自完整开发对照。

CT 任务使用原 [run_retrieval_eval.py](run_retrieval_eval.py)，已增量支持 `--review`、`--config`、`--profile` 与 `--result-dir`。开启后逐题评估检索证据，分别保存检索／评估耗时、失败记录及已知用量；关闭时运行纯检索。已完成 3 题真实联调，结构化返回成功，仍观察到过度追问和适用条件判断问题；业务效果尚未通过验证。

**报告图像对照已完成。** 同686份可读报告、同Flash／Pro配置及判分规则，图片直读与OCR原文的LLM五字段平均召回为80.07%／55.37%，作者精确规则对照61.72%／42.64%。OCR的77截断与27空返回使104份未调用字段模型；双方均成功的同题子集仍下降。当前保留图片直读默认，OCR作为可替换对照与布局来源；完整818分母、失败原文、来源缓存及成本均保留，不报缺少gold的CER／字段框准确率。[完整结果及范围](docs/benchmark_scope.md#medrepbench-ocr-818-result)

### 5. 启动检索、问答与报告上传HTTP服务

[服务配置](configs/api_config.json)指定语料、模型、数据库集合及完整文档向量缓存。当前已验收配置为NFCorpus的3,633篇文档、Qwen3-Embedding-8B和`nfcorpus_qwen3_8b`集合；在其他机器上先准备相应数据、模型、Qdrant及匹配缓存，再调整这些路径。已验证FastAPI 0.165.0、Uvicorn 0.54.0、Pydantic 2.14.3和httpx 0.28.1；完整环境锁定仍待交付。

当前配置启用QA和报告图片抽取，沿用项目`.env`中的`DEEPSEEK_API_KEY`；`qa.model_name`与`reports.model_name`选择已有模型配置，相同时共用客户端。同时将`qa.enabled`与`reports.enabled`设为`false`可仅提供检索服务。离线环境变量只约束本地Embedding加载，问答和抽取仍调用DeepSeek API。

```bash
# 从项目缓存离线启动单进程服务，启动时统一加载模型和索引资源。
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 bash scripts/project_env.sh \
  python -u api.py --config configs --host 127.0.0.1 --port 8000
```

服务显示`Application startup complete`后，在另一个终端调用：

```bash
# 查看当前索引是否就绪。
curl --fail http://127.0.0.1:8000/api/v1/ready
# 查询Top-3证据；source_id为可选的精确来源限定。
curl --fail -X POST http://127.0.0.1:8000/api/v1/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"lung cancer screening","k":3}'
```

| 接口 | 行为 |
|:---|:---|
| `GET /api/v1/health` | 返回进程存活状态 |
| `GET /api/v1/ready` | 核对实际Qdrant索引身份与数量 |
| `POST /api/v1/search` | 接收`query`、`k`（默认5，1～100）及可选`source_id`，返回原文、来源和定位 |
| `POST /api/v1/qa` | 复用查询字段；默认普通RAG，可用`agentic_retrieval`开启评估与有限补查，返回结论、证据、缺口及实际调用用量 |
| `POST /api/v1/reports/extract` | multipart的`file`接收一张检验报告图片，返回五字段、原图摘要、整图定位及本次调用用量；7个真实HTTP请求验收通过，单图1次Flash、零judge |

响应保留`trace_id`、`corpus_id`、`query`、`hits`和`latency_ms`；请求标识同时写入`X-Trace-ID`与结构化日志。此前纯检索的9请求验收覆盖来源过滤、缺失来源空结果、严格422校验、错误后的恢复和原文回查，初始化日志只有一次，未调用LLM。该验收检查检索接口功能；检索质量仍按下方公开开发集协议评价。退出服务时按Ctrl+C。

问答请求示例使用NFCorpus的公开查询：

```bash
# 普通RAG；沿用已启动服务的模型与索引，实际调用Flash。
curl --fail -X POST http://127.0.0.1:8000/api/v1/qa \
  -H 'Content-Type: application/json' \
  -d '{"query":"Why Deep Fried Foods May Cause Cancer","k":5}'
# 同一问题开启有限补查；总轮数包含初查。
curl --fail -X POST http://127.0.0.1:8000/api/v1/qa \
  -H 'Content-Type: application/json' \
  -d '{"query":"Why Deep Fried Foods May Cause Cancer","k":5,"agentic_retrieval":true,"max_retrieval_rounds":2}'
```

QA当前部署预算为最多10条最终证据、最多2轮检索；通过[配置](configs/api_config.json)明确选择模型、评估目标及预算，HTTP请求不能更换客户端或数据库集合。回答采用`answer_status`（answered／partial／insufficient）、逐条`claims`及`limitations`；每条claim有自己的证据ID，身份可查不等于医学蕴含已经独立验证。图要求澄清或停止时不调用最终回答，缺条件、缺证据及技术错误分别返回；输入／预算错误422，模型或输出校验失败502，资源忙碌或问答关闭503。

实际`evidence_qa_api_smoke_01`完成10个请求，普通QA一次回答、图模式一次评估加一次回答，空来源无模型调用：共3次Flash、输入8,515／输出2,083／总10,598 tokens，无judge。两组最终生成材料相同，图模式首轮已充分、实际没有改写或第二轮检索；两次生成均返回partial，本次不报告准确率或补查收益。两轮补查及失败分支通过固定本地响应检查，后续质量仍需公开任务完整评测。

每个实际QA请求按`trace_id`写入`cache/api/requests.sqlite3`的`qa_traces`表，包含原始模型消息、完整业务结果、来源配置、源码身份和逐调用用量。失败和部分执行同样保留已发生调用，不将未知用量补零；原始消息不进入公开HTTP日志。该库是本地运行数据，克隆仓库不包含数据库或模型原件。

报告上传复用已有图片直读与五字段schema，沿用`deepseek_flash_report`（8192输出上限、120秒超时、零重试），单次抽取不调用判分模型。图片按原始字节SHA-256保存在`reports.upload_dir`（默认`cache/api/reports`），不使用客户端文件名拼接路径；`report_traces`保存独立请求的原图身份、抽取结果、原始响应及失败成本。默认单图最多32 MiB、单帧、每边8192像素，在途请求上限1；超出文件大小返回413，坏图或缺失输入422，模型或结构化输出失败502。上传接口当前只提供整图级来源，PDF、字段精确框及报告到证据链待完成。

```bash
# 上传本地检验报告图片；该请求会实际调用一次配置的抽取模型。
curl --fail-with-body -X POST http://127.0.0.1:8000/api/v1/reports/extract \
  -F 'file=@/absolute/path/to/report.png'
```

实际`report_upload_api_smoke_01`以固定MedRepBench公开原图完成7个请求，抽取4个检验项目；坏图、空图及缺失文件字段均422且零模型调用，错误后原搜索正常。唯一Flash调用输入1,651、输出227、总1,878 tokens，缓存读取1,408已包含在输入内，无Pro判分；成功与坏图2条SQLite原件与HTTP及原始响应逐值一致。图片文件名为.jpg而实际PNG，上传落盘字节、摘要及实际MIME均核对通过。本轮只验接口功能，五字段质量仍按前述完整公开数据评测；该单图抽取耗时约1.116秒，不作为延迟基准。独立核验记录为本地`results/report_upload_api_smoke_01_acceptance.json`。

<a id="evaluation"></a>

## 📊 实测结果与口径

以下结果均来自本项目实际运行与离线复核。**NFCorpus 检索排序、CT 证据覆盖和 MIRAGE 问答准确率是不同任务，分别报告。**

### NFCorpus：检索与模型对照

固定 **3,633 篇文档、324 条 dev 查询**，使用配套 qrels；全部查询计入均值，未运行官方 test。下表 RRF 使用两路各 Top-100、融合常量 60。

| 方法 | nDCG@10 | Recall@10 | nDCG@100 | Recall@100 |
|:---|---:|---:|---:|---:|
| BM25 | 0.265738 | 0.110192 | 0.217934 | 0.205678 |
| BGE-small Dense | 0.327186 | 0.149011 | 0.297283 | 0.315082 |
| BM25＋BGE-small RRF | 0.312468 | 0.140675 | 0.281379 | 0.300335 |
| **Qwen3-Embedding-8B Dense** | **0.392196** | **0.192203** | **0.370125** | **0.397097** |
| BM25＋Qwen3 Dense RRF | 0.327825 | 0.160792 | 0.318641 | 0.364271 |

当前两组 RRF 均未超过各自的 Dense 基线，保留融合能力与负向结果。

### NFCorpus：固定候选重排

统一使用原 Qwen3 Dense Top-100，保持问题、文档和候选集合一致。模型在 RTX 4090 上运行，使用 BF16；下表时间只包含**候选读取与新增重排阶段**，不代表端到端延迟。

| 重排配置 | nDCG@10 | Recall@10 | Recall@100 | 平均每题新增耗时 |
|:---|---:|---:|---:|---:|
| Qwen3-Reranker-4B，batch=1 | 0.409974 | **0.206984** | 0.397097 | 3.258 s |
| Qwen3-Reranker-4B，batch=4 | 0.407701 | 0.205120 | 0.397097 | 3.236 s |
| Qwen3-Reranker-8B，batch=4 | **0.416582** | 0.202992 | 0.397097 | 5.430 s |
| BGE-reranker-v2-m3，batch=4 | 0.329419 | 0.147297 | 0.397097 | 0.268 s |

Qwen3 8B 重排相对原 Dense 的 nDCG@10 提升 **6.22%（相对值）**；4B batch=1 的 Recall@10 更高。BGE 重排在当前候选与配置下使两项头部指标下降。重排没有增加候选，因此所有配置的 Recall@100 保持不变。

### NFCorpus：全量查询改写对照

同一批 324 道开发题、同一份保存的改写记录，分别运行三种检索方法。仅 **12 条表达发生变化，312 条原样保留**。

| 方法 | nDCG@10：原问题 → 改写 | Recall@100：原问题 → 改写 |
|:---|---:|---:|
| BM25 | 0.265738 → 0.267019 | 0.205678 → 0.205261 |
| Qwen3 Dense | 0.392196 → 0.392264 | 0.397097 → 0.397362 |
| BM25＋Qwen3 RRF | 0.327825 → 0.328678 | 0.364271 → 0.364148 |

当前通用改写的收益很小且不一致。Dense 原有 32 道零召回题均未被改写，改写后仍为零召回；保留原查询默认与改写可选路径，下一步研究针对证据缺口的补查。

完整四指标、逐题变化、资源范围及原始运行标识见 **[NFCorpus 实测报告](docs/nfcorpus_retrieval_baselines.md)**。报告保留了一份历史预检资源文件被覆盖的异常与调查范围，不声称全部历史原件持续完整。

### NFCorpus：Qdrant持久化检索迁移

复用3,633条文档向量，在同一进程内加载一次Qwen3-Embedding-8B，共享全部324题的当前查询向量，比较NumPy与Qdrant的Dot精确检索。当前查询指令及封装环境与上方历史实验不同，以下结果用于核对存储迁移。

| 后端 | nDCG@10 | Recall@10 | nDCG@100 | Recall@100 | 检索均值 |
|:---|---:|---:|---:|---:|---:|
| NumPy参考 | 0.393475 | 0.194103 | 0.371745 | 0.401356 | 21.75 ms |
| Qdrant 1.20.3 | 0.393475 | 0.194103 | 0.371745 | 0.401356 | 7.54 ms |

四项逐题评分也全部一致。语料含40对不同ID的相同正文，所有ID排序差异均来自相同向量的并列项；保留原ID、分数和qrels。计时排除共享查询编码，原NumPy存在FP64类型提升，且本轮仅固定顺序运行一次，时间只描述当前实现。

实际重启项目Qdrant容器前后，已完整回读3,633点，UUID、全部原payload和FP32向量与冻结输入一致，内容摘要相同。完整索引复用不重新上传，指定`source_id`只返回该来源，不存在的来源返回空。两项验收与[误差及计时边界](docs/benchmark_scope.md#qdrant-exact-nfcorpus-dev-result)均保留记录；该结果不代表全PubMed向量库或医学适用性过滤已完成。

### PubMedQA 公开开发集：闭卷与 BM25 RAG

以下为中文化前的历史对照；不与随后中文指令运行混合计算单项改进收益。

使用原作者独立专家CV池全部500题、相同DeepSeek Flash配置及生成／评分核心；RAG检索固定MedRAG/PubMed快照，Lucene BM25（k1=0.9、b=0.4）、Top-32。成功响应的服务端指纹一致；失败保留在500题分母。

| 方法 | Accuracy | Macro-F1 | 正确／总题数 | 失败 | 已知总tokens | 整进程时间 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 无检索 | 61.0% | 0.470773 | 305／500 | 0 | 296,513 | 7分53.74秒 |
| BM25 RAG | **76.8%** | **0.616550** | **384／500** | 1次API超时 | 6,922,387 | 11分30.77秒 |

本次开发对照Accuracy提高15.8个百分点，99题由错变对、20题由对变错；不能仅报告净提升。RAG有499条完整用量，1次超时用量未知；已知token约为闭卷23.35倍，缓存读取已包含在输入内，不据此推算费用。旧01轮147次余额不足及其4,900,089已知tokens独立保留，不混入02当轮成本。

原参考论文在Top-32中出现498／500题，仍有114题已检到且有效回答但答错；maybe类仅答对10／55题。该覆盖是对原PubMedQA PMID论文的离线定位，不是所有相关文献Recall或引用支持率。20道退步题已完成离线初读，发现选项／理由错位、研究条件串用及短标签与原结论的解读张力；这些是诊断线索，官方评分保持。回答后审查图及后续修订均已完成真实500题对照，审查可用性与答案准确率分别统计。详细条件、逐题变化、成本和失败政策见[完整开发集记录](docs/benchmark_scope.md#pubmedqa-bm25-rag-dev)。这是开发集结果，最终MIRAGE 7,663题尚未运行。

**受控答案修订：两组均未优于原RAG。** 两组共用14条预定触发题、原Top32证据、模型参数和复审门控；原500题保留1次超时计错。可选`--no-revision-feedback`只关闭向生成阶段提供旧答案与旧审查，不关闭复审自己的格式修正。

| 条件 | Accuracy | Macro-F1 | 错→对／对→错 | 新增调用／已知tokens |
| --- | --- | --- | --- | --- |
| 原BM25 RAG | 76.8% | 0.616550 | — | — |
| 带反馈修订 | 76.8% | 0.616493 | 4／4 | 28／421039 |
| 无反馈重答 | 76.6% | 0.615111 | 0／1 | 29／426590 |

无反馈原始候选13／14未改选，唯一改选与公开标签不符却通过supported审查；另1题两次原句定位失败后保留原结果，失败轮成本照计。带反馈12候选采用、无反馈5采用，均不能将采用率当作正确率。每条件仅一次真实运行，两组只相差1题，不能声称反馈有稳定提分效果；修订继续保留为可选实验。[全部14题、引用诊断与成本账本](docs/benchmark_scope.md#answer-revision-no-feedback-dev-500)保留负结果和边界。新增成本复用此前7476897 tokens的初审，不能冒充从原RAG起的全部新增成本；原英文生成与中文修订也非单因素对照。

### PubMedQA：相同中文指令下的有限检索补查

三组均为全部500道独立公开开发题、DeepSeek Flash、同一完整Lucene索引和Top-32。图总检索预算2含初查、RRF60；评估模式显式选择，默认不启用图。未作答及接口／结构化错误均留在500题分母。

| 方法 | Accuracy | Macro-F1 | 正确／总题数 | QA／评估／改写调用 | 已知总tokens | 整进程时间 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 普通RAG | **78.0%** | 0.621302 | **390／500** | 500／0／0 | 6,943,971 | 12分48.37秒 |
| 临床决策准则图 | 77.4% | 0.620050 | 387／500 | 495／501／1 | 14,082,523 | 38分00.68秒 |
| 研究问答准则图 | **78.0%** | **0.622902** | **390／500** | 498／501／1 | 14,216,121 | 44分41.86秒 |

临床图相对普通RAG为3改善／6退步，研究图为3改善／3退步；研究模式准确率持平，Macro-F1略高，单次运行不足以证明稳定收益。原三条clarify在研究模式均生成，但其中两题仍错。新图还保留1次结构化评估失败及1次补查耗尽未作答，全部用量已知；旧图一次超时用量未知，表内只列已知成本。

两模式唯一补查题均未进入最终QA，研究图融合新增14条证据后仍不足；所有498道研究图生成题与普通RAG的证据输入相同，选项变化不能算作新证据收益。研究图已知tokens约普通2.05倍，较高的作答覆盖和较少澄清不能直接视为医学正确或安全。[临床准则完整记录](docs/benchmark_scope.md#bounded-evidence-retrieval-dev-500)及[研究准则、错误与成本分析](docs/benchmark_scope.md#research-qa-review-dev-500)保留负结果。研究发现与正式指南推荐继续区分，最终MIRAGE仍未运行；后续回到用药与报告多模态公开任务核查。

### FDARxBench：指定说明书内的位置检索与问答

采用[作者benchmark版固定归档](https://zenodo.org/records/22073747)，本地实际699份有效标签、32,245条非空段落、17,207题。704行标签中有5条无内容空记录，7个空段位置跳过后保留原编号；实际题数与作者README声明不同，原件及差异保留。标签分组开发3,696题／留出13,511题是项目自划协议，同set_id与完全相同全文不跨划分，不声称成分或近重复完全隔离。

位置检索运行`fdarxbench_bm25_scoped_dev_01`：按题目给定set_id限定范围，每份说明书独立使用rank_bm25.BM25Okapi（k1=1.5、b=0.75、epsilon=0.25）。完整dev中2,932道事实／跨章节题有作者context位置，进入检索指标；764道拒答题无正例位置，在后续问答中完整覆盖。

| 类型 | 题数 | Recall@1 | Recall@5 | Recall@10 | nDCG@10 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 事实 | 2,224 | 0.5061 | 0.7022 | 0.7627 | 0.6564 |
| 跨章节 | 708 | 0.3418 | 0.7295 | 0.8432 | 0.7175 |
| 全部有位置题 | 2,932 | 0.4664 | 0.7088 | **0.7821** | **0.6712** |

跨章节题有503／708在Top-10中找齐作者两个位置，全部有位置题为2077／2932。该比例与逐题平均Recall不同，也不等于回答正确率：context包含has_answer=false及未标该字段的候选，部分文本跨单段；指标只按作者原下标计算位置覆盖。所有命中均属于题目指定标签，评分、原件、源码与运行身份已核对。整进程3.91秒、峰值RSS约648MiB，逐题检索均值0.197ms；无模型调用。评分沿用pytrec_eval的分数及同分处理，原始展示顺序保留；同分对本轮Recall@10无影响。[完整数据、协议、同分说明与实测核对](docs/benchmark_scope.md#fdarxbench-retrieval-dev-result)。

开放式问答使用同一开发3,696题、DeepSeek Flash生成、DeepSeek V4 Pro对照作者参考答案离线判分；标准答案和标准任务类别不进入生成提示词。两组只改变材料：Top-10检索段落或该标签全部非空原段落。合法拒答与技术错误分别处理，全部题目保留在分母，两组技术错误均为0。

| 指标 | 来源内BM25 Top-10 | 全标签对照 |
| --- | ---: | ---: |
| 正确／全部题数 | 3,098／3,696 | 3,360／3,696 |
| Accuracy | 83.82% | **90.91%** |
| 事实题 Accuracy | 79.95% | 89.16% |
| 跨章节题 Accuracy | 80.51% | 88.42% |
| 拒答 Precision／Recall | 82.42%／98.17% | 93.64%／98.30% |
| 非拒答标准题中模型拒答数 | 160 | 51 |
| 生成／离线判分调用 | 3,696／2,772 | 3,696／2,881 |
| 总tokens，含离线判分 | 17,776,361 | 61,753,421 |

全标签331题改善、69题退步，净增加262题。按作者候选位置分组，未检全的855题中两组分别答对403／665；位置已齐的2,077题分别答对1,945／1,944。该关联提示应优先研究按需补齐材料，但候选位置并非医学支持真值，也不能把全部差异归因于检索。全标签总tokens约3.47倍，仅回答生成约3.93倍；token比值不是金额比值。两组各一次运行并行完成，LLM判分并非医生复核，不宣称论文同条件复现。[完整协议、双向变化、成本与核验](docs/benchmark_scope.md#fdarxbench-open-qa-dev-result)。

随后复用原LangGraph，比较同3,696题的**总共1轮／最多2轮检索**。两组均评估材料，只有2轮允许按缺口补查一次；每轮及最终最多10段，RRF常量60，始终限制在题目指定set_id，生成和离线判分配置保持。

| 指标 | 1轮：初查＋评估 | 最多2轮：允许一次补查 |
| --- | ---: | ---: |
| 正确／全部题数 | 3,097／3,696 | **3,214／3,696** |
| Accuracy | 83.79% | **86.96%** |
| 事实题 Accuracy | 79.77% | 83.59% |
| 跨章节题 Accuracy | 80.93% | 85.45% |
| 非拒答标准题中模型拒答数 | 163 | 74 |
| 实际补查题数 | 0 | 1,237 |
| 总模型调用，含离线判分 | 10,161 | 12,591 |
| 总tokens，含离线判分 | 37,956,624 | 44,518,698 |

2轮相对1轮176题改善、59题退步，净117题（+3.17个百分点），总tokens增加17.29%。1,104题最终引入新段落，其中149改善／31退步；2,461题最终生成输入相同，26改善／28退步；另131题仅重排，1改善。另有4题相同回答文本却获得不同judge等级，因此本轮是单次开发对照的提升，不是独立临床验证或稳定性结论。实际1次评估使用缩短的段落ID被校验拒绝，失败用量保留，最终回答回退到实际材料并完成；两组最终生成及必需判分错误均0。

相比普通Top-10，2轮准确率高3.14个百分点、总tokens约2.50倍；相比全标签，准确率低3.95个百分点、总tokens减少27.91%。离线judge不属于默认在线成本；仅运行时回答／评估／改写tokens为35,152,894／41,617,812。每组4题并发、两组共享机器／API，CLI分别1:08:20／1:30:27，不据此声称相对旧串行任务的加速倍数。保留普通RAG默认及Agent可选路径。[逐题证据变化、成本与完整核验](docs/benchmark_scope.md#fdarxbench-label-agent-dev-result)。

数据准备工具只下载固定归档、核验身份并复现划分，不执行检索或模型：

```bash
# 准备固定作者归档、原许可和项目分组划分；已有材料会先核验。
bash scripts/project_env.sh python -m scripts.data.prepare_fdarxbench
# 核对已有原件与划分，不下载或改写数据。
bash scripts/project_env.sh python -m scripts.data.prepare_fdarxbench --verify-only
# 使用原评测入口运行完整开发集位置检索；已有同名输出时手动换编号。
bash scripts/project_env.sh python -u run_benchmark_eval.py \
  --config configs --method bm25 --dataset-format fdarxbench \
  --data-dir data/external/fdarxbench/raw/zenodo-22073747/source \
  --split-manifest data/external/fdarxbench/prepared/label_split_v1.json \
  --split dev --run-name fdarxbench_bm25_scoped_dev_01
```

### 历史CT原型记录

此前使用自建合成CT题完成过医学主语料检索及少量核验联调，记录保存在 [BM25 归档](docs/medical_v3_bm25_baseline.md)与 [Dense 归档](docs/medical_v3_dense_baseline.md)。这些题不是公开benchmark，现已退出正式评测，不用作模型或方法效果依据；120题新运行计划已撤回。NFCorpus成绩也不能视为已在全部医学主语料或临床任务上验证。

<a id="data"></a>

## 🗂️ 数据与证据溯源

### 医学主语料 v3（历史记录，已停用）

用户已删除该项目自行采集解析的语料，后续检索语料也只采用来源及版本可核查的公开发布数据集。下表仅为此前构建快照的历史统计，不是当前运行输入，不恢复v3。公开配套语料的候选、使用条件及状态见[数据范围](docs/benchmark_scope.md#2026-11-27检索语料也只采用公开发布的数据集)。

| 来源 | 来源数 | 检索片段数 |
|:---|---:|---:|
| PMC 论文正文 | 9,836 | 480,538 |
| DailyMed 产品说明书 | 998 | 303,071 |
| CT 相关指南、推荐及证据摘要来源 | 6 | 238 |
| **合计** | **10,840** | **783,847** |

正文精确去重后为 **594,483 条不同内容**。同一成分的不同产品说明书保留产品身份，来源数、片段数、不同正文数和评测题数分别统计。

证据以 `id / text / source_id / locator` 为共同接口；来源记录进一步保存论文 PMCID／PMID／DOI、说明书 setID／版本，以及章节、页码、XPath 或字符范围。位置存在说明材料可回查，仍需检查是否支持具体结论。

### 公开检索语料：MedRAG/PubMed

资料来源为美国国家医学图书馆（NLM）的PubMed，经MedRAG作者整理为固定PubMed23系列快照，不表示NLM对本项目背书。已完整实收[作者提交33da359](https://huggingface.co/datasets/MedRAG/pubmed/commit/33da3593d5756bc04c8909f170003c0b14197957)的1,166个原分片，共70,007,692,549字节（65.20 GiB），逐文件大小和SHA-256均符合固定清单，包含作者原有的一个空分片。下载与校验进程耗时49:08.29、峰值RSS约1.85 GiB、退出0。完整索引实际文档数已核实为23,898,701，与发布方声明一致；这不等于对原始JSON的全部ID做过唯一性复核。[数据配置](configs/corpus_profiles.json)只保存原文件身份，不包含正文。

大库BM25采用Pyserini1.3.0／Lucene，直接索引作者id／contents并以storeRaw保留原记录；原有314个包版本保持一致。用户完整建库实际入库23,898,701条，不可索引／空文档／跳过／错误均0；8个建库线程、Java最大堆16 GiB、4096 MiB缓冲，建库进程6:33.94、峰值RSS10.40 GiB、退出0。Lucene原文件合计30,722,707,723字节（28.61 GiB）。助手只读核对索引文档数，并检查全部1,165个非空分片的首末共2,330条完整原记录回读一致，记录原索引文件指纹；不是全库逐条回读或质量评测。索引加载及五字段检索适配器此前已通过首分片真实查询，原QA入口支持--index，19项本地替身检查及3题真实链路联调已通过；三题各32条命中，全部96条完整正文和来源定位与原分片一致，引用ID归属检查通过，未评估医学主张支持率。真实联调记录36,620 tokens、完整CLI进程8.19秒，仅验证工程链路。历史英文指令500题BM25 RAG为76.8%／Macro-F1 0.616550（含1次超时计错）；当前中文指令下普通RAG78.0%、临床准则图77.4%、研究准则图78.0%，完整对照与退步诊断已记录。[容量及接入记录](docs/benchmark_scope.md#pubmed固定快照容量与当前下载任务)保留实测范围和后续任务。

### 公开评测基准

| 材料 | 规模 | 用途与状态 |
|:---|:---|:---|
| NFCorpus | 3,633 文档；324 dev 查询 | 检索／重排／改写、Qdrant迁移与持久化验收完成；官方test未运行 |
| MIRAGE | 7,663 道公开医学问答题 | 快照、五上游公开声明及全量／单任务读取已核验；完整问答链路和全量模型对标待完成 |
| PubMedQA 官方专家 CV 池 | 500 道题；yes／no／maybe | 已核对与 MIRAGE 的 ID／规范化题干及记录中参考 PMID 不重叠；历史闭卷61.0%／RAG76.8%；当前中文普通RAG78.0%／临床准则图77.4%／研究准则图78.0%开发对照已实测 |
| FDARxBench 固定benchmark归档 | 实收699份有效标签、32,245段、17,207题 | 项目按标签划分dev3696／heldout13511；位置检索、问答与有限补查开发对照完成，留出未评分 |

NFCorpus 使用其配套文档和 qrels；MedRAG/PubMed按固定作者快照准备检索语料，旧v3只保留历史；MIRAGE 保持独立，不把标准答案或给定支持上下文塞入检索。当前来源、使用条件和接入状态见[对标要求](docs/benchmark_scope.md)，旧流程见[历史采集处理](docs/data_acquisition_and_processing.md)。

评测只采用可公开核查的benchmark，并按其标注与协议报告对应能力。原180道CT合成题（120开发／60留出）仅保留历史记录，不属于当前评测集。FDARxBench是专家指导、LLM辅助构建的公开标签问答研究基准，不是FDA认证测试或全部逐题专家复核；它不提供三源联合决策、报告澄清或多模态真值，这些能力仍需匹配的公开评测。

医学QA开发池500题标签分布为yes 276、no 169、maybe 55，无检索基线已完成全部生成及评分。该池用于项目开发，不宣称原论文十折实验或语义主题完全隔离。RAG统一入口及完整PubMed检索已完成真实500题对照，生成／引用语义核验仍待完成，见[当前数据范围](docs/benchmark_scope.md#2026-11-27检索语料也只采用公开发布的数据集)。

<a id="docs"></a>

## 🗺️ 从哪里继续阅读

| 目标 | 推荐入口 |
|:---|:---|
| 理解文件职责与当前模块 | [文件导航](docs/project_files.md) |
| 查看数据如何下载、解析和定位原文 | [采集与处理过程](docs/data_acquisition_and_processing.md) · [来源调研](docs/medical_corpus_v3_research.md) |
| 核对模型、检索与重排实测 | [NFCorpus 报告](docs/nfcorpus_retrieval_baselines.md) · [重排配置与运行](docs/reranking_runtime_task.md) |
| 理解查询改写及对照方法 | [改写任务与实现约定](docs/query_rewrite_task.md) · [统一评测入口](run_benchmark_eval.py) |
| 查看真实工程问题与面试复盘 | [工程问题记录](docs/engineering_issues.md) |
| 确认最终交付与基准要求 | [对标范围与验收](docs/benchmark_scope.md) |
| 接续开发、了解背景与合作约定 | [项目交接总记录](PROJECT_CONTEXT.md) |

<details>
<summary><strong>📁 展开项目目录</strong></summary>

```text
clinical-evidence-rag/
├── api.py                        # FastAPI检索／QA、生命周期及请求追踪
├── retrieval_service.py          # 共用资源构造、搜索及开放式QA编排
├── retrieve_core.py              # NumPy与Qdrant Dense检索
├── retrieve_bm25.py               # BM25 分词、构建与检索
├── retrieve_rrf.py                # RRF 融合及检索编排
├── rerank_core.py                 # 固定候选重排
├── query_rewrite.py               # 单题与批量结构化查询改写
├── embedding_adapter.py          # Embedding 模型构造与输出归一化
├── embedding_index.py            # 分批编码、缓存恢复与Qdrant入库
├── embedding_cache_io.py         # 向量缓存持久化
├── frozen_candidates_io.py       # 固定候选及来源核对
├── benchmark_data.py             # BEIR／MIRAGE 数据读取与查询适配
├── benchmark_eval.py             # 共同评测与配对对照
├── run_benchmark_eval.py         # BM25／Dense／RRF 评测入口
├── run_reranking_eval.py         # 固定候选重排入口
├── run_query_rewrite_batch.py    # 批量改写入口
├── configs/                      # 固定模型版本与运行配置
├── docker-compose.yml            # 当前Qdrant服务及项目内持久化卷
├── scripts/data/                 # 数据采集、解析、构建与核验
├── scripts/evaluation/           # 预检及离线结果核验
├── tests/                        # 模块与辅助 I/O 检查
├── docs/                         # 技术说明、实测和工程复盘
├── data/                         # 本地语料与评测数据，Git 忽略
├── cache/                        # 本地模型及向量缓存，Git 忽略
└── results/                      # 本地实验原件与运行记录，Git 忽略
```

根目录其余模块与职责见[文件导航](docs/project_files.md)。早期 Notebook 保留作学习记录，正式评测入口通过 Python 模块运行，不依赖 Notebook 状态。

</details>

<a id="roadmap"></a>

## 🧭 开发路线

| 状态 | 阶段 | 交付目标 |
|:---:|:---|:---|
| ✅ | 数据与检索基线 | NFCorpus Dense／BM25／RRF、向量缓存；公开PubMed完整磁盘索引与共同接口 |
| ✅ | Qdrant持久化Dense | 完整324题精确检索迁移、来源过滤、同源复用及重启前后3,633点全量核对 |
| ✅ | 公开QA开发对照 | 独立PubMedQA 500题闭卷与BM25 RAG、逐题变化、失败与token成本记录 |
| ✅ | 重排与查询改写对照 | NFCorpus 完整 324 dev、固定候选模型比较、三方法改写对照与错误分析 |
| 🚧 | 证据充分性评估 | 临床／研究准则已分开并完成公开500题对照，覆盖改善而未提分；无独立澄清真值 |
| ✅ | LangGraph 有限补查初版 | 2轮预算、定向检索／融合／停止；PubMedQA 500题无净收益，说明书3,696题预算对照+3.17个百分点 |
| 🚧 | 回答与引用支持核验 | 已完成审查图及答案修订500题对照；修订Accuracy无净收益，语义门控与同条件对照待完善 |
| 🚧 | 用药与跨来源任务 | 给定标签内位置检索、问答／拒答及补查对照已完成；正确产品识别与三源核对待完成 |
| 🚧 | 报告多模态对照 | 图像直读／OCR对照已实测；电子 PDF、精确字段位置及下游判断待完成 |
| ⬜ | MIRAGE 全量对标 | 完成 7,663 题，比较无检索、基础 RAG 与改进 RAG，报告质量和成本 |
| 🚧 | 服务与可复现交付 | Qdrant、FastAPI检索／证据QA／报告图片上传及SQLite轨迹已实测；完整应用Docker与依赖锁定待完成 |

<a id="limitations"></a>

## 📌 当前边界

项目正式评测只采用可核查的公开benchmark，既有合成CT题已退出评测、仅保留历史。尚无临床有效性结论；通用检索排序成绩不能替代医学判断、引用支持率或临床评估。MIRAGE五上游公开声明已逐项核查，范围和归属条件见[基准记录](docs/benchmark_scope.md#mirage五个上游的发布条件与划分)；独立开发池及500题无检索基线已完成，最终7663题全量对照尚未完成。

历史说明书、论文及多源解析原型保留，自建v3语料已退出当前检索路线；用药已完成给定标签内检索、问答及有限补查开发对照，尚未实现产品身份消歧或跨来源核对。引用ID来自输入只证明身份可查，不证明每条医学主张受到支持。报告图像直读／OCR已有公开数据对照，PDF报告、字段精确定位及报告到证据链仍待完成。检索、开放式证据QA与报告图片上传的HTTP功能、SQLite轨迹已通过真实验收；新开放式QA未开展独立准确率评价，临床专项、报告到证据链、Web工作台和一键部署仍在路线图中。

第三方文本按各自来源条件使用。PMC 按既定许可筛选；DailyMed 产品标签与 ACR 等资料的获取、使用和再分发条件分别核查。代码可见、页面可访问和材料可公开分发是不同事项，详见[数据使用条件记录](docs/medical_corpus_v3_research.md)。

<a id="acknowledgements"></a>

## 🤝 参考与致谢

项目参考 [JEen-wang/Adaptive-rag 的固定版本](https://github.com/JEen-wang/Adaptive-rag/tree/2a12a62382a8c3ec033fa9a5b19b9b23b8780ab8)的检索分层、工作流、评测与交付组织方式；本 README 也借鉴其展示结构。当前核心检索、评测与改写逻辑在独立目录实现；服务层参考其应用工厂、lifespan和共享资源组织，固定版本的相关源码与MIT许可已核对，本次未复制其源码。具体代码分工见[文件导航](docs/project_files.md)。后续如复用源码，单独记录来源与改造。

感谢 [BEIR](https://github.com/beir-cellar/beir)、[NFCorpus](https://www.cl.uni-heidelberg.de/statnlpgroup/nfcorpus/)、[MIRAGE](https://github.com/gzxiong/MIRAGE)、[FDARxBench](https://github.com/xiongbetty/FDARxBench)、[PMC](https://pmc.ncbi.nlm.nih.gov/) 与 [DailyMed](https://dailymed.nlm.nih.gov/) 提供研究工具和数据入口；各自代码、模型与数据的许可分别适用。FDARxBench固定归档声明Apache-2.0，本地保留其LICENSE、README及来源，不将归档许可扩大解释为FDA背书或当前用药建议。
