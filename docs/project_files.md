# 现在应该看哪些文件

**当前成果：QA HTTP与SQLite真实验收通过。** evidence_qa_api_smoke_01完成10请求，普通QA1次回答、图QA1次评估＋1次回答、空来源0模型；3次Flash／10,598 tokens、0judge、0改写。26项固定文件、10个trace日志、原文定位／逐结论引用和3条SQLite原始轨迹已独立核对，accepted见同前缀_acceptance.json。首轮充分，真实未触发补查；生成材料相同（图分数为RRF、不入提示），两组回答均partial，不报告准确率或补查提升。英文输入输出中文及评估／回答语义分别增补ENG-029／035，不修改原结果或追加模型调用。

用户两个核心函数保持；api.py提供搜索／QA／生命周期及记录，retrieval_service共用LLM和索引并编排普通／图QA，retrieval_results_io新增SQLite写入原始消息与完整历史，run_benchmark_eval导入共用构造并保持旧业务。README已补实际接口用法与预算，本阶段集中提交同步；服务退出尚未观察，不代用户停止。下一阶段检查报告上传与现有抽取的服务接线，PDF精确定位／跨源／应用Docker／最终公开留出仍未完成。下面为此前准备记录，当前以本段为准。

**当前：两个业务函数已通过，HTTP与SQLite配套等待真实联调。** 用户完成qa_core.answer_evidence_question及retrieval_service.run_evidence_qa；13条业务固定响应路径通过。api.py新增POST /api/v1/qa，lifespan共用一次LLM与索引，普通／有限补查、逐结论引用、缺口、每轮长度校验和成本记录已接。原build_llm移到retrieval_service共用，CLI及保存参数风格保持；retrieval_results_io新增标准库SQLite轨迹保存，cache/api/requests.sqlite3按trace_id保存原始消息与完整业务历史。02离线HTTP／SQLite检查通过，0真实模型或API调用。

用户下一步执行results/evidence_qa_api_smoke_01_source_snapshot/user_terminal_command.sh：先--serve，启动完成后另一终端--check。沿用Qwen8B／Qdrant／DeepSeek Flash，用同一个NFCorpus公开dev查询联调普通／有限补查，最多5次Flash、无judge，10个HTTP请求；本轮不是准确率评测。26项固定文件、SQLite原件导出和已有结果保护已准备，尚未执行或提交。具体变动及记录见PROJECT_CONTEXT首节、evidence_qa_http_validation_02.json和evidence_qa_api_smoke_01_preparation.json。下面为原任务历史。

**最新代码复查：两处主体已写出，待修3处。** 删除qa_core.py未使用且实际ImportError的mistralai.Chat导入；run_evidence_qa汇总历史应读retrieve_latency_ms，调用回答函数应传hits关键字。if/else加末尾统一返回可保留。修正后再进行离线业务检查和HTTP接线，尚无新模型调用或提交；下方为此前任务准备记录。

**当前待写两个核心函数。** 在qa_core.py填写answer_evidence_question：一次依据材料生成逐结论引用的开放式回答；在retrieval_service.py填写run_evidence_qa：普通RAG或原LangGraph有限补查，再决定生成／澄清／停止。输入检查、中文提示词、EvidenceClaim／EvidenceAnswer、结构及ID检查、每请求来源绑定和失败格式已准备，两个函数仍为NotImplementedError。原选择题／说明书业务AST保持，现有检索API不改；新HTTP问答尚未接入。准备核对见results/evidence_qa_service_preparation_01.json，无真实调用，本阶段未提交。具体参数、字典与顺序见PROJECT_CONTEXT首节及本轮聊天任务，不要求猜内部变量。

**当前服务化成果：真实检索HTTP验收已通过。** 用户完成retrieval_service.search_evidence和api.create_app内search；CLI共用资源构造，api.py提供schema／lifespan／健康／就绪／搜索，configs/api_config.json复用NFCorpus／Qwen8B／Qdrant及完整文档向量缓存。用户执行retrieval_api_smoke_01的9请求全部符合约定；18项固定文件、原文来源定位、trace日志及单次模型初始化均核对，0 LLM调用。验收results/retrieval_api_smoke_01_acceptance.json为accepted，原始validation／responses／logs保留；没有重新加载模型或重跑benchmark。README已补启动／调用和实际能力边界，本阶段集中同步。

复核时真实服务尚未退出、资源统计未写完，用户可在启动终端Ctrl+C关闭；只把先前离线模拟的生命周期关闭称已测。下一阶段沿现有业务接医学QA／证据图及后续报告接口，SQLite／完整应用Docker／最终MIRAGE仍未完成。软件接线报告service_layer_software_validation_01.json、参考研究service_layer_research_01.json和历史准备态保留。下面Qdrant阶段已fed01f9同步，不重跑。

**当前：Qdrant迁移与存储功能均已实际验收，阶段集中收尾。** `nfcorpus_dense_qwen3_8b_backend_comparison_dev_01`两组四项指标及逐题指标一致。Top10同序298／324、Top100同序157／324；全部差异都是官方同正文同向量记录的不同ID互换，有序向量序列324／324一致。40对重复正文、4题Top100边界替换和最大分差1.47e-7已保存至_validation.json并增补原工程记录，不改语料或评分。NumPy／Qdrant检索均值21.7472／7.5398ms，须同时说明预编码、原NumPy的FP64提升及单次固定顺序限制。

**存储功能真实通过。** nfcorpus_qdrant_storage_checks_01在用户实际重启项目容器前后，由两个独立进程完整核对3,633点UUID／全部payload／FP32向量，内容摘要相同；两次prepare_qdrant_index直接复用，不进入写分支。source_id正例过滤及缺失来源空结果均通过，0模型调用／0索引写入。原阶段文件SHA已核对，不重复运行。综合回执results/qdrant_phase_acceptance_01.json引用两组实测，原快照／结果保留；收尾注释与空白不改变五份执行源码AST。按整阶段集中同步，不包含无关删除或草稿，后续进入统一应用入口与服务化的接口核查。

**原入口继续共用。** run_benchmark_eval的_build_dense_backends／build_retriever支持--dense-backend、--completed-cache及可选--collection；--compare-dense-backends共享当前查询向量并沿用原评分／保存。原--config／--model-name和可选稳定run-name不变，无新根runner；读取与校验记录都在既有模块及results附件，以下为此前OCR历史。

**当前：完整OCR对照已由用户运行并核验，阶段收尾。** medrepbench_deepseek_flash_ocr_818_01实际818／686可读／132源不可读，685新OCR＋1缓存、582Flash／581Pro，34:49.42、退出0。validation.json核原始产物／源码／配置／686原图／609缓存、原始响应与完整summary复算、作者脚本复算；comparison.json保存逐报告两协议及失败分解。助手新API0，未改核心／提示词／原分数，不重发旧命令；准备回执保留历史。

**结论与范围。** 可读主LLM平均字段召回图片80.0748%→OCR55.3673%，作者精确61.7175%→42.6354%；共同成功子集也下降，保留图片直读默认。77份OCR原响应length且8192输出、27份stop却空正文，另1抽取JSON失败／3judge失败；22位置解析错误不阻断文字抽取，4919布局区域不当字段框准确率。609完整响应缓存包括27空正文，失败raw在原结果中保留。新LLM2765103tokens、OCR参考1240369分开计，少调用不作同覆盖效率收益。ENG-044记录OCR输出可用性，042／043保持。新增本地OCR后端、PDF报告及字段到证据链均未实现，不提前下载或运行。

**阶段文件。** 用户parse_ocr_regions与extract_report_items_from_text保留，助手配套在原report_extraction／run_benchmark_eval／retrieval_results_io及configs/ocr_profiles.json；无根runner。默认image，可选--report-input ocr／--ocr-model-name／--ocr-cache，继续--config／--model-name与可选稳定run-name。完整阶段集中同步，排除Notebook删除、.vscode、改写草稿及无关空白。以下为原基线与派生历史。

**当前完成：格式归一化及离线派生重校验。** 原report_extraction.py新增_normalize_report_grade、revalidate_report_grading、iter_report_revalidations，原响应整理记录规则unmatched_all_false_v1及候选事件；只对五False非空下标置null并加入unused，原完整校验保持，失败候选不应用。schema、提示词和用户模型调用／原迭代业务不变。原run_benchmark_eval增加--revalidate-results，原保存器记录grading_revalidated与零新增调用／用量，没有新根脚本。

**实际结果已保存，无需再运行。** medrepbench_grading_revalidation_818_01完整818／686旧判分／132跳过，677有效、9失败、恢复35份／55事件。可读派生LLM字段平均召回80.0748%，原付费实测73.6656%和44失败保持；作者协议61.7175%不变。所有原raw／模型判断不变，不称模型提分。generation新增API／tokens均0，原usage保留在逐题溯源。16固定场景和完整串并发／入口／保存／CLI验证通过，见results/medrepbench_grading_normalization_validation_01.json及medrepbench_grading_revalidation_818_01_validation.json。

**下一步是OCR对照选型。** 保留9未解决判断／匹配矛盾，暂不再次付费重判。先核查成熟OCR／版面工具、模型许可及公开样本评价条件，再给用户完整函数任务包；未选新后端或下载。字段bbox和下游证据链接线仍未完成，阶段集中提交时排除Notebook删除、.vscode及改写草稿。以下是此前实测与诊断历史。

**最新：完整仅判分实测已完成。** medrepbench_deepseek_v4_pro_regrade_818_01复用686份原预测、保留132来源不可读，新增686次Pro／0次Flash。642有效／44失败，原564／122；80恢复、2新增失败。可读LLM平均字段召回62.10%→73.67%，作者协议61.72%完全保持，不能称为图像抽取提分。新增2006695tokens均已知，原数据／源码与配置身份、两协议及作者原脚本复算、失败分类与成本均核验；详见results/medrepbench_deepseek_v4_pro_regrade_818_01_validation.json和_comparison.json，原新旧产物都未改。

**原诊断的后续处理已完成。** 35候选已通过有日志格式规范化形成独立派生结果，另9歧义保留；原源运行和模型判断不改。当前入口及结果见本文件首段，不再安排用户重写格式函数或重跑旧实验。

**当前：MedRepBench完整02实测已验收，先修判分协议。** 用户实际818记录／686合法抽取／132来源不可读；Pro判分564有效、122失败。可读子集LLM平均字段召回62.10%，作者精确协议61.72%；LLM失败覆盖1383个参考项目、仍在分母，分数不是纯抽取能力。111份匹配下标与名称false矛盾，另11份额外包装对象；无API或截断错误，一份同时存在重复预测下标。不删校验或失败题提高分数。

**已保存的复核。** results/medrepbench_deepseek_flash_image_818_02_validation.json记录五份原输出摘要、源码／配置／输入身份、全818来源关联、作者原脚本独立复算、原评价表及3181032实际tokens核对。进程退出0，耗时29:54.48；1372调用、未知用量0。原02产物不覆盖，准备记录是历史，运行状态以_run.json的completed为准。助手没有调用API、下载、改核心或提交。

**本轮范围。** 只强化既定判分规则的提示表达，原匹配／评分定义保持。复用原02全部预测，对所有686可读报告用同一提示重新判分，原818记录与原结果均保留，避免将新旧提示判分混成一组；具体剩余代码及验收状态见本文件首段。

**以下为已完成的阶段准备历史，当前状态以上述02为准。**

**最新完成：benchmark_eval.py字段评分通过。** 用户修正三处计算后，原模块实际导入执行9组非医疗样例通过，含0.9／0.6两组平均、漏项／截断／重复／失败分母、空子集None及空异常；预测倒序关联、输入不变、严格JSON保存和旧函数保持均通过。实际读取818报告的空预测软件对照确认完整6109／可读686报告5077项目，132来源不可读保留；不是模型输出或抽取成绩。结果results/medrepbench_scoring_validation_01.json为passed，前轮review保留历史。下一步核实并接实际图片抽取后端，沿用[输入及评分合同](benchmark_scope.md#medrepbench-field-scoring)和原批量入口／保存；本轮无业务代改、模型或下载，当前不提交。

**最新完成：MedRepBench原生读取通过。** benchmark_data.load_medrepbench_dataset由用户补齐，助手只恢复image文件名字段；实际818条报告、686可读／132来源不可读、独立gold818键／6109项目全部与原件逐条对应，顺序／路径／摘要／来源／定位和空标注保持，公开报告表无gold且可写JSON。data_info沿用用户现有五个键；旧读取定义未变。核验results/medrepbench_reader_validation_01.json为passed，未调用模型或下载。下一步先准备benchmark_eval中的字段规范化／匹配／计分整包接口，业务继续用户写；当前尚未实现OCR、抽取和字段评价，也不零碎提交。以下未完成读取／下载段为历史。

**当前用户编写：benchmark_data.py末尾load_medrepbench_dataset。** 02下载和核验完成，1934原件均匹配；1925报告中818份有客观标注、6109项目，686图可读／132作者空图不可读。1107清点事件只是1106空items＋1空meta，不是非空JSON损坏；原manifest不改，解释见results/medrepbench_source_download_02_validation.json。原生读取函数已准备路径／列名和metadata_df／manifest／files_by_path／decoded_paths，旧函数保持；用户替换末尾NotImplementedError，实现作者Laboratory非空items选择、全部818条可用性记录、独立gold_items和data_info三返回。标注空串原样留存，132不可用不默默删，report表不含gold。没有OCR、模型或新评分成绩；不重复下载、不提交，细节见PROJECT_CONTEXT首节及[报告读取合同](benchmark_scope.md#medrepbench-native-reader)。下方下载准备均为历史。

**当前先恢复下载02：** 01遭HF匿名IP 429，尚未进入字段统计。先在终端执行bash /home/wzh/clinical-evidence-rag/scripts/project_env.sh /home/wzh/miniforge3/envs/all-in-rag/bin/hf auth login（只读token，不发聊天，git credential选n），再执行bash /home/wzh/clinical-evidence-rag/results/medrepbench_source_download_02_source_snapshot/user_terminal_command.sh。02使用项目内登录，先核验已有原件、只串行补缺，429遵守等待头并有限重试；同固定数据目标，无模型调用，不升级环境。01原源码／日志／资源保持。离线检查当时320完整、1614缺失、0错摘要；远端387空图另列，不能混同下载损坏，完整候选规模待用户运行统计。恢复／软件检查／准备记录同02前缀；以下01准备为历史，不重复同名命令。

**当前任务：报告多模态原件下载与清点。** 用户运行bash /home/wzh/clinical-evidence-rag/results/medrepbench_source_download_01_source_snapshot/user_terminal_command.sh。固定MedRepBench作者版本e7f968085012e6760895c531cedf344f812e54ff，远端1925图约2.04GB，CC BY-NC 4.0；图片及CSV实际有效数仍待用户下载。来源、文件摘要、解码／重复／缺失和字段类型统计均在data/external/medrepbench/raw/hf-该版本/source_manifest.json，原件在其source子目录，项目缓存不改。采集快照只做I/O与异常记录，不执行作者代码、去重／修标注、划分或模型。准备及非医疗检查在results/medrepbench_source_download_01_preparation.json与_software_validation.json。先读统计再给完整字段抽取核心包，扩展既有读取／评分／入口／保存，不把公开字段标注说成CT指南或bbox金标。此前说明书阶段已同步1b6c3cf，当前不零碎提交。

**当前完成：说明书补查1轮／最多2轮完整3,696题已实测核验。** 正确3097→3214（83.79%→86.96%），176改善／59退步净117；1237题补查、1104题最终有新段落，后者149改善／31退步。最终输入相同的2461题净少2，另131题仅重排净多1；4题相同回答文字judge等级不同，不能把全部变化或单次成绩当稳定医学收益。总tokens37956624→44518698（含离线判分，+17.29%），比普通Top10约2.50倍、比全标签少27.91%；两组最终技术错误0，另有1次评估局部ID被拒绝且失败用量保留。原件／配置／源码／初查排名／RRF／来源定位／独立评分／保存摘要／终端和全部实际调用用量已核对，报告results/fdarxbench_label_agent_rounds_comparison_dev_01_validation.json，逐题与分组在同前缀_paired.jsonl及_comparison.json。[完整实测](benchmark_scope.md#fdarxbench-label-agent-dev-result)。原输出未改、助手无新API或搜索；本阶段集中收尾，普通RAG默认和可选Agent保持，后续先核实报告多模态公开样本与评测，留出仍未使用。下方是已完成的接线及准备历史，旧命令不重复运行。

**题目并发：** 原qa_core.iter_label_answers增量支持max_workers，原run_benchmark_eval.py使用--workers，默认1；当前两组命令各--workers 4，合计最多8题，单题业务顺序保持，主线程按输入序保存。线程池只提交一个并发窗口，每题状态独立，整批复用索引／图／客户端；固定响应串并行结果与成本相同，报告results/fdarxbench_label_question_workers_validation_02.json通过，未运行真实API或实测速度。当前仅原生说明书QA接入，不默认扩到旧选择题。启动器及准备SHA已同步更新，仍由用户执行下面完整对照。

**当前待用户运行：说明书补查完整1轮／2轮开发对照。** 用户完成原图四处业务，助手只清理遗留占位并接原main_qa／CLI／save_qa_results；11题非医疗固定响应覆盖边界，最终报告results/fdarxbench_label_agent_integration_validation_01.json通过，原普通标签与选择题图摘要保持。四阶段answer／evidence_review／query_rewrite／grading分别记调用、已知／未知用量和耗时，图错误回退另报；没有真实新API或索引。命令bash results/fdarxbench_label_agent_rounds_comparison_dev_01_source_snapshot/user_terminal_command.sh并行跑同3696题，轮数1仅初查、2最多补查一次，均k10／RRF60、runtime Flash／offline judge V4 Pro，显式--review-task label_qa。新两前缀与旧结果分开、十份输出防覆盖，准备状态prepared_not_executed。图只管理取材，结束后由原回答函数合法作答／拒答，gold不进图；逐题原始排名、停止与全部实际调用保留。完整实验分析后集中提交，当前不零碎同步。详见[补查合同](benchmark_scope.md#fdarxbench-label-agent-plan)及PROJECT_CONTEXT首节，以下为已完成基线与历史。

**最新完成：FDARxBench两组完整开发集问答及成本对照已实测核验。** 用户实现qa_core的生成／判分／迭代与benchmark_eval评分，助手接共享划分读取、原main_qa与save_qa_results。用户真实运行同3696题Top-10／全标签，生成flash、离线judge v4pro；3098／3696=83.82%与3360／3696=90.91%，331改善／69退步净262，技术错误均0，13045调用用量全部已知。错误拒答160→51，总tokens17776361→61753421约3.47倍；仅生成约3.93倍，成本不含旧中断轮，延迟来自两组并行共享资源。原件／源码／划分／全部段落及位置／2932旧排名与分数、独立评分和完整保存摘要／终端及原输出SHA均匹配，原件未回写、助手无新真实调用。完整报告results/fdarxbench_label_qa_comparison_dev_01_validation.json和[实测记录](benchmark_scope.md#fdarxbench-open-qa-dev-result)。下一项才是原图内增量设计标签任务缺章节补查与停止，业务核心仍用户写，不用gold路由、不新增平行脚本、不提前评分13511留出或MIRAGE7663；按完整阶段集中交付。以下为此前结果及准备历史。

**最新完成：FDARxBench来源内BM25公开dev2932题实测，开放式QA尚未实现。** R10=0.782113／nDCG10=0.671173；事实R10=0.762659、跨章节0.843220，全部位置找齐2077/2932，跨来源命中0。源码、原件、划分、保存计分与独立公式核对通过；3.91秒／RSS约648MiB／退出0／无模型调用。42题存在同分，保留TREC评分与原展示序，R10不变；5题nDCG及1题K3/5 Recall排序差异已记录。完整证据results/fdarxbench_bm25_scoped_dev_01_validation.json及_score_order_audit.json，[公开记录](benchmark_scope.md#fdarxbench-retrieval-dev-result)。唯一新增长期数据工具scripts/data/prepare_fdarxbench.py复现固定归档／原件／许可与标签划分，--verify-only已逐项核对且未下载／写入数据，原下载快照仍保留。阶段集中提交，后续用户写开放式问答与判分核心；以下准备段为历史。

**当前可运行：FDARxBench来源内BM25完整dev检索，真实结果待用户执行。** 两个范围函数已由用户完成并通过5项接口检查；run_benchmark_eval.main增量支持--dataset-format fdarxbench／--split-manifest，原BEIR／QA／审查定义保持，save_beir_results可选source_inputs记录原生原件，不要求复制BEIR数据。6项非医疗固定响应入口／保存检查通过，真实索引／搜索／LLM均0。用户命令为bash results/fdarxbench_bm25_scoped_dev_01_source_snapshot/user_terminal_command.sh，读取699份标签／32245段，在完整dev的2932道有候选位置题上计算K1/3/5/10；764拒答无正例只在该子任务排除、后续3696题QA覆盖。快照和_preparation.json已准备、未执行、未提交；[完整条件](benchmark_scope.md#fdarxbench-retrieval-dev-preparation)。下方未完成函数状态为历史记录。

**最新：用药原件读取已完成，用户接着写范围BM25的两个函数。** benchmark_data.load_fdarxbench_dataset返回699份完整标签／32245条非空段落／17207题及独立gold，原下标与全文标记保持，题目表不暴露refusal等标准类别。实际704行中的5条空记录不作为产品，原件不改；本地九项读取核对通过，results/fdarxbench_reader_validation_01.json。dev3696／heldout13511按标签与完全相同全文分组，清单data/external/fdarxbench/prepared/label_split_v1.json，非作者官方划分。原retrieve_bm25.py新增build_bm25_by_source及retrieve_bm25_by_source格式检查与明确占位，业务待用户一次写完。随后复用原BEIR评估／保存与run_benchmark_eval接线做2932道有位置标注的dev检索，764拒答在后续3696题QA评估；author context含false及部分跨度差异，位置召回不称医学支持率。详见[实际原件与当前函数任务](benchmark_scope.md#fdarxbench-raw-reader)。无助手真实索引／模型调用，本阶段不零碎提交；以下下载准备为历史状态。

**当前执行：下载FDARxBench作者原件并核对字段，尚未接入用药核心。** 用户运行results/fdarxbench_source_download_01_source_snapshot/user_terminal_command.sh；同目录download_and_inventory.py只负责固定归档下载、MD5／SHA和结构统计，不是新增生产入口。数据落在data/external/fdarxbench/raw/zenodo-22073747，终端给出实际任务数、段落数及字段类型，不打印标准答案。作者声明700标签／17223题尚待本地确认，不能写成已实测；尚无下载或模型调用。选型、许可、原生范围和后续现有模块增量安排见[用药与多模态选型](benchmark_scope.md#medication-multimodal-selection)。等输出后一次给完整核心任务包，不先改选择题函数或新建根目录脚本；多模态候选和三源／CT评测缺口均保持待完成，当前不零碎提交。

**当前完成：research_qa完整500题，准确率与普通RAG持平。** 普通RAG390正确、旧临床图387、新研究图390；新Macro-F1 0.622902，498作答／1未作答／1结构化错误，相对普通3改善／3退步。旧三条clarify均作答但2题仍错；唯一补查24901580引入14条新最终证据后仍预算停止，498生成题的最终QA输入与普通RAG相同，未证明新证据提分。新图1000次调用／14216121 tokens全已知，约普通2.047倍，CLI44:41.86。原件、任务配置、源码／快照、实际评分保存复算、完整预算／排名／路由与成本已核对；报告results/pubmedqa_bm25_lucene_agentic_rag_research_qa_zh_dev_500_01_validation.json及_comparison.json，[公开实测说明](benchmark_scope.md#research-qa-review-dev-500)。失败12626177为结构化结果不可用而非超时，15801 tokens照计；缺原始工具响应，根因未确定。

**下一阶段与协作方式。** 本阶段代码及实测分析集中提交同步，研究／临床模式保留显式可选，RAG默认不开图。后续回到用药与报告多模态任务的公开数据、许可、同类工作及评测条件核查，再决定实现范围；核心仍用户写，助手一次列全相关函数及完整逻辑，格式／保存／CLI由助手。用户本次授权助手写研究提示词不扩大为长期核心代写许可。只读核验不调用真实API／索引，MIRAGE最终7663留出；不重复提交已发布内容。以下为此前临床图和准备过程记录。

**当前完成：有限补查完整500题对照，无准确率收益。** 普通RAG390／500、图387／500；3改善／6退步，图3需澄清／1预算停止／1评估超时。仅24901580补查，引入13条新最终证据仍未作答；所有495道已作答题证据输入与普通RAG相同，7次换选项不能算补查收益。普通500调用／6943971 tokens，图997调用／14082523已知tokens＋1次未知用量；完整CLI12:48.37／38:00.68。结果、评分／保存复算、预算／路由／排名、源码和原件SHA已核验，见results/pubmedqa_bm25_lucene_agentic_comparison_dev_500_01_validation.json与_comparison.json及[开发记录](benchmark_scope.md#bounded-evidence-retrieval-dev-500)。无助手真实API或新检索，MIRAGE最终留出保持。

**下一核心任务。** 在原evidence_review.py的review_evidence明确“文献研究结论问答”的评估目标，避免把研究题统一当成个体诊疗或正式指南推荐核查；临床决策的证据要求保持。任务差异已由运行后原作者开发标注辅助诊断，不能据此宣称医学正确率。该改进未实现，核心由用户写，助手先给完整逻辑和位置；不新建入口、合成benchmark或强制补查。本阶段代码与实测记录集中提交，用户无关删除与草稿保留。下方三题与接线说明为历史过程。

**三题验收边界。** 两组均2/3答对、3ok；图三题全首轮充分、generate，无真实补查／改写。普通3调用／36606 tokens，图6调用／74973 tokens；逐题历史、配置、源码、评分、引用归属和成本已核对，原件保持。不能由这三题报告补查收益或充分性医学正确率，下一步不调整策略，直接在公开开发500题比较。01导入失败记录保留，02实际导入及两组退出0；代码未因兼容命令而更改，MIRAGE7663未使用。

**当前用户编写：run_benchmark_eval.py中main_qa的构图与传参。** 评分及实际图→迭代器→评分→保存链4项检查通过，报告results/qa_evidence_scoring_validation_01.json。CLI新开关／预算、格式检查、元数据／额外源码身份及独立默认名已由助手准备（qa_agentic_entry_preparation_01.json，6项检查）；用户将build_llm后if agentic_retrieval中的占位替换为构图赋值，绑定retrieve_fn、llm和evidence_control["rrf_constant"]，再给原iter_question_answers调用追加evidence_graph与max_retrieval_rounds。整批只构图一次，不新增客户端／脚本或invoke；原--config／--model-name／可选run_name保持，图入口当前仍未实现。保存后再验收实际入口，真实API／索引0，不提交或运行正式评测。

**最新完成：qa_core.py中的iter_question_answers图分支，下一步适配原评分／保存器。** 用户明确仅此一次要求助手直接修改，已完成每题初始化、互斥普通／图检索、generate才作答、unanswered／error分开、完整evidence_state及耗时保存；11项实际编译图配固定模型检查通过，包括原两种模式保持、连续三题无串题、已知／未知成本和失败停止，报告results/qa_evidence_graph_validation_01.json。其他QA定义保持，真实API／索引0，未提交。保存成本随后已接通，评分／CLI仍待完成，当前不能运行新分支正式评测；后续核心默认仍由用户写，单次授权不扩大。

**已验收的检索图。** build_evidence_retrieval_graph复用EvidenceRetrievalState和retrieve／review／rewrite三个节点，partial绑定外部检索器／llm，两个路由控制循环及停止，返回CompiledStateGraph。15项实际编译图配非医疗固定后端检查通过，包括预算、重复／无新增、解析／API失败和跨题历史独立；构图不执行调用，列表使用默认覆盖语义。当前编写任务为上方批量QA接入；完整真实效果仍待实验。

**已验收的定向查询节点。** evidence_rewrite_node一次生成缺口查询；新查询retrieve，和全部实际历史query去首尾空白比较后重复则stop/repeated_query，生成失败stop/query_rewrite_error。完整候选／错误／已知及未知用量与rewrite_elapsed_ms保存于历史，不改原query／hits／检索次数；实际提示词／解析配固定模型通过10项检查。原失败报告保留，当前任务为上方图编排。

**已验收的评估节点。** evidence_review_node一次调用review_evidence，并复用choose_evidence_action；完整结果和四字段评估历史保持，返回review_result／review_history／action／stop_reason。原query用于评估，检索次数不增，最后一轮仍允许充分后generate；失败状态先处理，证据缺口从内层review读取。完整分支及成本保存通过10项非医疗固定模型检查；不等于充分性医学正确率。旧失败报告保留，当前任务以上方查询节点为准。

**注释规范已调整。** 源码与测试说明职责、数据约定和设计原因，教学任务、分工和临时字段计数留在聊天／开发文档。已清理同类教学措辞，代码执行逻辑、提示词及历史快照保持，不因注释维护单独提交。

**已验收的检索状态与节点。** EvidenceRetrievalState保存原query、当前retrieval_query、k、已完成／最大轮数、当前hits、最新review_result／rewrite_result、三类history、action／stop_reason；初次轮数0、上限2、k32，结果None／历史空列表。evidence_retrieval_node一次retrieve_fn并计时，用所有历史原始排名＋新raw_hits融合；最终至多k条，记录新增上下文ID，空上下文stop/no_evidence、无新ID stop/no_new_evidence、有新ID进入后续评估。不重复累计旧融合结果，不沿用旧上下文评估；旧失败观察保留在review_01。后续完整图及实际收益仍未验证。

**已验收：query_rewrite.py中rewrite_query的缺口模式。** 7项固定响应检查通过：None默认及显式None、缺口JSON／消息／一次调用、输入与原问题保持、重复查询合法、失败用量保留／异常单次传播、参数前置拒绝和旧schema／解析／批量AST保持；system普通模式只有缩进空白变化，不要求返工。报告results/query_rewrite_gap_validation_01.json，旧失败与准备记录保留，真实API0，无实际补查质量成绩；核心由用户完成。

**已验收：evidence_review.py中的choose_evidence_action。** 原8个分支及可配置总预算边界共10项通过，输入不变、原定义保持；记录results/evidence_action_route_validation_01.json，旧review_01与准备记录保留，无API／医学质量结果。error→stop，充分→generate，缺病例条件→clarify，无病例缺口且缺证据并有预算→retrieve，其余stop。默认最多总共2轮检索、初查计1，路由不改计数；后续接LangGraph与现有检索／融合，当前图尚未实现。

**当前阶段已完成：无反馈重答真实500题及配对分析已验收。** pubmedqa_answer_revision_no_feedback_dev_500_01仍同14题触发，原384／500→383／500，Macro-F1 0.616550→0.615111；0升1降，5采用／8不自洽拒绝／1复审失败。无反馈13／14原始候选未改选，唯一18005142改选与gold不符且被判supported；24172579两次引用都增加vs后的句点，严格拒绝后保留原结果。实际29调用（14生成／15审查）共426590 tokens全已知，含失败轮；64条可用引用回查通过。报告results/pubmedqa_answer_revision_no_feedback_dev_500_01_validation.json，原件及准备记录保持，助手API0。带反馈384／500、无反馈383／500仅差1题，均未优于原RAG，修订继续可选；下一阶段先核对公开评测与原有接口再推进缺口驱动有限补查，尚未实现。按用户最新要求，本项代码、两组实测及分析集中收尾，不逐小步提交。

**此前本地接线验收：** 原evidence_review.py／run_benchmark_eval.py增量支持use_feedback=True及可选--no-revision-feedback，默认行为／命名／旧门控保持；固定响应完整500题同14触发／28调用，真实CLI与独立审查重试通过9项检查。软件记录answer_revision_feedback_control_validation_01.json不当真实成绩；后续真实运行29调用单列。未新增状态、根目录脚本、保存函数或模型，原qa_core.py与保存模块保持。

**此前完整500题修订已验收。** pubmedqa_answer_revision_dev_500_01输出500条，14题28新调用、12采用2拒绝，4错转对／4对转错，原／最终均384／500；Macro-F1 0.616550→0.616493，新增421039 tokens，67引用可回查。14题原参考论文都已检入，4退步均过自洽门控且1条supported；不能只归因漏检。触发题平均7.373秒，CLI1:45.13，报告同名前缀_validation.json；旧smoke和原件保持，助手API0。详情及两组14题配对表见benchmark_scope.md#answer-revision-no-feedback-dev-500，ENG-030追加工程复盘；最终MIRAGE仍未使用。

**此前已验收：答案修订节点。** AnswerRevisionState／answer_revision_node通过9项本地检查及14份冻结候选输入，反馈完整、一次生成、结果／旧审查／成本分开、输入不变、API超时未知用量和解析失败已知用量保留、预算及异常语义保持，真实API0；7fb41d9已推送。记录answer_revision_node_validation_01.json，旧两轮改错记录保留。最终选择节点只返回final_result／stop_reason，明确自洽且supported或partial才采用成功候选，其余保留完整原结果；具体顺序、字段来源与验收目标见PROJECT_CONTEXT.md第1节。

**节点草稿现已准备，未提交：** 路由0651374已推送；原evidence_review.py新增AnswerRevisionState空类型与answer_revision_node输入检查／业务占位，用户写字段类型和一次生成主体。原qa_core.py新增_qa_api_error_result供旧批量与新节点共用，旧两模式错误输出逐条一致；单题函数及旧审查定义保持。5项准备检查通过但节点业务未实现，报告answer_revision_node_preparation_01.json，无真实API。具体13字段、6项历史与3项局部返回见PROJECT_CONTEXT.md首节和聊天任务说明。

**当前任务：纯答案修订路由已验收，下一步用户写AnswerRevisionState与answer_revision_node。** 新路由6业务／6格式案例及499份实际审查通过，初态done478／revise14／stop7，预算用完done478／stop21，输入和旧定义保持，API0；报告answer_revision_route_validation_01.json。新状态／节点仍放原evidence_review.py，不改旧审查状态及子图；13字段与初始来源、节点6字段历史及3项局部返回均明确记录在PROJECT_CONTEXT.md第1节。节点只调用已有单题生成一次产候选，不覆盖original_result，也不立即更新当前answer／review_result；后续审查包装节点一次性更新该配对。助手只准备格式及QA API错误结果复用，核心由用户写。新草稿不混入当前路由提交，真实模型不代跑。

**当前任务：QA反馈接线已验收，用户下一步写纯答案修订路由。** answer_multiple_choice通过12项本地检查及14份实际冻结候选消息渲染；无反馈中文基线保持，反馈完整、一次invoke、原输出校验／异常传播与schema保持，真实API0。报告results/answer_revision_feedback_validation_01.json，旧失败报告保留。原evidence_review.py已准备choose_answer_revision_action(review_result, *, revisions, max_revisions=1)格式检查和业务占位，用户只补revise／done／stop规则；该草稿不随已验收QA提交。明确False有剩余预算才revise，True为done，None／审查失败／不自洽且预算耗尽为stop；不改旧审查输出重试函数，不在纯路由中计数或请求模型。核心节点、图采用门控及批量仍待随后接入，真实调用仍由用户执行。

**下方接线失败与翻译时的空分支为历史状态，以本节首段为准。**

**当前复查：qa_core.py已可导入，答案修订还有两处待修正。** review_instruction没有追加到system_text；模板使用feedback_text，输入字典却使用feedback，实际KeyError发生在模型调用前。无反馈两模式与当前中文基线保持。助手只读检查并记录answer_revision_feedback_review_01.json，未改核心／发起API；当前改错阶段，不提交、不继续节点。下方此前“空分支不可导入”仅为历史状态。

**最新修改：项目自写提示词已按用户要求统一中文。** 问答、改写、审查与充分性评估，Embedding／重排显式任务指令及对应检索标签／长度诊断已翻译；原资料、字段、枚举与Qwen协议标记保持。六条消息路径及14项缓存／重排本地检查通过，真实API／模型加载0。qa_core.py有用户正在写的空feedback分支，整份工作区暂不能导入，已保留；仅文案版本另行验证／提交，未代写答案修订业务。继续下方任务时以新中文基础提示词为准；旧成绩保留原提示词身份，不声称中文化后效果相同。

**当前唯一核心任务（2026-12-01）：用户在原qa_core.py的answer_multiple_choice接入答案修订反馈。** 助手已准备feedback=None参数、格式检查及NotImplementedError占位，未提交这份未完成代码；用户写条件修订指令、第三条human反馈消息、prompt_inputs接线，保持原schema／返回／一次invoke。feedback仅previous_answer（原回答result.answer）和review（同题可用审查result.review）；原question／options／hits不变，gold不传模型。6项本地准备检查通过，含两种原模式逐字消息和输出保持、全部492份可用反馈格式；真实修订API0。研究已核对Self-Refine、ICLR自纠限制与作者许可，详见PROJECT_CONTEXT.md第1节及benchmark_scope。后续才接答案修订节点／再审查／批量：初版仅14条明确不自洽触发，最多修订一次，候选与原答案分存，并回到完整500题评价错→对和对→错；证据定向补查在此之后，尚未实现。不新增入口文件、不复制问答函数、不把审查输出可用性当答案纠错。

**当前状态（2026-12-01）：完整500条原回答的LangGraph审查图已运行并验收，本单元可收尾。** pubmedqa_answer_review_graph_dev_500_01为500输出／499审查／1原超时跳过，同轮首轮490可用、9题修正后2条挽回，最终492／499，7条仍失败。508次调用／7476897 tokens，其中额外9次／138060 tokens（首轮基础+1.8812%）；2184条最终引用原文回查全部通过，2052exact／132format_normalized。CLI37:34.42、RSS332044KiB、退出0。原QA答案与384／500分数不变；这是审查输出可用率，不是医学准确率。独立报告results/pubmedqa_answer_review_graph_dev_500_01_validation.json含全部轨迹核对、9题修正明细及7条残留原因。当前仅文档更新、助手新增API0；下一单元是先盘点既有充分性／改写／检索接口及公开评测，再设计证据缺口驱动的有限补查，尚未实现，不新增入口脚本。具体范围与合作要求见PROJECT_CONTEXT.md第1节。

**下方为此前检查点，保留实现过程，以本节首段为当前状态。**

最新图草稿已写出、连线与compile成功，当前返回builder而非compile结果，导致实际StateGraph对象无invoke。只待用户修正函数末尾返回值，四条执行路径尚未验证，报告results/review_graph_review_01.json；改错阶段未提交。助手已去掉无关import build。用户同时翻译review_evidence提示词，已保留，属于图任务之外的未运行修改，后续提交须分清范围。

**当前阶段：choose_review_action已按用户本次明确委托实现，7项本地检查通过。** 位于原evidence_review.py，只返回done／retry／stop，默认最多总共两次；done表示审查输出可用，无候选错误或预算耗尽停止。已保存实际02状态及v2离线状态投影均核对，未发起任何重试；15个无效输入案例通过，原函数AST保持。下一步是核对LangGraph依赖并把审查节点／计数／条件边增量接入原流程，自动重试尚未实现，后续核心仍用户写，真实API由用户运行。报告results/review_retry_route_validation_01.json。

**状态定义已验收，正在接入LangGraph：** 用户在原evidence_review.py已完成AnswerReviewState(TypedDict)八字段，模块可导入、类型正确、既有函数及schema AST保持；助手只删除一处重复attempts声明，没有模型／API。状态及进度已提交1d3001a并推送main。当前下一段将上轮error和review_candidate作为修正材料接入review_answer提示词；助手已准备feedback=None参数及格式检查，提示词业务尚未实现、不在单题函数内重试，当前草稿未提交。随后由LangGraph节点和条件边直接复用该函数与choose_review_action。LangGraph尚未安装，固定组合未选定，调查版本不算环境验收结果。

用户追问后已明确：TypedDict直接作为LangGraph的StateGraph状态定义，后续按完整可执行图组织任务，不把它当成临时框架或要求先写手工循环。安装／状态／节点／条件边／编译联调属同一接入单元，核心仍用户写。

最新复查：反馈消息接线已完成，说明已包含上轮失败修正／非新证据／保留原答案及引用约束，七项离线消息流检查全部通过，原无反馈消息逐字保持、单次invoke、完整反馈及引用拒绝保持。见results/review_feedback_message_validation_02.json；01保留修订前状态。没有真实API或图执行。下一段是在原模块由用户写answer_review_node，助手处理状态格式检查及公共API错误结果，原批量入口暂不切换。

反馈接线14d75cf已推送main。当前工作区在原evidence_review.py准备了answer_review_node状态检查及NotImplementedError占位，用户将写一次审查／反馈／计时／历史和局部返回。助手另将原批量错误字典抽为_review_api_error_result供两处复用，本地超时替身确认原输出保持；没有新文件或真实调用。节点主体与图尚未实现，本段未提交，具体任务见PROJECT_CONTEXT.md节点主体说明。

当前节点草稿已由用户填写但未通过：首轮KeyError('attemps')，修正轮KeyError('review_candidata')；feedback未组装、finally中构造与返回掩盖异常、只返回单条历史而未返回三字段状态更新。用户集中修订后复查，原变量名不作验收条件。results/review_node_review_01.json记录本地替身观察，真实API为0，当前仍不提交或接图。

**当前验收已完成：** 用户修订后的answer_review_node通过九项本地检查（results/review_node_validation_01.json）：首轮及修正轮反馈／次数／完整历史、超时与解析失败的成本保留、编程异常传播、预算限制及输入不变均通过。助手只统一单轮序号键attempt。检查8次本地替身调用，真实API与tokens均0；不是图执行或模型效果。下一步接LangGraph，用户已选择升级现有all-in-rag环境；先核对LangChain各包及OpenAI1.x的反向依赖并给用户固定版本安装命令，助手不代安装。

PubMedQA开发池已由用户亲自准备并通过实际核查：固定原作者提交1cbae8e，1000专家题减官方500测试得到500开发，MIRAGE测试ID／全题库规范化题干／记录中参考PMID交集均0。读取shape=(500,4)，标签yes／no／maybe为276／169／55；已有数据加载器直接复用。真实日志／资源及数据指纹见results/pubmedqa_development_prepare_01_validation.json，没有模型成绩。原准备记录保留历史状态；PR #1已合并，一次性例外结束，本轮恢复main提交推送。

**最新验收：load_mirage_dataset已通过离线读取验证。** 全量(7663,4)与7663项答案字典、五任务数量／顺序、原文／选项／答案保真、唯一ID和独立gold均通过；空与未知任务名正确拒绝，三份原件及旧函数AST未变。既有BEIR的9项测试通过；没有模型／API调用。验证保存在本地results/mirage_loader_validation_01.json，先前review_01／02保留。按用户仅本次要求通过codex/mirage-dataset-loader分支创建PR后直接合并；后续恢复原提交同步方式。

**已实现：benchmark_data.py中的load_mirage_dataset(benchmark_path, *, task=None)。** MIRAGE五上游公开声明与任务角色已核查；五部分都作最终评测，上游dev不等于本项目调参集。函数返回四列questions_df（id／task／query／options）和单独gold_answers；不传answer／参考PMID给检索或生成。按官方sorted字符串题号，保留前导零和原文本，None读取全量7663，单任务可选。完整约定与验收见[读取适配记录](benchmark_scope.md#mirage读取函数已验收)。独立官方开发池500题无检索生成及评分已完成，最终MIRAGE与RAG对照待完成。

**2026-11-26最新要求：评测只用可核查的公开benchmark。** 324题来自NFCorpus官方dev，120题来自助手自建CT初稿，二者不能混称。刚提出的120题运行计划已撤回，未执行；自建题及成绩仅保留历史，不继续扩题、调参或作效果依据。当前公开主线为已完成dev对照的NFCorpus及待QA适配的MIRAGE7663；下一项先核查MIRAGE上游条件与开发／测试协议，再复用既有模块增量接入。专项追问／引用／多模态需另选覆盖相应标注的公开benchmark。详见[当前评测范围](benchmark_scope.md#2026-11-26仅使用可核查的公开benchmark)，以下CT待运行安排按历史理解。

整理日期：2026-11-19，进度更新2026-11-26。根目录共22个受版本管理的Python模块（含进行中的qa_core.py），另有用户未完成／未跟踪的run_query_rewrite_retrieval_eval.py草稿，保留待整理；14个数据维护工具集中到scripts/data。用户已亲自完成324题三方法改写对照，并完成CT单轮评估3题真实联调。结构化响应均有效，但观察到过度追问、已知事实误列缺项和适用条件推断错误，待受控上下文诊断。有限补查与图编排待完成。此前误代跑及权限纠正、负结果和历史异常继续保留。

原retrieve_evalution.py的可选review_fn增量已通过合成联结验收：关闭／开启均保留题目，完整核验字典及独立review_latency_ms可保存；CT检索耗时采用用户命名retrieve_latency_ms，保存辅助及其既有检查随核心更新，不要求旧名或添加兼容别名。下一步仍在原run_retrieval_eval.py按需开启，三方法共同复用，不新增运行脚本。三份既有本地控制输入位于data/evaluation/evidence_review/smoke_01，保留不冒充实际检索结果。完整任务见下段与PROJECT_CONTEXT.md第1节／10.5.1；助手不代写核心或代跑，后续LangGraph直接复用review_evidence，不依赖含gold的评测main。

原run_retrieval_eval.py可选评估已通过5项入口／CLI与9组假模型联结，并完成medical_v3_bm25_ct_review_smoke_3_01真实3题。三次有效结构化响应共7527 tokens，语义问题见[联调记录](medical_v3_bm25_baseline.md)。当前复用同入口和原--evidences参数，以scope_context_control_5.jsonl给同三题提供明确范围依据，只做评估器诊断；索引实际仅5条，不计作全库检索改进。准备记录在本地results/medical_v3_bm25_ct_review_scope_control_3_01_preparation.json；助手不改核心或prompt、不代跑，真实调用由用户执行。完整进度见PROJECT_CONTEXT.md第1节。

受控对照现已由用户完成：三题充分性由false／false／false变为true／true／false，前两题不必要缺项消失，第三题仍索要超出当前范围的资料。用户随后只改evidence_review.py现有system提示词，强化当前决策层次、缺失事实的必要性、上游适用条件与两类缺口独立判断；五字段和Python校验、模型、数据均保持。助手已通过语法／消息构造检查，并以AST确认提示词以外代码不变，未修改核心或发起新调用。下一项由用户运行medical_v3_bm25_ct_review_scope_control_3_02，同组3题／5片段／deepseek_flash；本地_preparation.json保存新旧身份，真实效果待回归，完整开发验证仍待完成。

02与03现已由用户完成，分别使用Flash和新增deepseek_v4_pro profile；模型响应标识与命令／配置一致。三轮逐题问题、候选ID／分数及Recall相同，02标签true／true／false，03全false；02第三题仍过度追问和补查，03前两题反而混淆已知筛查背景与资格条件，第一题还把证据内容归入报告。03第三题的missing_evidence为空，是两类缺口区分的局部改善。详见[实测对照](medical_v3_bm25_baseline.md#2026-11-26提示词增量后的flash与v4-pro对照)，不据标签数认定安全或准确，不因三题切换默认。两个_validation.json及03_comparison.json保留本地，下一项是既定正式开发验证；助手未调用模型或新增脚本。

| 根目录文件 | 职责 | 代码来源 |
| --- | --- | --- |
| retrieval_service.py | CLI／HTTP共用检索资源构造；search_evidence负责来源限定、搜索及耗时 | 助手抽取公共构造；用户编排搜索 |
| api.py | HTTP搜索／证据QA、lifespan及SQLite轨迹；真实10请求和原件回查通过 | 助手协议配套；用户连接搜索响应 |
| retrieve_core.py | NumPy点积Top-K与Qdrant查询，统一返回原证据ID、正文和定位；数据库迁移及持久化已实测 | 用户核心；助手格式检查 |
| retrieve_bm25.py | 分词、BM25 构建与检索 | 用户 |
| retrieve_rrf.py | 多路排名融合与统一查询编排，12项合成检查通过；CLI已接入 | 用户 |
| rerank_core.py | 纯函数12项无权重验收通过，保留原生转换异常；Qwen4B／8B及BGE真实完整运行已共用 | 用户；助手仅整理异常提示及无用导入／空白 |
| query_rewrite.py | 单题真实CT通过；批量rewrite_queries已通过4题混合假响应及编程异常传播检查，失败记录／用量保留；无批量API或改写检索收益 | 用户；助手未修改核心 |
| qa_core.py | 单题真实联调通过；iter_question_answers通过19项本地检查，支持惰性逐题产出、统一检索与API失败继续，无真实批量成绩 | 用户；助手只读检查，未修改核心 |
| evidence_review.py | 用户实现状态、单轮节点、条件图和批量接入；实际图及批量联调通过，真实图修正效果待验证 | 用户核心；助手受托补格式检查、原文映射与纯路由 |
| run_query_rewrite.py | 独立读取LLM配置、加载项目环境并单次调用核心；用户真实CT单题通过，422／96／518 tokens，CLI已统一--config | 用户；助手只纠正CLI参数，业务函数未改 |
| run_query_rewrite_batch.py | 指定划分／limit、共享客户端、保存结果；用户真实8题已核验，1变化有语义观察，尚无检索收益 | 用户；助手未修改实现 |
| query_rewrite_io.py | save_rewrite_results保存逐题JSONL、状态／已知token摘要及公开运行配置，防覆盖；实际单题已无损归档 | 助手辅助，每行中文注释；不调用模型或读取环境 |
| frozen_candidates_io.py | 核对冻结产物和数据身份，按query_id恢复候选原文／分数／来源；6项检查及真实324题加载通过，不加载模型或向量 | 助手辅助，逐行中文注释 |
| retrieve_evalution.py | 两类Recall、逐题批量评测及可选review_fn；合成联结通过，CT分阶段计时为retrieve_latency_ms／review_latency_ms | 用户；助手未改核心 |
| run_retrieval_eval.py | 三方法可选评估入口；假模型联结及3题真实链路完成，复用--evidences做固定问题的上下文诊断 | 用户；助手未改核心 |
| embedding_index.py | 分批模型编码／缓存恢复，新增稳定点ID与Qdrant分批入库／完整集合复用 | 用户核心；助手索引身份与格式配套 |
| embedding_adapter.py | 共享模型构造与显式FP32输出归一化；6项无权重验证通过，预检和正式入口已共用，真实GPU预检03通过 | 助手辅助，逐行中文注释 |
| reranker_adapter.py | build_reranker加载固定CrossEncoder；describe_reranker记录实际设备／精度／长度／指令等；Qwen4B／8B及BGE真实完整运行均已核对 | 助手辅助，逐行中文注释 |
| embedding_cache_io.py | 向量缓存身份、断点／发布及完整历史快照只读复用；保留原编码环境记录 | 助手配套，中文注释 |
| retrieval_results_io.py | QA与审查共用流式保存；审查区分题数和调用数，逐轮累计失败及成功成本，检查完整轨迹 | 助手辅助，逐行中文注释，QA保存和评分不改 |
| benchmark_data.py | BEIR读取与apply_query_rewrites已完成；MIRAGE全量／五单任务读取、四列问题表与独立gold字典已验收，旧函数不变 | 用户；助手未改核心 |
| benchmark_eval.py | 原检索评测保留；evaluate_multiple_choice支持任务宏平均及PubMedQA F1，已用于500题真实无检索开发基线 | 用户；助手未改核心 |
| run_benchmark_eval.py | 三方法检索／QA共用构造；公共步骤7项、回答审查入口9项、CLI7项本地检查通过，真实全量审查待用户运行 | 用户；助手受托提取公共步骤及补常规格式检查 |
| run_reranking_eval.py | 固定候选重排入口；四套重排dev已核对，旧历史资源异常继续披露；CLI统一--config且原业务函数不变 | 用户；助手只纠正CLI参数 |

## 数据维护模块

configs/llm_profiles.json由助手补充，保存公开参数，不含密钥；真实8题生成核验及语义观察原件保留。适配及两组评测记录分别为results/query_rewrite_input_adapter_validation_01.json、query_rewrite_paired_eval_validation_01.json；成功来源标签沿用用户的llm_rewrite_query。下一项在原入口增量接入三方法可选改写，具体任务见query_rewrite_task.md，不继续独立入口。复用保存的改写和原文档缓存，不重发API；CLI只用--config／args.config，保留原默认参数和run-name可选公式。未跟踪草稿不由助手删除。

configs/reranker_profiles.json保存三种重排候选的固定版本与运行参数。tests现有21个模块；原模型支持／入口相关50项与预检辅助相关14项均通过，真实GPU预检另有已保存报告。新增test_beir_run_validation.py的4项验证新重排／原BM25的完整临时产物协议、候选集合、固定配置与资源CLI身份；未加载模型。当前用户下一项见reranking_runtime_task.md完整开发集节；文末“17个模块”属于此前整理记录。

| scripts/data 内的模块 | 保留理由 |
| --- | --- |
| prepare_medical_corpus.py | PMC 候选查询与原始 XML 下载可复现 |
| prepare_drug_sources.py | DailyMed 产品身份解析及官方来源下载可复现 |
| prepare_mirage_data.py | 独立外部题库的下载、许可保留与快照核验 |
| prepare_fdarxbench.py | 固定作者归档下载／许可／原件统计及标签分组划分；verify-only复现现有清单，不执行检索或模型 |
| medical_corpus_parsing.py | 主库结构化正文、表格与长度处理，构建和测试仍依赖 |
| build_medical_corpus.py | 从原始快照重建统一主库和来源清单 |
| validate_medical_corpus.py | 独立核对主库片段、位置、指纹和 token |
| document_parsing.py | CT PDF 编号注释分段，CT 构建和测试仍依赖 |
| ct_data_pipeline.py | CT 原始资料适配及统一证据构建 |
| ct_case_blueprints.py | 保存合成题家族与初标依据，不是废弃样例 |
| validate_ct_data.py | CT 来源位置、划分与标注引用的完整性核验 |
| build_ct_evaluation.py | 以固定条款扩展评测题，保护旧题与人工复核表，不做检索 |
| validate_ct_evaluation.py | 独立核对扩题划分、原文位置、旧成绩与完整文档向量身份 |
| prepare_nfcorpus.py | 固定BEIR官方镜像提交和原始文件，转换标准BEIR容器并核对ID／划分 |
| validate_nfcorpus.py | 独立核验原始字段、标签文件、数据身份及本地token长度，不执行模型 |

这些脚本不进入检索／编码运行时的隐式调用。日常从根目录入口开发；需要维护数据时，按[下载和处理记录](data_acquisition_and_processing.md)使用 `python -m scripts.data.模块名`。

## 评测核验工具

scripts/evaluation/preflight_reranker.py由助手提供，调用与正式入口相同的加载器和模型构造接口，扫描全部固定候选的真实联合输入长度；batch1保留首两对加最长一对，batch>1选出最长batch_size对实际覆盖完整批次，报告实际样本数及是否覆盖整批，记录CUDA／BF16／预算／显存及来源指纹，不运行完整排序评分。Qwen4B batch1、8B batch4预检01及4B batch4预检02均已完成，正式dev也已执行；4B预检02资源后来被中断尝试覆盖，原JSON与日志保留，历史异常见ENG-025，不能将当前资源文件与旧成功JSON拼作同一轮。tests/test_reranker_preflight.py现5项CPU检查，BGE下载后继续复用工具独立预检。

scripts/evaluation/validate_beir_run.py已适配frozen_rerank：固定候选集合／模型实际配置与原最大K召回不变量核对，按重排入口实际--profile检查资源命令，旧方法保留--method。4项新临时检查通过；正式完整运行结束后再核对原始产物，不为适配核验工具修改用户CLI。

scripts/evaluation/validate_beir_run.py从已保存run及原始标注重新评分，检查题目覆盖、原query、分数、指标均值、输入／源码与资源统计，验证通过后更新本地审计。它不重新检索或加载模型，不在检索入口中隐式运行。三种方法首轮均通过；Dense缓存分块核对形状、数值、范数与文件身份，RRF还从归档两路排名独立重算324题的名次贡献并检查旧产物未改。历史执行快照必须匹配回执，后续开发后的当前工作区是否一致另报布尔值；结果汇总见docs/nfcorpus_retrieval_baselines.md。

## 清理范围与记录

本轮新增scripts/evaluation/preflight_embeddings.py，负责用户终端的小批模型预检，检查真实设备／精度、输入长度、向量与GPU峰值；不创建全库向量或评测效果。tests/test_embedding_preflight.py有4项无权重检查通过。完整运行命令及分工见docs/dense_model_selection_task.md。

本次将 10 个数据脚本移出根目录，同步脚本之间及测试中的导入，调整 3 个 ROOT 定位和构建清单中的代码路径。没有发现可以直接丢弃且完全没有复现／测试用途的独立临时源码，因此没有为了减少数量而删掉下载与验证能力。9 个旧路径的自动编译 .pyc 已删除，可由 Python 自动重建。

tests中现有17个测试模块，均有逐行中文注释。test_embedding_index.py验证编码恢复；test_rrf_fusion.py含7项融合和5项编排，已通过。test_retrieval_entry.py的5项入口检查已通过，使用临时数据、假模型及真实小型检索／评分／保存。test_retrieval_results_io.py的6项检查验证分组／旧平铺保存、配置不变与错误定位。test_ct_evaluation.py的4项检查验证来源选择漂移、家族边界及实际快照重建／人工修改保护。test_benchmark_data.py的9个方法检查公开dev、通用目录和数据完整性，已全部通过。test_benchmark_eval.py现有10个方法，原7项验证单次预算、原查询、等级排序、自定义K、空命中分母和异常输入，新3项验证ID回调、完整重排句对／候选副本和空题分母，均已通过；只用小型材料与假打分器。加载器6项及重排核心12项同时通过，共28项，真实324题另外验证候选联结和召回集合不变量，不是模型效果。test_beir_results_io.py的6项检查验证BEIR三份产物、空题分母、输入指纹、配置保真、矛盾run拒绝与覆盖保护，已通过；旧保存6项也复验通过。test_benchmark_entry.py的15项检查使用临时BEIR、假模型和真实小型检索／保存验证入口，已全部通过。其他覆盖来源位置、数据划分和缓存恢复。scripts的两个__init__.py仅标记Python包。

原始数据、冻结清单、历史执行源码快照、结果及 Notebook 作为已有记录保留。Notebook 中的历史根目录导入可能是当时的路径，当前操作以脚本和本文目录为准，不把 Notebook 重新作为生产依赖。

整理前源码与迁移清单：results/source_maintenance_2026-11-19。该目录是历史审计，不是新的运行入口。未来真正无依赖的一次性探测脚本可以删除，但其输入来源、命令／参数、时间与指纹、失败原因及最终产物必须先进入文档或审计记录。

模型命令通过scripts/project_env.sh启动；它只对子进程设置项目内模型／下载后端缓存，不更改全局shell配置。缓存迁移记录在results/model_cache_migration_2026-11-24.json，下载和加载命令以docs/dense_model_selection_task.md更新版为准。
