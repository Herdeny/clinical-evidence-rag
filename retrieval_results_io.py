# 下面的文档字符串说明本模块、类或函数的用途和适用边界。
"""Save learner outputs; generation, retrieval and scoring logic remain caller-owned."""

# 导入内容指纹工具。
import hashlib
# 导入JSON 编解码工具。
import json
# 导入路径对象 Path，便于定位脚本、组合目录并读写文件。
from pathlib import Path

# 导入表格及 JSONL 读写工具。
import pandas as pd


def _summarize_model_calls(results, *, empty_token_total=0):
    """统一汇总实际模型调用；零调用沿用各类历史报告的输出口径。"""
    token_fields = ('input_tokens', 'output_tokens', 'total_tokens')  # 已知用量须包含三个完整字段。
    known_usage = []  # 失败但已有完整用量的调用也参与求和。
    for result in results:
        if type(result) is not dict:
            raise TypeError('model call result must be a dictionary')  # 不把未解析文本当成调用记录。
        if result['status'] not in ('ok', 'error'):
            raise ValueError('invalid model call status')  # 跳过或未作答不计为模型调用。
        usage = result.get('usage_metadata')  # 未知用量保持未知。
        if isinstance(usage, dict) and all(type(usage.get(key)) is int and usage[key] >= 0 for key in token_fields):
            known_usage.append(usage)  # 不完整或非法用量不能补零求和。
    unknown_total = empty_token_total if not results else None  # 无调用与有调用但全未知分别处理。
    return {  # 各任务只需补充自己的题数、阶段数及计数范围。
        'call_count': len(results),  # 每次真实调用只收集一次。
        'ok_count': sum(result['status'] == 'ok' for result in results),  # 返回格式可用，不表示医学正确。
        'error_count': sum(result['status'] == 'error' for result in results),  # 包括已产生用量的失败调用。
        'usage_known_count': len(known_usage),  # 完整已知用量的调用数量。
        'usage_unknown_count': len(results) - len(known_usage),  # 不将未知调用伪装成免费。
        'known_token_totals': {key: sum(usage[key] for usage in known_usage) if known_usage else unknown_total for key in token_fields},  # 保留既有字段与统计结果。
    }


def prepare_api_trace_store(path):
    """准备本地HTTP问答与报告轨迹表，不保存客户端或凭据。"""
    import sqlite3  # 轨迹使用标准库SQLite，不引入外部服务。
    from contextlib import closing  # SQLite事务上下文不会自动关闭连接。
    path = Path(path).resolve()  # 数据库位置只由服务配置指定。
    path.parent.mkdir(parents=True, exist_ok=True)  # 本地运行数据放在项目cache目录。
    with closing(sqlite3.connect(path, timeout=10)) as connection:
        connection.execute('PRAGMA journal_mode=WAL')  # 允许查询历史时继续追加新轨迹。
        with connection:
            connection.execute('CREATE TABLE IF NOT EXISTS qa_traces (trace_id TEXT PRIMARY KEY, corpus_id TEXT NOT NULL, created_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, payload_json TEXT NOT NULL)')  # 每个请求对应一份完整JSON轨迹。
            connection.execute('CREATE TABLE IF NOT EXISTS report_traces (trace_id TEXT PRIMARY KEY, report_id TEXT NOT NULL, created_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, payload_json TEXT NOT NULL)')  # 上传原图以报告身份关联，不冒称检索语料。
    return path  # 后续请求分别持有短生命周期连接。


def save_api_trace(path, *, trace_id, corpus_id, payload):
    """保存一次请求的原始响应及调用成本，已有标识不覆盖。"""
    import sqlite3  # 使用独立短连接，避免跨HTTP线程共用连接。
    from contextlib import closing  # 事务提交和关闭连接分别管理。
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False)  # 非法数值不写成不可复查的JSON。
    with closing(sqlite3.connect(Path(path), timeout=10)) as connection:
        with connection:
            connection.execute('INSERT INTO qa_traces (trace_id, corpus_id, payload_json) VALUES (?, ?, ?)', (trace_id, corpus_id, data))  # 参数绑定避免把输入解释成SQL。


def save_report_api_trace(path, *, trace_id, report_id, payload):
    """保存报告请求的原图身份、抽取结果及原始模型响应。"""
    import sqlite3  # 报告请求同样使用独立短连接。
    from contextlib import closing  # 事务完成后关闭连接。
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False)  # 输入和原始响应原样序列化。
    with closing(sqlite3.connect(Path(path), timeout=10)) as connection:
        with connection:
            connection.execute('INSERT INTO report_traces (trace_id, report_id, payload_json) VALUES (?, ?, ?)', (trace_id, report_id, data))  # 同图多次请求各留独立轨迹，旧标识不覆盖。


def save_report_upload(stream, *, upload_dir, max_bytes):
    """按实际字节摘要保存上传原件，不使用客户端文件名拼接路径。"""
    import os  # 用同目录硬链接原子发布，避免并发请求覆盖原件。
    import tempfile  # 接收未完成的内容只进入本次临时文件。
    upload_dir = Path(upload_dir).resolve()  # 保存位置只由服务配置决定。
    upload_dir.mkdir(parents=True, exist_ok=True)  # 原件仍放在项目缓存目录。
    digest, count = hashlib.sha256(), 0  # 摘要与大小来自实际读取内容。
    temporary_path = None  # 失败时只清理本次临时文件。
    try:
        with tempfile.NamedTemporaryFile(dir=upload_dir, prefix='.upload-', delete=False) as target:
            temporary_path = Path(target.name)  # 临时文件与最终原件位于同一文件系统。
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                count += len(block)  # 不信任HTTP头声明的文件大小。
                if count > max_bytes:
                    raise OverflowError('report upload exceeds the configured byte limit')  # 超限时不发布半份原件。
                digest.update(block)  # 原始字节不压缩、不缩放、不重新编码。
                target.write(block)  # 分块写入，避免额外构建完整内存副本。
        if count == 0:
            raise ValueError('report upload is empty')  # 空文件不进入模型。
        image_sha256 = digest.hexdigest()  # 内容相同的文件具有相同原件身份。
        path = upload_dir / f'{image_sha256}.bin'  # 扩展名不决定实际图片格式。
        try:
            os.link(temporary_path, path)  # 目标已存在时不覆盖，包括同时上传同图的情况。
        except FileExistsError:
            if _sha256_file(path) != image_sha256:
                raise ValueError('stored report image differs from its SHA-256 identity')  # 原件损坏不当作有效复用。
        return {'image_path': str(path), 'image_sha256': image_sha256, 'byte_count': count}  # 仅返回输入身份，不含Base64。
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)  # 成功发布后也清理临时文件名。


# 定义 _sha256_file：以流式读取计算输入文件指纹，记录评测真正使用的数据版本。
def _sha256_file(path):
    # 设置摘要计算器：初始化 SHA-256 内容摘要。
    digest = hashlib.sha256()
    # 进入受管理的上下文：按指定读写模式打开文件，并在 with 退出时关闭句柄。
    with Path(path).open("rb") as stream:
        # 每次读取 1 MiB；遇到空字节 b'' 时停止，避免一次读入整个大文件。
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            # 把下一块内容加入同一个摘要计算器。
            digest.update(block)
    # 返回取出已经计算好的十六进制内容指纹，结束本次函数调用。
    return digest.hexdigest()


def _save_streamed_results(records, *, summarize_fn, config, run_name, result_dir):  # 供QA与审查共用逐题保存、输出保护和运行状态记录。
    import os  # 原子替换本轮自己创建的运行状态文件。
    import tempfile  # 临时状态文件仍放在本轮结果目录。
    if not isinstance(run_name, str):  # 区分前缀的类型错误。
        raise TypeError("run_name must be a string")  # 不强行转换用户输入。
    if not run_name.strip() or Path(run_name).name != run_name or run_name in (".", ".."):  # 前缀应是单个非空文件名。
        raise ValueError("run_name must be a nonempty filename prefix")  # 不让文件写到结果目录以外。
    if not callable(summarize_fn):  # 每类任务提供自己的摘要函数。
        raise TypeError("summarize_fn must be callable")  # 在消费生成器之前拒绝错误配置。
    if not isinstance(config, dict):  # 运行配置应是公开参数字典。
        raise TypeError("config must be a dictionary")  # 不读取环境变量或密钥。
    config_copy = json.loads(json.dumps(config, ensure_ascii=False, allow_nan=False))  # 先确认配置可保存，同时避免改动原配置。
    result_dir = Path(result_dir)  # 沿用现有保存函数的目录参数。
    paths = {kind: result_dir / f"{run_name}_{suffix}" for kind, suffix in (("results", "results.jsonl"), ("summary", "summary.json"), ("run", "run.json"))}  # 仍使用三份标准输出。
    for path in paths.values():  # 在开始迭代或请求模型之前检查全部文件。
        if path.exists():  # 任何已有输出都阻止本轮覆盖。
            raise FileExistsError(path)  # 让调用者手动更换运行编号。
    result_dir.mkdir(parents=True, exist_ok=True)  # 只创建调用方指定的结果目录。
    run = {"run_name": run_name, "config": config_copy, "status": "running", "saved_count": None}  # 运行中不伪造已完成计数。
    with paths["run"].open("x", encoding="utf-8") as stream:  # 独占创建运行记录，防止同名任务并发覆盖。
        json.dump(run, stream, ensure_ascii=False, indent=2, allow_nan=False)  # 在拉取第一条模型结果前写下配置。
        stream.write("\n")  # 保持可读文本格式。
    def update_run():  # 只更新本轮刚独占创建的运行文件。
        temporary_path = None  # 仅跟踪本次更新自己创建的临时文件。
        try:  # 更新状态时不留下半份JSON。
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=result_dir, prefix=f".{run_name}.", suffix=".tmp", delete=False) as stream:  # 临时文件与目标位于同一目录。
                temporary_path = Path(stream.name)  # 保存本次临时文件路径。
                json.dump(run, stream, ensure_ascii=False, indent=2, allow_nan=False)  # 先写完整运行状态。
                stream.write("\n")  # 保持末尾换行。
            os.replace(temporary_path, paths["run"])  # 原子替换本轮已有状态，不触碰其他运行。
        finally:  # 成功或失败都只清理自己的临时文件。
            if temporary_path is not None:  # 尚未创建时不做删除操作。
                temporary_path.unlink(missing_ok=True)  # 替换成功后原临时路径已经不存在。
    saved = []  # 保留已经写入的记录，交给相应任务摘要函数。
    try:  # 失败时保留已生成的结果，并继续向外抛出原异常。
        with paths["results"].open("x", encoding="utf-8") as stream:  # 原始逐题输出独占创建，不截断旧文件。
            for record in records:  # 每次取值会拉动调用者的生成器，模型仍由其核心执行。
                line = json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n"  # 原样序列化全部字段，不重新解释回答。
                stream.write(line)  # 每次只追加当前一题。
                stream.flush()  # 收到一题就交给文件系统，不等全部问题结束。
                saved.append(record)  # 只有写入完成的记录才计入已保存数量。
        summary = summarize_fn(saved)  # 由调用方生成本类任务摘要，共用后续文件输出。
        payload = json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n"  # 完成全部序列化后才创建完成摘要。
        with paths["summary"].open("x", encoding="utf-8") as stream:  # 未完成的运行不会提前生成完整成绩文件。
            stream.write(payload)  # 保存调用方生成的完整摘要。
        run.update(status="completed", saved_count=len(saved), output_sha256={kind: _sha256_file(paths[kind]) for kind in ("results", "summary")})  # 只在迭代、摘要及文件写入均完成后标记完成。
        update_run()  # 写下完成状态和产物指纹。
        return summary  # 返回与摘要文件完全一致的对象。
    except BaseException as exc:  # 此处只记录运行状态，不把核心异常改成成功或其他异常。
        run.update(status="interrupted" if isinstance(exc, (KeyboardInterrupt, SystemExit)) else "failed", saved_count=len(saved), error={"type": type(exc).__name__, "message": str(exc)})  # 明确区分中断与失败。
        try:  # 尽力记录状态，但不能遮蔽最初的异常。
            update_run()  # 已写入的JSONL始终保留。
        except Exception:  # 磁盘等故障可能同时阻止状态更新。
            pass  # 保留最初异常；旧的running状态和原始结果仍可回查。
        raise  # 向调用者原样抛出异常，不删除已付费得到的响应。


def save_qa_results(records, *, score_fn, config, run_name, result_dir):  # 保存问答结果及证据流程的逐次调用成本。
    from collections import Counter  # 汇总证据流程的最终动作和停止原因。
    from math import isfinite  # 拒绝无法解释的耗时数值。
    from numbers import Real  # 耗时接受实数，不接受布尔值。
    from statistics import mean, median  # 分别汇总每种测量范围的耗时。
    if not callable(score_fn):  # 原QA仍要求调用者提供评分函数。
        raise TypeError("score_fn must be callable")  # 在消费生成器前拒绝类型错误。
    def summarize(saved):  # 只为已经写入的QA记录生成摘要。
        eval_df, metrics = score_fn(saved)  # 生成结束后使用传入的评分回调汇总结果。
        label_qa = config.get("qa_format") == "label_open_ended"  # 原生开放式问答有独立的生成后判分阶段。
        label_graph = label_qa and any(record.get("evidence_state") is not None for record in saved)  # 普通标签条件保持原来的两个阶段。
        stage_results = {stage: [] for stage in (("answer", "grading") if label_qa else ("answer", "evidence_review", "query_rewrite"))}  # 只收集当前任务实际发生的阶段。
        measured = {field: [] for field in (("context_latency_ms", "qa_latency_ms", "grading_latency_ms") if label_qa else ("retrieve_latency_ms", "qa_latency_ms", "evidence_latency_ms", "review_latency_ms", "rewrite_elapsed_ms"))}  # 全标签材料取用不冒称检索耗时。
        if label_graph:  # 评估和改写使用各轮历史，避免只计最后一次调用。
            stage_results.update(evidence_review=[], query_rewrite=[])  # 与旧图使用相同的阶段名称。
            measured.update(evidence_latency_ms=[], review_latency_ms=[], rewrite_elapsed_ms=[])  # 整图与内部调用分开记录。
        graph_states = []  # 普通RAG没有证据图状态。
        for record in saved:  # 未作答题和失败题同样保留轨迹与已经发生的成本。
            result = record["result"]  # 最终问答结果可能来自模型，也可能表示未进入问答阶段。
            if type(result) is not dict: raise TypeError("QA result must be a dictionary")  # 不把未解析文本当作结果。
            if result["status"] not in ("ok", "error", "unanswered"): raise ValueError("invalid QA result status")  # 未作答与技术错误分开记录。
            state = record.get("evidence_state")  # 没有该字段时沿用原单次问答记录。
            if state is not None:
                if type(state) is not dict: raise TypeError("evidence_state must be a dictionary")  # 完整图状态使用字典。
                graph_states.append(state)  # 后续仅汇总实际启用图的题目。
                for history_field, result_field, stage, elapsed_field in (
                    ("review_history", "review_result", "evidence_review", "review_latency_ms"),
                    ("rewrite_history", "rewrite_result", "query_rewrite", "rewrite_elapsed_ms"),
                ):  # 评估和查询生成各自使用对应历史，不读取最新结果副本。
                    history = state[history_field]  # 每条历史代表一次实际模型调用。
                    if type(history) is not list: raise TypeError(f"{history_field} must be a list")  # 不把其他容器误计为多次调用。
                    for item in history:
                        stage_results[stage].append(item[result_field])  # 失败调用也计入次数和已知用量。
                        measured[elapsed_field].append(item[elapsed_field])  # 使用该次调用原有计时。
            if record.get("qa_latency_ms") is not None or (state is None and result["status"] != "unanswered"):  # 图未作答时没有QA调用；旧记录默认每题调用一次QA。
                stage_results["answer"].append(result)  # 不把图失败的派生结果当作额外模型调用。
            if label_qa:  # None表示没有判分调用，不计作未知用量。
                grading_result = record["grading_result"]  # 只读取实际逐题记录，不复制生成结果。
                if grading_result is not None:  # 解析或接口失败的判分仍是一轮实际调用。
                    if record["grading_latency_ms"] is None: raise ValueError("grading call is missing its latency")  # 不漏记已经执行的阶段。
                    stage_results["grading"].append(grading_result)  # 已知失败用量照常计入。
                elif record["grading_latency_ms"] is not None: raise ValueError("grading latency exists without a grading call")  # 不把跳过判分写成实际调用。
            for field in (("context_latency_ms", "qa_latency_ms", "grading_latency_ms") if label_qa else ("retrieve_latency_ms", "qa_latency_ms", "evidence_latency_ms")):
                if record.get(field) is not None:
                    measured[field].append(record[field])  # 未执行阶段不伪造零耗时。
            if label_graph and record.get("evidence_latency_ms") is not None:  # 标签图墙钟与检索累计不相加。
                measured["evidence_latency_ms"].append(record["evidence_latency_ms"])  # 包含检索、评估、查询生成与图开销。

        call_results = [result for results in stage_results.values() for result in results]  # 各阶段的真实调用合并一次。
        call_summaries = {stage: _summarize_model_calls(results) for stage, results in (("all", call_results), *stage_results.items())}  # 共用完整已知用量与失败统计。
        generation = {
            "query_count": len(saved),  # 全部已保存题目，包括未作答题。
            **call_summaries.pop("all"),  # 总成本覆盖评估、改写和最终问答。
            "answer_generation_call_count": len(stage_results["answer"]),  # 实际进入最终问答的次数。
            **({"grading_call_count": len(stage_results["grading"])} if label_qa else {"evidence_review_call_count": len(stage_results["evidence_review"]), "query_rewrite_call_count": len(stage_results["query_rewrite"])}),  # 原QA计数字段保持，标签QA额外列出独立判分。
            "by_stage": call_summaries,  # 各阶段独立列出调用状态与token统计。
            "count_scope": "query_count counts saved questions; call_count, ok_count and error_count count actual model calls.",
            "usage_scope": "Actual answer and grading calls; includes known failed-call usage; excludes skipped grading and unknown or partial usage." if label_qa else "Actual answer calls and all evidence-review/query-rewrite history entries; includes known failed-call usage; excludes terminal-result copies and unknown or partial usage.",  # 两类任务分别明确成本范围。
        }
        if label_graph:  # 保留普通标签摘要格式，只在真实使用图时扩展阶段计数。
            generation.update(evidence_review_call_count=len(stage_results["evidence_review"]), query_rewrite_call_count=len(stage_results["query_rewrite"]))  # 问题数与实际调用数分开。
            generation["usage_scope"] = "Actual answer and grading calls plus all evidence-review/query-rewrite history entries; includes known failed-call usage; excludes skipped grading, terminal copies and unknown or partial usage."  # 已处理图失败不伪装成零成本。
        scopes = {
            "retrieve_latency_ms": "sum of retrieval calls per question; excludes evidence review, query rewriting and answer generation",
            "qa_latency_ms": "per answer-generation model call; excludes context acquisition and answer grading" if label_qa else "per final answer-generation call; excludes the evidence graph",  # 原生成计时范围保持，标签任务明确排除取材与判分。
            "evidence_latency_ms": "graph.invoke wall time per question; includes retrieval, evidence review, query rewriting and graph overhead",
            "review_latency_ms": "per evidence-review model call",
            "rewrite_elapsed_ms": "per query-rewrite model call",
            "context_latency_ms": "sum of actual retrieval calls per label question; excludes evidence review, query rewriting, graph overhead, index construction, answer generation and grading" if label_graph else "per context-provider call; source-scoped retrieval or full-label lookup; excludes index construction, answer generation and grading",  # 不将全标签查表或评估时间标成检索。
            "grading_latency_ms": "per actual answer-grading model call; excludes skipped grading and answer generation",  # 不与生成或取材时间相加。
        }
        latency = {}  # 不把整图耗时与内部阶段耗时相加。
        for field, values in measured.items():
            for value in values:
                if isinstance(value, bool) or not isinstance(value, Real): raise TypeError(f"{field} must contain real numbers")  # 时间不是字符串或布尔值。
                if not isfinite(value) or value < 0: raise ValueError(f"{field} must contain finite nonnegative values")  # 拒绝负数或无穷值。
            values = [float(value) for value in values]  # JSON摘要使用普通浮点数。
            latency[field] = {"count": len(values), "mean": mean(values) if values else None, "median": median(values) if values else None, "scope": scopes[field]}
        summary = {"metrics": metrics, "generation": generation, "latency": latency, "per_query": eval_df.to_dict(orient="records")}  # 评分表保存在摘要中，不覆盖原始输出。
        if graph_states:
            summary["evidence_retrieval"] = {
                "query_count": len(graph_states),  # 实际使用证据图的题目数。
                "retrieval_call_count": sum(len(state["retrieval_history"]) for state in graph_states),  # 包含初次检索。
                "followup_question_count": sum(len(state["retrieval_history"]) > 1 for state in graph_states),  # 实际执行过补查的题目数。
                "final_actions": dict(Counter(state["action"] for state in graph_states)),  # 模型判断及程序路由的最终动作分布。
                "stop_reasons": dict(Counter(state["stop_reason"] for state in graph_states if state["stop_reason"] is not None)),  # 逐类保留停止原因。
            }
            if label_graph:  # 已处理评估／改写失败回退到实际材料回答，独立报告图可靠性。
                summary["evidence_retrieval"]["handled_graph_error_question_count"] = sum(state["stop_reason"] in ("evidence_review_error", "query_rewrite_error") for state in graph_states)  # 不混入回答及离线判分的技术错误数。
        return summary  # 将原QA摘要交给共同保存流程。
    return _save_streamed_results(records, summarize_fn=summarize, config=config, run_name=run_name, result_dir=result_dir)  # 复用逐题写入与运行状态管理。


def save_report_extraction_results(records, *, score_fn, config, run_name, result_dir, author_score_fn=None):
    """复用流式保存底座，汇总报告字段成绩及实际调用尝试的成本。"""
    from collections import Counter  # 汇总规范化规则版本，不把格式处理记为模型调用。
    from math import isfinite
    from numbers import Real
    from statistics import mean, median

    if not callable(score_fn):
        raise TypeError("score_fn must be callable")
    if author_score_fn is not None and not callable(author_score_fn):
        raise TypeError("author_score_fn must be callable or None")

    def summarize(saved):
        eval_df, metrics = score_fn(saved)  # 标准字段只交给离线评分回调。
        ocr_enabled = config.get("ocr", {}).get("enabled", False)  # OCR专用费用与聊天模型分别汇总。
        stage_results = {"extraction": [], "grading": []}
        image_errors = 0
        reused_count = 0  # 历史抽取记录只计复用数量，不计新模型调用。
        revalidated_results = []  # 离线重新解析的响应与新模型调用分开计数。
        normalization_results = []  # 在线整理及离线重校验共用规范化日志。
        measured = {"image_prepare_latency_ms": [], "extraction_latency_ms": [], "grading_latency_ms": [], "revalidation_latency_ms": []}
        if ocr_enabled:
            measured.update(ocr_latency_ms=[], ocr_cache_latency_ms=[], region_parse_latency_ms=[])  # 只对实际OCR路径添加阶段统计。
        ocr_attempts = []  # 仅收集新请求，缓存历史响应不进入用量合计。
        for record in saved:
            if ocr_enabled:
                if record["report_input"] != "ocr":
                    raise ValueError("OCR run contains a different report input mode")
                for field in ("ocr_called", "ocr_cache_hit"):
                    if type(record[field]) is not bool:
                        raise TypeError(f"{field} must be a boolean")
                if record["ocr_called"] and record["ocr_cache_hit"]:
                    raise ValueError("OCR request and cache hit cannot both be counted")
                if record["input_status"] == "source_image_unreadable":
                    if record["ocr_called"] or record["ocr_cache_hit"] or record["ocr_result"] is not None:
                        raise ValueError("unreadable source cannot contain OCR work")
                if record["ocr_called"]:
                    if record["ocr_latency_ms"] is None:
                        raise ValueError("OCR request requires measured latency")
                    ocr_attempts.append(record)  # HTTP失败也属于一次请求尝试。
                elif record["ocr_latency_ms"] is not None:
                    raise ValueError("uncalled OCR must have no request latency")
                if record["ocr_cache_hit"] and (record["ocr_result"] is None or record["ocr_result"]["status"] != "ok"):
                    raise ValueError("OCR cache hit requires a complete successful response")
            called = record["model_called"]
            if type(called) is not bool:
                raise TypeError("model_called must be a boolean")
            result = record["result"]
            skipped = result["status"] == "skipped"
            reused = record.get("extraction_reused", False)  # 兼容此前未记录该标志的原始实验。
            if type(reused) is not bool:
                raise TypeError("extraction_reused must be a boolean")
            if reused:
                if called or skipped or result["status"] not in ("ok", "error"):
                    raise ValueError("reused extraction requires an uncalled ready-report result")
                if record["input_status"] != "ready":
                    raise ValueError("only ready-source extraction results can be reused")
                if record["image_prepare_latency_ms"] is not None or record["extraction_latency_ms"] is not None:
                    raise ValueError("reused extraction must not include historical preparation or extraction latency")
                if not config.get("extraction_reuse", {}).get("enabled"):
                    raise ValueError("reused extraction requires recorded source provenance")
                reused_count += 1
            if skipped and called:
                raise ValueError("skipped report cannot contain a model attempt")
            if called:
                if result["status"] not in ("ok", "error"):
                    raise ValueError("model attempt requires ok or error result")
                if not isinstance(record["image_info"], dict):
                    raise TypeError("model attempt requires prepared image_info")
                if record["extraction_latency_ms"] is None:
                    raise ValueError("model attempt requires extraction latency")
                stage_results["extraction"].append(result)
            elif not reused:
                if record["extraction_latency_ms"] is not None:
                    raise ValueError("unattempted report must have no extraction latency")
                if result.get("usage_metadata") is not None:
                    raise ValueError("unattempted report must have no model usage")
                if not skipped:
                    if result["status"] != "error":
                        raise ValueError("unattempted ready report must record an image preparation error")
                    if not ocr_enabled or record["failure_stage"] == "image_prepare":
                        image_errors += 1  # OCR上游故障不伪记为原图解码错误。
            if skipped:
                if record["image_prepare_latency_ms"] is not None:
                    raise ValueError("source-unavailable report must have no preparation latency")
            elif not reused and record["image_prepare_latency_ms"] is None:
                raise ValueError("ready report requires image preparation latency")
            graded = record.get("grading_called", False)
            grading_result = record.get("grading_result")
            grading_latency = record.get("grading_latency_ms")
            revalidated = record.get("grading_revalidated", False)  # 原模型运行没有离线重校验标志。
            revalidation_latency = record.get("revalidation_latency_ms")
            if type(graded) is not bool:
                raise TypeError("grading_called must be a boolean")
            if type(revalidated) is not bool:
                raise TypeError("grading_revalidated must be a boolean")
            if graded and revalidated:  # 同一条结果不能同时声称新调用和离线复用。
                raise ValueError("grading cannot be both called and revalidated")
            if revalidated:
                if not config.get("revalidation", {}).get("enabled"):
                    raise ValueError("revalidated grading requires recorded source provenance")
                if grading_latency is not None or revalidation_latency is None:
                    raise ValueError("revalidation requires local latency and no model-call latency")
                if record["original_grading_status"] not in ("ok", "error"):
                    raise ValueError("revalidation requires an original grading status")
            elif revalidation_latency is not None:
                raise ValueError("unattempted revalidation must have no latency")
            if graded or revalidated:
                if result["status"] != "ok" or not (called or reused):
                    raise ValueError("grading requires a successful extraction")
                if not isinstance(grading_result, dict):
                    raise TypeError("grading attempt requires a result dictionary")
                if grading_result["status"] not in ("ok", "error"):
                    raise ValueError("invalid report grading result status")
                if graded and grading_latency is None:
                    raise ValueError("grading attempt requires grading latency")
                if graded:
                    stage_results["grading"].append(grading_result)  # 只有本轮实际模型调用进入费用统计。
                else:
                    revalidated_results.append((record["original_grading_status"], grading_result))  # 保留离线前后状态。
                normalization = grading_result.get("normalization")  # 旧响应不要求伪造规范化事件。
                if normalization is not None:
                    if not isinstance(normalization, dict) or type(normalization["applied"]) is not bool or not isinstance(normalization["proposed_changes"], list):
                        raise TypeError("invalid grading normalization metadata")
                    if normalization["applied"] and (grading_result["status"] != "ok" or not normalization["proposed_changes"]):
                        raise ValueError("applied normalization requires accepted changes")
                    normalization_results.append(normalization)
            elif grading_result is not None or grading_latency is not None:
                raise ValueError("unattempted grading must have no result or latency")
            elif config.get("evaluation", {}).get("llm_grading") and result["status"] == "ok":
                raise ValueError("successful extraction requires an LLM grading attempt")
            for field, values in measured.items():
                value = record.get(field)
                if value is None:
                    continue
                if isinstance(value, bool) or not isinstance(value, Real):
                    raise TypeError(f"{field} must be a real number")
                if not isfinite(value) or value < 0:
                    raise ValueError(f"{field} must be finite and nonnegative")
                values.append(float(value))

        token_fields = ('input_tokens', 'output_tokens', 'total_tokens')  # OCR参考用量独立于聊天模型调用统计。
        call_results = [result for results in stage_results.values() for result in results]  # 复用／离线重校验不进入新调用列表。
        call_summaries = {stage: _summarize_model_calls(results) for stage, results in (("all", call_results), *stage_results.items())}  # 各阶段与总计使用同一口径。
        generation = {
            "report_count": len(saved),
            **call_summaries.pop("all"),
            "extraction_call_count": len(stage_results["extraction"]),
            "extraction_reused_count": reused_count,
            "grading_revalidated_count": len(revalidated_results),
            "grading_call_count": len(stage_results["grading"]),
            "by_stage": call_summaries,
            "count_scope": "report_count counts all saved reports; call_count, ok_count and error_count count current-run model invocation attempts, including API errors; reused extractions and revalidated grades are not new calls.",
            "usage_scope": "Complete usage from current-run extraction and grading calls, including failed responses; excludes historical reused extraction/grading usage, skipped inputs, image preparation errors and unknown or partial usage.",
        }
        scopes = {
            "image_prepare_latency_ms": "per ready-report image preparation attempt; includes reading, hashing, format verification and base64 encoding; excludes model calls",
            "extraction_latency_ms": "per single-image extraction invocation attempt; includes message construction, model response and structured parsing; excludes image preparation and saving",
            "grading_latency_ms": "per post-extraction LLM grading invocation attempt; excludes extraction, image preparation and saving",
            "revalidation_latency_ms": "per local stored-response parsing, normalization and validation; excludes historical model calls and saving",
        }
        if ocr_enabled:
            scopes.update(image_prepare_latency_ms="per ready-image local read, SHA and decode verification; excludes cache, OCR service and base64 encoding", extraction_latency_ms="per OCR-text field extraction invocation, including message construction and parsing; excludes image checks, OCR and grading", ocr_latency_ms="per new single-request OCR function invocation, including its repeated input verification, upload and response parsing; no retries", ocr_cache_latency_ms="per ready-image cache lookup plus successful-response cache write; excludes OCR request and local image checks", region_parse_latency_ms="per local layout-region parsing attempt; excludes OCR service and field extraction")  # 各阶段范围不重复声称为端到端延迟。
        latency = {
            field: {"count": len(values), "mean": mean(values) if values else None, "median": median(values) if values else None, "scope": scopes[field]}
            for field, values in measured.items()
        }
        summary = {
            "metrics": metrics,
            "generation": generation,
            "input_processing": {
                "source_unreadable_count": sum(record["input_status"] == "source_image_unreadable" for record in saved),
                "image_prepare_error_count": image_errors,
            },
            "latency": latency,
            "per_report": eval_df.to_dict(orient="records"),
        }
        summary["normalization"] = {  # 格式层的变动单列，不能称为医学判断提升。
            "policies": dict(Counter(item["policy"] for item in normalization_results)),
            "applied_report_count": sum(item["applied"] for item in normalization_results),
            "applied_event_count": sum(len(item["proposed_changes"]) for item in normalization_results if item["applied"]),
            "rejected_candidate_report_count": sum(bool(item["proposed_changes"]) and not item["applied"] for item in normalization_results),
        }
        if ocr_enabled:
            results = [record["ocr_result"] for record in ocr_attempts if record["ocr_result"] is not None]  # HTTP异常可能没有JSON响应。
            usages = [result["reported_usage"] for result in results if result.get("reported_usage") is not None]
            summary["ocr"] = {
                "report_count": len(saved),
                "request_count": len(ocr_attempts),
                "cache_hit_count": sum(record["ocr_cache_hit"] for record in saved),
                "request_ok_count": sum(result["status"] == "ok" for result in results),
                "request_error_count": len(ocr_attempts) - sum(result["status"] == "ok" for result in results),
                "reported_page_count": sum(result["page_count"] or 0 for result in results),
                "successful_response_page_count": sum(result["page_count"] for result in results if result["status"] == "ok"),
                "reference_usage_known_count": len(usages),
                "reference_usage_unknown_count": len(ocr_attempts) - len(usages),
                "known_reference_token_totals": {field: sum(usage[field] for usage in usages) if usages or not ocr_attempts else None for field in token_fields},
                "cache_write_error_count": sum(record["ocr_cache_error"] is not None for record in saved),
                "ready_reports_without_extraction_call": sum(record["input_status"] == "ready" and not record["model_called"] for record in saved),
                "failure_stages": dict(Counter(record["failure_stage"] for record in saved if record["failure_stage"] is not None)),
                "region_status_counts": dict(Counter(record["region_status"] for record in saved if record["region_status"] is not None)),
                "region_count": sum(len(record["regions"] or []) for record in saved),
                "spatial_granularity": "layout_block; no field/cell localization accuracy claim",
                "usage_scope": "Only new OCR request attempts; cached pages and reference tokens excluded. OCR reference tokens are not LLM billed tokens; returned page counts do not establish an account invoice.",
            }  # 一次预检的历史费用不会再次进入完整实验合计。
        if config.get("revalidation", {}).get("enabled"):
            summary["revalidation"] = {  # 记录派生结果，不覆盖来源运行的失败数量。
                "report_count": len(saved),
                "processed_count": len(revalidated_results),
                "ok_count": sum(result["status"] == "ok" for _, result in revalidated_results),
                "error_count": sum(result["status"] == "error" for _, result in revalidated_results),
                "recovered_error_count": sum(before == "error" and result["status"] == "ok" for before, result in revalidated_results),
                "new_error_count": sum(before == "ok" and result["status"] == "error" for before, result in revalidated_results),
                "new_model_call_count": 0,
            }
        if author_score_fn is not None:
            author_eval_df, author_metrics = author_score_fn(saved)
            summary["author_protocol_metrics"] = author_metrics
            summary["author_protocol_per_report"] = author_eval_df.to_dict(orient="records")
        return summary

    return _save_streamed_results(records, summarize_fn=summarize, config=config, run_name=run_name, result_dir=result_dir)


def save_answer_review_results(records, *, config, run_name, result_dir):  # 保存批量回答审查，不对原答案重新评分。
    from math import isfinite  # 拒绝无法解释的耗时数值。
    from numbers import Real  # 接受实数耗时，不把布尔值当时间。
    from statistics import mean, median  # 汇总实际执行的审查耗时。
    def summarize(saved):  # 只统计已经保存的逐题审查记录。
        skipped, attempted, call_results, measured_latencies = [], [], [], []  # 分开题目、真实审查轮次与计时。
        for record in saved:  # 检查已经写入的完整轨迹，不删失败题或失败轮。
            if type(record) is not dict: raise TypeError("review record must be a dictionary")  # 每题输出采用字典。
            count, budget, history = record["attempts"], record["max_attempts"], record["review_history"]  # 缺少字段保留原生KeyError。
            if type(count) is not int or type(budget) is not int: raise TypeError("review attempt counts must be integers")  # 计数不接受布尔值。
            if count < 0 or budget < 1 or count > budget: raise ValueError("invalid review attempt counts")  # 区分合法类型与非法预算值。
            if type(history) is not list: raise TypeError("review_history must be a list")  # 历史必须保留为列表。
            if len(history) != count: raise ValueError("review history length differs from attempts")  # 不允许次数与已保存调用脱节。
            if record["skip_reason"] is not None:  # 原回答失败的题没有执行图。
                if count != 0 or record["result"] is not None or record["review_latency_ms"] is not None: raise ValueError("skipped review must have no attempts, result or latency")  # 跳过不伪造调用或成本。
                skipped.append(record)  # 仍保留在输入题数中。
                continue  # 跳过题不纳入用量未知的分母。
            if count == 0: raise ValueError("reviewed record must contain an attempt")  # 已审查题至少有一轮真实调用。
            if type(record["result"]) is not dict: raise TypeError("final review result must be a dictionary")  # 最终结果沿用外层result协议。
            measured_latencies.append(record["review_latency_ms"])  # 记录整次图执行耗时，随后统一检查。
            for index, item in enumerate(history, start=1):  # 逐轮核对轨迹，不只查看最后一轮。
                if type(item) is not dict: raise TypeError("review history item must be a dictionary")  # 每轮保存独立字典。
                if type(item["attempt"]) is not int: raise TypeError("review attempt index must be an integer")  # 轮次序号使用整数。
                if item["attempt"] != index: raise ValueError("review history attempt sequence is invalid")  # 保留从一开始的完整顺序。
                feedback = item["feedback"]  # 反馈字段属于可回查轨迹，即使首轮为None也应保留。
                if feedback is not None and type(feedback) is not dict: raise TypeError("review feedback must be a dictionary or None")  # 不在保存层重新解释反馈内容。
                result = item["review_result"]  # 按节点历史中的字段获取这一轮完整返回。
                if type(result) is not dict: raise TypeError("attempt result must be a dictionary")  # 接口失败也应有结构化错误记录。
                if result["status"] not in ("ok", "error"): raise ValueError("invalid answer review status")  # 不默默丢弃无法解释的调用状态。
                measured_latencies.append(item["review_latency_ms"])  # 逐轮计时与外层总计时各自保留。
                call_results.append(result)  # 失败轮也参加真实调用数及已知用量求和。
            if history[-1]["review_result"] != record["result"]: raise ValueError("final review result differs from last attempt")  # 不将汇总用量冒充最后一次原响应。
            attempted.append(record)  # 最终题级统计仍只计算该题一次。
        for elapsed in measured_latencies:  # 仅验证测量格式，不重算或覆盖原值。
            if isinstance(elapsed, bool) or not isinstance(elapsed, Real): raise TypeError("review latency must be a real number")  # 未执行的跳过题已在前面排除。
            if not isfinite(elapsed) or elapsed < 0: raise ValueError("review latency must be finite and nonnegative")  # 非法测量不能进入均值。
        usable = [record["result"]["review"] for record in attempted if record["result"]["status"] == "ok"]  # 只有校验通过的审查参与诊断分布统计。
        ok_count = len(usable)  # 表示审查输出可用，不表示医学判断正确。
        error_count = len(attempted) - ok_count  # 接口、解析和引用错误均保留。
        review = {  # 汇总输入、跳过和可用审查的诊断分布。
            "query_count": len(saved),  # 包括原回答失败的跳过题。
            "reviewed_count": len(attempted),  # 实际执行审查的题数。
            "skipped_count": len(skipped),  # 没有调用审查的题数。
            "ok_count": ok_count,  # 格式和引用校验通过数。
            "error_count": error_count,  # 审查调用或输出校验失败数。
            "answer_reason_consistency": {"consistent": sum(item["answer_reason_consistent"] is True for item in usable), "inconsistent": sum(item["answer_reason_consistent"] is False for item in usable), "uncertain": sum(item["answer_reason_consistent"] is None for item in usable)},  # 三类诊断均保留，False不是调用失败。
            "evidence_support": {value: sum(item["evidence_support"] == value for item in usable) for value in ("supported", "partial", "unsupported", "conflicting", "uncertain")},  # 这是模型判断分布，不是医学支持率真值。
            "quote_count": sum(len(item["evidence_quotes"]) for item in usable),  # 统计已通过单题定位校验的引用条数。
        }  # 不输出准确率或修改原基线分数。
        generation = {  # 单独记录真正执行过的审查调用。
            "query_count": len(attempted),  # 实际进入审查图的题数。
            **_summarize_model_calls(call_results, empty_token_total=None),  # 保留审查报告零调用时的历史空值。
            "count_scope": "query_count counts reviewed questions; call_count, ok_count and error_count count all review attempts.",  # 明确题级与调用级计数区别。
            "usage_scope": "Complete usage records across all review attempts, including failed attempts; excludes unknown or partial usage and skipped reviews.",  # 不漏掉第一轮失败成本。
        }  # 不推算接口未返回的token或费用。
        values = [float(record["review_latency_ms"]) for record in attempted if record["review_latency_ms"] is not None]  # 只汇总执行过的审查耗时。
        latency = {"review_latency_ms": {"count": len(values), "mean": mean(values) if values else None, "median": median(values) if values else None, "scope": "graph.invoke wall time per reviewed question, including all attempts and graph overhead; excludes graph construction and saving"}}  # 外层是题级总耗时，逐轮耗时留在history。
        return {"review": review, "generation": generation, "latency": latency}  # 不调用答案评分或读取gold。
    return _save_streamed_results(records, summarize_fn=summarize, config=config, run_name=run_name, result_dir=result_dir)  # 共用逐题写入、防覆盖及中断保存。


def save_answer_revision_results(records, *, score_fn, config, run_name, result_dir):  # 保存修订轨迹，并复用调用方评分及原流式落盘底座。
    from collections import Counter  # 统计最终停止原因，不重新决定答案采用策略。
    from math import isfinite  # 拒绝无穷或非数耗时。
    from numbers import Real  # 验证实际测量值，排除布尔值。
    from statistics import mean, median  # 分别汇总图、生成和审查耗时。
    if not callable(score_fn): raise TypeError("score_fn must be callable")  # 沿用原QA保存接口的评分回调约定。
    def summarize(saved):  # 所有逐题记录写入之后才评分及汇总。
        if not saved: raise ValueError("revision records are empty")  # 零题不能生成有效评测摘要。
        originals, generation_results, review_results, query_ids = [], [], [], []  # 分开历史原答案、新生成和新审查。
        elapsed_values = {"revision_latency_ms": [], "qa_latency_ms": [], "review_latency_ms": []}  # 三种耗时各自保留测量范围。
        for record in saved:  # 验证已保存的输出结构，保留原答案选择结果。
            if type(record) is not dict: raise TypeError("revision record must be a dictionary")  # 每题输出使用字典。
            query_id = record["query_id"]  # 题号只用于评分和关联，不送入模型。
            if type(query_id) is not str: raise TypeError("query_id must be a string")  # 保留原题号类型。
            if not query_id.strip(): raise ValueError("query_id is blank")  # 空题号无法可靠比较前后结果。
            query_ids.append(query_id)  # 保留已保存记录顺序。
            original, final = record["original_result"], record["result"]  # 取两个完整QA包，而不是当前候选answer。
            if type(original) is not dict or type(final) is not dict: raise TypeError("original and final results must be dictionaries")  # 错误QA也应有完整结果包。
            if type(original["status"]) is not str or type(final["status"]) is not str: raise TypeError("original and final QA statuses must be strings")  # 类型错误不转换为取值错误。
            if original["status"] not in ("ok", "error") or final["status"] not in ("ok", "error"): raise ValueError("invalid original or final QA status")  # 失败题仍计入评分分母。
            if final["original_query"] != original["original_query"]: raise ValueError("final result belongs to a different query")  # 不允许跨题结果混入评分。
            reason = record["stop_reason"]  # 原样记录核心选择节点给出的原因。
            if type(reason) is not str: raise TypeError("stop_reason must be a string")  # 不替核心编造停止原因。
            if not reason.strip(): raise ValueError("stop_reason is blank")  # 每题完成后必须能解释结束原因。
            count, budget, review_budget = record["revisions"], record["max_revisions"], record["max_review_attempts"]  # 两层预算分别验证。
            if any(type(value) is not int for value in (count, budget, review_budget)): raise TypeError("revision and review counts must be integers")  # 布尔值不作为次数。
            if count < 0 or budget < 1 or count > budget or review_budget < 1: raise ValueError("invalid revision or review counts")  # 不允许轨迹超出声明预算。
            history = record["revision_history"]  # 新增成本只从实际生成历史出发。
            if type(history) is not list: raise TypeError("revision_history must be a list")  # 不把单条字典当完整历史。
            if len(history) != count: raise ValueError("revision history length differs from revisions")  # 每次生成对应一条记录。
            elapsed = record["revision_latency_ms"]  # 整题图调用耗时，包含零模型调用的路由时间。
            if original["status"] == "error":  # 原QA失败题保留结果，但没有执行修订图。
                if count != 0 or elapsed is not None or final != original: raise ValueError("failed original must be retained without revision attempts or latency")  # 跳过不伪造成功、调用或耗时。
            else:  # 原QA成功题都执行了图，即使最终没有触发生成。
                if elapsed is None: raise ValueError("graph latency is required for usable original answers")  # 不把未测量的耗时当作零。
                elapsed_values["revision_latency_ms"].append(elapsed)  # 之后统一检查数值格式。
            if count == 0:  # 无新生成时不能出现无来源候选。
                if record["revision_result"] is not None or final != original: raise ValueError("unrevised record must retain original without candidate")  # 保持轨迹身份一致。
            for index, item in enumerate(history, start=1):  # 遍历所有生成轮次，不只统计最后一轮。
                if type(item) is not dict: raise TypeError("revision history item must be a dictionary")  # 每轮应有独立生成记录。
                if type(item["revision"]) is not int: raise TypeError("revision index must be an integer")  # 轮次不接受布尔值。
                if item["revision"] != index: raise ValueError("revision history sequence is invalid")  # 轨迹按一开始连续编号。
                generated = item["result"]  # 本次生成结果可能是API或解析失败。
                if type(generated) is not dict: raise TypeError("generation result must be a dictionary")  # 所有调用均应保留完整结果包。
                if type(generated["status"]) is not str: raise TypeError("generation status must be a string")  # 原始状态类型单独检查。
                if generated["status"] not in ("ok", "error"): raise ValueError("invalid generation status")  # 不静默漏掉失败成本。
                generation_results.append(generated)  # 只统计这一份本次生成结果。
                elapsed_values["qa_latency_ms"].append(item["qa_latency_ms"])  # 生成耗时来自原节点实测。
                run = item["review_run"]  # 生成失败时没有候选复审。
                if run is None:  # 无复审记录时本轮应是生成失败。
                    if generated["status"] == "ok": raise ValueError("successful candidate is missing its review run")  # 不把未完成轨迹当成完成评测。
                    continue  # 未执行的审查不记未知用量或零用量调用。
                if type(run) is not dict: raise TypeError("review_run must be a dictionary or None")  # 保留原四字段审查包。
                if generated["status"] != "ok": raise ValueError("failed generation must not have candidate reviews")  # 不接受与流程不符的审查来源。
                attempts, max_attempts, audit_history = run["attempts"], run["max_attempts"], run["review_history"]  # 子图次数独立于生成次数。
                if type(attempts) is not int or type(max_attempts) is not int: raise TypeError("review attempt counts must be integers")  # 不自动转换审查计数。
                if attempts < 1 or attempts > max_attempts or max_attempts != review_budget: raise ValueError("invalid candidate review budget or attempts")  # 轨迹采用实际公开预算。
                if type(audit_history) is not list: raise TypeError("review_history must be a list")  # 审查逐轮列表不能丢失。
                if len(audit_history) != attempts: raise ValueError("review history length differs from attempts")  # 每次审查对应一条记录。
                for attempt_index, attempt in enumerate(audit_history, start=1):  # 包括后来修正成功题中的首次失败审查。
                    if type(attempt) is not dict: raise TypeError("review history item must be a dictionary")  # 每轮审查保留独立字典。
                    if type(attempt["attempt"]) is not int: raise TypeError("review attempt index must be an integer")  # 轮次类型错误保留TypeError。
                    if attempt["attempt"] != attempt_index: raise ValueError("review history sequence is invalid")  # 连续顺序与计数对应。
                    reviewed = attempt["review_result"]  # 不使用重复保存的末轮结果计算成本。
                    if type(reviewed) is not dict: raise TypeError("review attempt result must be a dictionary")  # 接口失败也需要完整错误包。
                    if type(reviewed["status"]) is not str: raise TypeError("review attempt status must be a string")  # 不将类型错误伪装成未知状态。
                    if reviewed["status"] not in ("ok", "error"): raise ValueError("invalid review attempt status")  # 失败审查同样计入实际调用数。
                    review_results.append(reviewed)  # 每次审查只统计一次。
                    elapsed_values["review_latency_ms"].append(attempt["review_latency_ms"])  # 每次审查耗时与图总耗时分别保留。
                if run["review_result"] != audit_history[-1]["review_result"]: raise ValueError("final candidate review differs from its last attempt")  # 汇总末轮引用不能脱离原轨迹。
            if history:  # 有生成时外层候选应对应最后一次完整结果。
                if record["revision_result"] != history[-1]["result"]: raise ValueError("candidate differs from last generation result")  # 不混入其他轮候选。
                if final not in (original, record["revision_result"]): raise ValueError("final result has no original or candidate source")  # 不拼造新的QA响应包。
                if history[-1]["review_run"] is not None and record["review_result"] != history[-1]["review_run"]["review_result"]: raise ValueError("current review differs from candidate history")  # 当前审查与最后候选对应。
            originals.append({"query_id": query_id, "task": record["task"], "result": original})  # 给同一个评分回调提供原基线预测。
        if len(query_ids) != len(set(query_ids)): raise ValueError("duplicate revision query_id")  # 不能重复题目后再声称是完整评测。
        for values in elapsed_values.values():  # 验证三种计时，原失败题的None已排除。
            for elapsed in values:  # 每次实测值都保留原含义。
                if isinstance(elapsed, bool) or not isinstance(elapsed, Real): raise TypeError("latency must be a real number")  # 不把布尔值当毫秒。
                if not isfinite(elapsed) or elapsed < 0: raise ValueError("latency must be finite and nonnegative")  # 非法时间不能参与平均。
        original_eval, original_metrics = score_fn(originals)  # 用既有评分计算同一题集的原答案指标。
        final_eval, metrics = score_fn(saved)  # 评分读取外层result，候选是否采用已由核心决定。
        if set(original_eval["query_id"]) != set(query_ids) or set(final_eval["query_id"]) != set(query_ids): raise ValueError("score rows differ from saved query ids")  # 回调评分必须覆盖同一题集。
        original_scores = original_eval.set_index("query_id", verify_integrity=True).loc[query_ids]  # 按题号关联，不假定评分表行序。
        final_scores = final_eval.set_index("query_id", verify_integrity=True).loc[query_ids]  # 与原评分使用相同顺序。
        comparison = {  # 只比较评分结果，不用gold重新选择答案。
            "wrong_to_right": int(((original_scores["correct"] == 0) & (final_scores["correct"] == 1)).sum()),  # 原错新对题数。
            "right_to_wrong": int(((original_scores["correct"] == 1) & (final_scores["correct"] == 0)).sum()),  # 原对新错题数同样报告。
            "answer_choice_changed_count": sum(row["original_result"]["status"] == "ok" and row["result"]["status"] == "ok" and row["original_result"]["answer"]["answer_choice"] != row["result"]["answer"]["answer_choice"] for row in saved),  # 仅统计最终采用结果的选项变化。
            "reason_changed_without_choice_count": sum(row["original_result"]["status"] == "ok" and row["result"]["status"] == "ok" and row["original_result"]["answer"]["answer_choice"] == row["result"]["answer"]["answer_choice"] and row["original_result"]["answer"]["reason"] != row["result"]["answer"]["reason"] for row in saved),  # 选项相同但理由有变化的题数。
        }  # 被拒候选的变化仍可从逐题历史查看。
        accepted_count = sum(row["stop_reason"] == "revision_accepted" for row in saved)  # 采用不表示回答正确。
        triggered_count = sum(row["revisions"] > 0 for row in saved)  # 实际发生至少一次新生成的题数。
        revision = {"query_count": len(saved), "original_error_count": sum(row["original_result"]["status"] == "error" for row in saved), "triggered_count": triggered_count, "not_revised_count": len(saved) - triggered_count, "accepted_count": accepted_count, "retained_original_count": len(saved) - accepted_count, "stop_reasons": dict(Counter(row["stop_reason"] for row in saved)), "count_scope": "accepted_count counts candidate selections, not correct answers"}  # 题级采用和模型调用分开统计。
        call_results = generation_results + review_results  # 只包含新生成与新审查，不包含历史原调用。
        generation = {  # 历史原答案和最终结果副本不计为新调用。
            "query_count": triggered_count,  # 实际触发修订的题数。
            **_summarize_model_calls(call_results, empty_token_total=None),  # 沿用旧修订报告的零调用空值。
            "answer_generation_call_count": len(generation_results),  # 真实新生成次数。
            "review_call_count": len(review_results),  # 包括失败和修正轮。
            "usage_scope": "New generation and all candidate review attempts only; includes known usage of failed attempts; excludes historical results, final-result copies and unknown usage",  # 保持原计数范围。
        }
        scopes = {"revision_latency_ms": "graph.invoke wall time per usable-original question, including zero-call routing; excludes graph construction and saving", "qa_latency_ms": "per new answer-generation attempt", "review_latency_ms": "per new candidate-review attempt"}  # 明确区分总图和单次模型调用耗时。
        latency = {field: {"count": len(values), "mean": mean(values) if values else None, "median": median(values) if values else None, "scope": scopes[field]} for field, values in elapsed_values.items()}  # 未执行阶段不伪造零耗时。
        return {"original_metrics": original_metrics, "metrics": metrics, "comparison": comparison, "revision": revision, "generation": generation, "latency": latency, "per_query": final_eval.to_dict(orient="records")}  # 原始轨迹仍完整保存在JSONL。
    return _save_streamed_results(records, summarize_fn=summarize, config=config, run_name=run_name, result_dir=result_dir)  # 复用防覆盖、逐题flush及失败保留原异常。


# 按实际检索方法验证运行元数据，同时兼容旧的顶层配置。
def _validate_method_metadata(config, method):
    # 单路方法的模型或实现信息属于该方法自己的配置。
    metadata_keys = {"model_name", "device", "query_prefix"}
    # 只有出现检索子配置才将RRF识别为新的分组布局。
    grouped_rrf = method == "rrf" and any(name in config for name in ("dense", "bm25"))
    # 组合方法分别记录两路信息，不要求虚构一个全局模型名。
    if method == 'frozen_rerank':
        # 候选来源与本轮模型分别保留，不能冒写成一次新的Dense实验。
        sections = [('config.candidate_source', config.get('candidate_source'), {'source_run_name', 'candidate_k', 'query_count', 'frozen_receipt', 'source_files', 'input_sha256'}), ('config.rerank', config.get('rerank'), {'model_name', 'revision', 'device', 'max_length', 'batch_size', 'score_type', 'actual_device', 'actual_weight_dtype', 'actual_max_length'})]
    # 组合方法分别核对两路检索参数。
    elif grouped_rrf:
        # 每一项包含报错路径、实际配置以及该层必须具有的字段。
        sections = [("config.dense", config.get("dense"), metadata_keys), ("config.bm25", config.get("bm25"), metadata_keys), ("config.rrf", config.get("rrf"), {"candidate_k", "rrf_constant"})]
    # 单路方法优先使用自己的分组配置。
    elif method in ("dense", "bm25") and method in config:
        # 新布局中不要求把同样字段再复制到顶层。
        sections = [(f"config.{method}", config[method], metadata_keys)]
    # 以前的平铺配置继续按原有字段验证。
    else:
        # 只兼容读取，不把旧配置重写为新布局。
        sections = [("config", config, metadata_keys)]
    # 分别验证实际使用的配置层。
    for label, section, required_keys in sections:
        # 无效或缺失子配置应给出具体路径。
        if not isinstance(section, dict):
            # 避免后续以含糊的属性错误掩盖配置问题。
            raise ValueError(f"{label} 必须为字典")
        # 只检查这一层需要的元数据，不扁平化或修改输入。
        missing = required_keys - section.keys()
        # 缺失时保留实际字段路径，便于定位。
        if missing:
            # 清楚说明是哪个方法配置缺少哪些字段。
            raise ValueError(f"{label} 缺少字段：{sorted(missing)}")
    # 新RRF配置还需要保证候选数和常量是有效记录。
    if grouped_rrf:
        # 两个参数与查询编排中使用的名称一致。
        for name in ("candidate_k", "rrf_constant"):
            # 读取实际参数，但不改写其值。
            value = config["rrf"][name]
            # 与查询函数约定相同，排除布尔值和非正整数。
            if type(value) is not int or value <= 0:
                # 明确指出无效参数属于RRF配置层。
                raise ValueError(f"config.rrf.{name} 必须为正整数")


# 验证逐题检索结果，并保存原始记录及带输入指纹的摘要。
def save_retrieval_results(result_df, config, *, run_name=None, result_dir="results"):
    # 下面的文档字符串说明本模块、类或函数的用途和适用边界。
    """Export an existing result table and actual configuration.

    Shared evidence_path, cases_path and query_template stay at the top level.
    New configurations keep model_name, device and query_prefix inside dense
    or bm25. RRF keeps both method sections plus candidate_k/rrf_constant in
    rrf. Legacy flat metadata remains accepted; the original layout is saved
    unchanged. Add actual encoding parameters as needed.
    Metric columns must be computed by the learner before calling this function.
    CT retrieval timing uses retrieve_latency_ms, matching the evaluator output.
    Additional review fields are preserved without being folded into retrieval timing.
    retrieval_method defaults to dense for existing callers. When run_name is
    omitted, output names use <corpus_name>_<retrieval_method>_dev, with
    corpus_name defaulting to ct_v2 for compatibility with saved callers.
    """
    # 设置required：集合。
    required = {"case_id", "split", "group", "report", "question", "gold_evidence_ids",
                # 继续声明 save_retrieval_results 的输入参数或返回类型约定。
                "gold_evidence_groups", "retrieved_ids", "scores", "retrieve_latency_ms"}
    # 设置metrics：按遍历顺序筛选并整理 ('canonical_recall', 'group_recall') 中的数据。
    metrics = [f"{name}_at_{k}" for name in ("canonical_recall", "group_recall") for k in (1, 3, 5)]
    # 设置missing：required.union(metrics) - set(result_df.columns)。
    missing = required.union(metrics) - set(result_df.columns)
    # 当 missing 成立时，执行下面的分支。
    if missing:
        # 抛出 ValueError 并停止当前操作。
        raise ValueError(f"结果表缺少字段：{sorted(missing)}")
    # 评估结果和评估耗时应当成对出现，纯检索结果无需提供它们。
    review_columns = {"evidence_review", "review_latency_ms"}
    # 只在已出现评估字段时检查同阶段信息是否完整。
    if review_columns.intersection(result_df.columns) and not review_columns.issubset(result_df.columns):
        # 缺少任一字段时无法完整记录评估阶段。
        raise ValueError("评估结果需要同时提供evidence_review和review_latency_ms")
    # 设置config_keys：集合。
    config_keys = {"evidence_path", "cases_path", "query_template"}
    # 当 config_keys - config.keys() 成立时，执行下面的分支。
    if config_keys - config.keys():
        # 抛出 ValueError 并停止当前操作。
        raise ValueError(f"配置缺少字段：{sorted(config_keys - config.keys())}")
    # 设置method：按键读取字段，缺失时使用指定默认值或 None。
    method = config.get("retrieval_method", "dense")
    # 当 method not in ('dense', 'bm25', 'rrf') 成立时，执行下面的分支。
    if method not in ("dense", "bm25", "rrf"):
        # 抛出 ValueError 并停止当前操作：retrieval_method 应为 dense、bm25 或 rrf。
        raise ValueError("retrieval_method 应为 dense、bm25 或 rrf")
    # 模型和设备元数据从当前方法层验证，旧平铺配置仍可使用。
    _validate_method_metadata(config, method)
    # 设置corpus_name：按键读取字段，缺失时使用指定默认值或 None。
    corpus_name = config.get("corpus_name", "ct_v2")
    # 当 not isinstance(corpus_name, str) or not corpus_name or Path(corpus_name).name != corpus_name 成立时，执行下面的分支。
    if not isinstance(corpus_name, str) or not corpus_name or Path(corpus_name).name != corpus_name:
        # 抛出 ValueError 并停止当前操作：corpus_name 应为非空的文件名前缀。
        raise ValueError("corpus_name 应为非空的文件名前缀")
    # 当 run_name is None 成立时，执行下面的分支。
    if run_name is None:
        # 设置run_name：f'{corpus_name}_{method}_dev'。
        run_name = f"{corpus_name}_{method}_dev"
    # 当 result_df.empty or not result_df['split'].eq('dev').all() or (not result_df['case_id'].is_unique) 成立时，执行下面的分支。
    if result_df.empty or not result_df["split"].eq("dev").all() or not result_df["case_id"].is_unique:
        # 抛出 ValueError 并停止当前操作：当前导出应为非空、ID 唯一的开发集结果。
        raise ValueError("当前导出应为非空、ID 唯一的开发集结果")
    # 设置(evidence_path, cases_path)：元组。
    evidence_path, cases_path = Path(config["evidence_path"]), Path(config["cases_path"])
    # Only IDs are needed here. Do not load the entire expanded corpus a second
    # time beside the learner's already-built index and evidence table.
    # 设置evidence_ids：创建集合，去掉重复元素。
    evidence_ids = set()
    # 设置evidence_count：常量 0。
    evidence_count = 0
    # 进入受管理的上下文：按指定读写模式打开文件，并在 with 退出时关闭句柄。
    with evidence_path.open(encoding="utf-8") as stream:
        # 按顺序遍历stream，本轮元素记作 line。
        for line in stream:
            # 当 line.strip() 成立时，执行下面的分支。
            if line.strip():
                # 设置当前记录：解析 JSON 文本或字节，恢复为 Python 对象。
                record = json.loads(line)
                # 当 record['id'] in evidence_ids 成立时，执行下面的分支。
                if record["id"] in evidence_ids:
                    # 抛出 ValueError 并停止当前操作：证据 ID 不唯一。
                    raise ValueError("证据 ID 不唯一")
                # 将 HTML 节点保存为带章节、锚点和原元素位置的正文块。
                evidence_ids.add(record["id"])
                # 更新evidence_count，累计本轮处理量或内容。
                evidence_count += 1
    # 设置cases_df：调用 pd.read_json，取得该步骤的处理结果。
    cases_df = pd.read_json(cases_path, lines=True)
    # 当 set(result_df['case_id']) != set(cases_df['id']) 成立时，执行下面的分支。
    if set(result_df["case_id"]) != set(cases_df["id"]):
        # 抛出 ValueError 并停止当前操作：结果题目与所声明的开发题文件不一致。
        raise ValueError("结果题目与所声明的开发题文件不一致")
    # 按顺序遍历zip(result_df['retrieved_ids'], result_df['scores'])，本轮元素记作 (ids, scores)。
    for ids, scores in zip(result_df["retrieved_ids"], result_df["scores"]):
        # 当 len(ids) != 5 or len(scores) != 5 or len(set(ids)) != 5 or (not set(ids) <= evidence_ids) 成立时，执行下面的分支。
        if len(ids) != 5 or len(scores) != 5 or len(set(ids)) != 5 or not set(ids) <= evidence_ids:
            # 抛出 ValueError 并停止当前操作：每题必须包含来自当前证据表的 5 个不同 ID 及对应得分。
            raise ValueError("每题必须包含来自当前证据表的 5 个不同 ID 及对应得分")
        # 当 any((float(scores[i]) < float(scores[i + 1]) for i in range(4))) 成立时，执行下面的分支。
        if any(float(scores[i]) < float(scores[i + 1]) for i in range(4)):
            # 抛出 ValueError 并停止当前操作：检索得分应按降序保存。
            raise ValueError("检索得分应按降序保存")
    # 当 not result_df[metrics].ge(0).all().all() or not result_df[metrics].le(1).all().all() 成立时，执行下面的分支。
    if not result_df[metrics].ge(0).all().all() or not result_df[metrics].le(1).all().all():
        # 抛出 ValueError 并停止当前操作：Recall 应为 0 到 1 之间的有效数值。
        raise ValueError("Recall 应为 0 到 1 之间的有效数值")
    # 验证核心输出的检索阶段耗时，不将评估耗时混入其中。
    if not result_df["retrieve_latency_ms"].ge(0).all():
        # 抛出 ValueError 并停止当前操作：检索耗时必须是非负数。
        raise ValueError("检索耗时必须是非负数")
    # 当 Path(run_name).name != run_name or not run_name 成立时，执行下面的分支。
    if Path(run_name).name != run_name or not run_name:
        # 抛出 ValueError 并停止当前操作：run_name 只接受文件名前缀。
        raise ValueError("run_name 只接受文件名前缀")
    # 设置output：创建文件路径对象，便于跨目录组合与读写。
    output = Path(result_dir)
    # 创建输出目录，按参数允许补建父目录或复用已有目录。
    output.mkdir(parents=True, exist_ok=True)
    # 设置(rows_path, summary_path)：元组。
    rows_path, summary_path = output / f"{run_name}_results.jsonl", output / f"{run_name}_summary.json"
    # 保存层也保护原件，入口仍须在模型调用前提前检查同样两个路径。
    for path in (rows_path, summary_path):
        # 任一输出已存在时，不覆盖或只更新另一半。
        if path.exists():
            # 保留原有文件并提示调用方使用新的运行编号。
            raise FileExistsError(path)
    # 设置exported：调用 result_df.copy，取得该步骤的处理结果。
    exported = result_df.copy()
    # 设置exported['scores']：取得并发任务返回的处理结果。
    exported["scores"] = exported["scores"].map(lambda values: [float(value) for value in values])
    # 设置summary：字典，保存stage、实际检索方法、config、evidence_count、题目总数等信息。
    summary = {
        # 写入字段 stage（本份结果所属的数据版本与检索阶段）；字段 retrieval_method（实际检索方法）；字段 config（本次执行实际使用的参数字典）。
        "stage": f"{'CT-v2' if corpus_name == 'ct_v2' else corpus_name}-{method}-baseline", "retrieval_method": method, "config": config,
        # 写入字段 evidence_count（本次运行实际使用的证据条数）；字段 case_count（题目总数）；字段 split（开发集或留出集的固定划分）。
        "evidence_count": evidence_count, "case_count": len(exported), "split": "dev",
        # 写入字段 input_sha256（用于复现实验的输入文件指纹）。
        "input_sha256": {str(path): _sha256_file(path) for path in (evidence_path, cases_path)},
        # 保存传入的指标汇总。
        "metrics": exported[metrics].mean().to_dict(),
        # 按核心字段名汇总检索阶段耗时，评估阶段仍保留独立字段。
        "retrieve_latency_ms": {"mean": float(exported["retrieve_latency_ms"].mean()), "median": float(exported["retrieve_latency_ms"].median()),
                       # 写入字段 scope（本项统计或来源的适用范围）。
                       "scope": "retrieve only, including first query; excludes model loading, document encoding, index building, printing and metric calculation"},
        # 写入字段 annotation_note（标注仍需独立临床复核的说明）。
        "annotation_note": "AI initial labels, not independently clinician-reviewed",
        # 写入字段 provenance（这份结果由谁计算、辅助模块做了什么的说明）。
        "provenance": "learner-computed result table; helper only validates and saves",
    # 结束上方的字典或集合。
    }
    # 开启评估时，在同一份摘要中附加统计，不增加独立结果文件。
    if "evidence_review" in exported.columns:
        # 取出逐题完整评估记录，后续原样保留到JSONL。
        reviews = exported["evidence_review"].tolist()
        # 状态用于区分正常判断与评估失败，不把失败当作证据不足。
        if any(not isinstance(record, dict) or record.get("status") not in ("ok", "error") for record in reviews):
            # 无法识别的状态不能进入成功／失败统计。
            raise ValueError("evidence_review应包含ok或error状态")
        # 评估耗时单独检查，不影响检索阶段计时。
        if not exported["review_latency_ms"].ge(0).all():
            # 拒绝负数或缺失的耗时记录。
            raise ValueError("评估耗时必须是非负数")
        # 与已有改写记录一致，只汇总完整的实际用量。
        token_fields = ("input_tokens", "output_tokens", "total_tokens")
        # 成功与失败响应都可能已有可计费的用量信息。
        known_usage = []
        # 检查每题的原始SDK用量，不从模型解释中估计费用。
        for record in reviews:
            # 没有收到可用响应时，该值可以为None。
            usage = record.get("usage_metadata")
            # 三项用量均完整有效时才参与完整用量求和。
            if isinstance(usage, dict) and all(type(usage.get(key)) is int and usage[key] >= 0 for key in token_fields):
                # 解析失败但已取得用量的响应也会计入。
                known_usage.append(usage)
        # 这些数量是模型评估的状态统计，不代表医学准确率。
        summary["evidence_review"] = {
            "query_count": len(reviews),  # 全部参评题都计入总数。
            "ok_count": sum(record["status"] == "ok" for record in reviews),  # 成功完成评估的题数。
            "error_count": sum(record["status"] == "error" for record in reviews),  # 包含API和解析失败。
            "sufficient_count": sum(record["status"] == "ok" and isinstance(record.get("review"), dict) and record["review"].get("sufficient") is True for record in reviews),  # 模型自评充分的题数。
            "insufficient_count": sum(record["status"] == "ok" and isinstance(record.get("review"), dict) and record["review"].get("sufficient") is False for record in reviews),  # 正常判断不足的题数。
            "usage_known_count": len(known_usage),  # 可以完整统计用量的响应数。
            "usage_unknown_count": len(reviews) - len(known_usage),  # 未知用量不视为免费。
            "known_token_totals": {key: sum(usage[key] for usage in known_usage) if known_usage else None for key in token_fields},  # 全未知时保留None。
            "usage_scope": "Complete usage records only; includes errors with known usage; excludes unknown or partial usage.",  # 明示成本统计范围。
        }
        # 评估阶段耗时采用与逐题表一致的字段名。
        summary["review_latency_ms"] = {
            "mean": float(exported["review_latency_ms"].mean()),  # 只汇总评估回调的耗时。
            "median": float(exported["review_latency_ms"].median()),  # 保留中位数便于比较。
            "scope": "review_fn call only; excludes retrieval, model loading and metric computation",  # 不宣称端到端延迟。
        }
    # Validate JSON serializability before writing either artifact.
    # 设置summary_text：json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + '\n'。
    summary_text = json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    # 设置result_text：调用 exported.to_json，取得该步骤的处理结果。
    result_text = exported.to_json(orient="records", lines=True, force_ascii=False, double_precision=15)
    # 将给定文本写入指定文件。
    rows_path.write_text(result_text, encoding="utf-8")
    # 将给定文本写入指定文件。
    summary_path.write_text(summary_text, encoding="utf-8")
    # 设置loaded：调用 pd.read_json，取得该步骤的处理结果。
    loaded = pd.read_json(rows_path, lines=True)
    # 当 loaded['case_id'].tolist() != exported['case_id'].tolist() or loaded['retrieved_ids'].tolist() != export… 成立时，执行下面的分支。
    if loaded["case_id"].tolist() != exported["case_id"].tolist() or loaded["retrieved_ids"].tolist() != exported["retrieved_ids"].tolist():
        # 抛出 ValueError 并停止当前操作：结果保存后读回不一致。
        raise ValueError("结果保存后读回不一致")
    # 打印当前进度、输出文件位置或核验结果，方便观察执行状态。
    print("逐题结果：", rows_path.resolve())
    # 打印当前进度、输出文件位置或核验结果，方便观察执行状态。
    print("运行摘要：", summary_path.resolve())
    # 返回summary，结束本次函数调用。
    return summary


# 保存已经计算好的BEIR逐题结果和评分输入，不调用检索器或重新评分。
def save_beir_results(result_df, run, *, config, run_name, result_dir, source_inputs=None):
    # CSV仅用于读取当前划分的题号，避免把其他划分并入结果。
    import csv
    # 检查浮点数是否有限。
    from math import isfinite
    # 记录本次真正使用的评分包版本。
    from importlib.metadata import version
    # 配置只要求实际运行所需的共同信息，方法参数保留在各自子配置。
    required = {"dataset_name", "data_dir", "split", "retrieval_method", "ks"}
    # 缺少公共运行信息时不创建输出文件。
    if not isinstance(config, dict) or required - config.keys():
        # 给出稳定的配置错误。
        raise ValueError(f"config必须提供{sorted(required)}")
    # 原BEIR布局仍使用标准划分；原生数据布局由调用方提供已选划分身份。
    if config["retrieval_method"] not in {"dense", "bm25", "rrf", "frozen_rerank"} or (source_inputs is None and config["split"] not in {"train", "dev", "test"}):
        # 未知方法或划分不能被误标成有效运行。
        raise ValueError("未知retrieval_method或split")
    # 沿用原有方法层元数据检查，不要求移动到顶层。
    _validate_method_metadata(config, config["retrieval_method"])
    # 数据集身份用于摘要，不能留空。
    if not isinstance(config["dataset_name"], str) or not config["dataset_name"].strip():
        # 拒绝没有身份的结果。
        raise ValueError("dataset_name应为非空字符串")
    # 使用与检索评测函数一致的截断位置。
    ks = config["ks"]
    # 避免空、重复、布尔值或非正整数K。
    if not ks or any(type(k) is not int or k <= 0 for k in ks) or len(ks) != len(set(ks)):
        # 导出不能改变评测预算。
        raise ValueError("config.ks应为不重复的正整数序列")
    # 结果前缀限制为单个文件名。
    if not isinstance(run_name, str) or not run_name or Path(run_name).name != run_name:
        # 阻止结果写到指定目录以外。
        raise ValueError("run_name只能是非空文件名前缀")
    # 按实际K确定所有需要保存的指标。
    metrics = [f"{name}_at_{k}" for k in ks for name in ("ndcg", "recall")]
    # 查询、命中与耗时必须保留，便于逐题排错。
    columns = {"query_id", "query", "retrieved_ids", "scores", "latency_ms", *metrics}
    # 不接受空结果、重复题号或缺失字段。
    if columns - set(result_df.columns) or result_df.empty or not result_df["query_id"].is_unique:
        # 本阶段不允许静默丢题或合并重复题。
        raise ValueError("BEIR结果必须非空、题号唯一且字段完整")
    if source_inputs is None:  # 原有BEIR调用不需要新增参数，读取流程保持。
        data_dir = Path(config["data_dir"]).resolve()  # 确定原始BEIR文件目录。
        inputs = {"corpus": data_dir / "corpus.jsonl", "queries": data_dir / "queries.jsonl", "qrels": data_dir / "qrels" / f"{config['split']}.tsv"}  # 固定原有三个输入。
    else:  # 原生benchmark沿用实际文件，不为保存器制造BEIR副本。
        if type(source_inputs) is not dict: raise TypeError("source_inputs must be a dictionary")  # 原生来源使用明确的文件及ID集合。
        files = source_inputs["files"]  # 文件路径来自已经完成读取的适配层。
        if type(files) is not dict: raise TypeError("source input files must be a dictionary")  # 不隐式解释其他容器。
        if not files: raise ValueError("source input files are empty")  # 成绩必须有实际原件。
        inputs = {name: Path(path).resolve() for name, path in files.items()}  # 为所有实际原件保留完整指纹。
        if type(config["split"]) is not str: raise TypeError("split must be a string")  # 原生划分名称仍须可以明确记录。
        if not config["split"].strip(): raise ValueError("split is blank")  # 不能输出无身份的划分。
    # 在写结果前确认输入存在。
    for path in inputs.values():
        # 缺失文件保留明确的异常类型。
        if not path.is_file():
            # 不把缺文件当成一次成功评测。
            raise FileNotFoundError(path)
    if source_inputs is None:  # 保留原有标准文件的ID读取方式。
        with inputs["corpus"].open(encoding="utf-8") as stream:  # 语料身份来自原始_id字段。
            document_ids = {json.loads(line)["_id"] for line in stream if line.strip()}  # 不复制正文。
        with inputs["qrels"].open(encoding="utf-8", newline="") as stream:  # 只读取当前划分的题号。
            query_ids = {row["query-id"] for row in csv.DictReader(stream, delimiter="\t")}  # 不从结果反推应参评的题目。
    else:  # 原生读取器提供实际语料和完整所选划分的身份。
        for field in ("document_ids", "query_ids"):  # 正文与题目两个集合分别校验。
            values = source_inputs[field]  # 使用原生适配层已有ID，不重新解析第三方格式。
            if type(values) is not list: raise TypeError(f"{field} must be a list")  # 显式列表便于检查重复。
            if any(type(value) is not str for value in values): raise TypeError(f"{field} must contain strings")  # 不转换来源标识。
            if not values or any(not value.strip() for value in values): raise ValueError(f"{field} is empty or contains blank IDs")  # 空身份不能作为分母。
            if len(values) != len(set(values)): raise ValueError(f"duplicate IDs in {field}")  # 不用集合转换掩盖重复。
        document_ids = set(source_inputs["document_ids"])  # 后续命中验证继续共用原逻辑。
        query_ids = set(source_inputs["query_ids"])  # 原划分包含没有正例位置、但后续仍需问答评价的题目。
    # 保留原划分大小，显式子集不能冒写为完整划分。
    split_query_ids = query_ids
    # 只有调用方明确声明子集时才改变本次应覆盖的题号集合。
    if "query_subset_ids" in config:
        # 子集来自事先确定的问题身份，不从命中情况或指标反推。
        subset_ids = config["query_subset_ids"]
        # 要求可JSON记录的非空、唯一字符串列表，避免集合转换掩盖重复。
        if not isinstance(subset_ids, list) or not subset_ids or any(not isinstance(identifier, str) or not identifier for identifier in subset_ids) or len(subset_ids) != len(set(subset_ids)):
            # 错误属于子集声明的值，不修改或丢弃结果来补救。
            raise ValueError("query_subset_ids必须为非空且唯一的字符串列表")
        # 子集中的题必须属于所声明的原始划分。
        if not set(subset_ids) <= split_query_ids:
            # 拒绝跨划分或未知题号。
            raise ValueError("query_subset_ids包含不属于当前划分的题号")
        # 结果及run仍须完整覆盖明确声明的这一组题。
        query_ids = set(subset_ids)
    # 文件、逐题结果与评分输入必须覆盖同一组题。
    if not isinstance(run, dict) or set(result_df["query_id"]) != query_ids or set(run) != query_ids:
        # 避免删除空命中或只保存容易题而改变分母。
        raise ValueError("结果、run与所选qrels的查询ID不一致")
    # 转成独立行字典，保持原始查询次序。
    records = result_df.to_dict(orient="records")
    # 为标准JSON准备真实浮点检索分数。
    normalized_run = {}
    # 核对每条查询的命中表与run是否一致。
    for row in records:
        # 用查询身份报告具体哪一题失败。
        query_id, ids, scores = row["query_id"], row["retrieved_ids"], row["scores"]
        # 文档列表需要与分数逐项对应，允许空命中或少于K。
        if len(ids) != len(scores) or len(ids) > max(ks) or len(ids) != len(set(ids)) or not set(ids) <= document_ids:
            # 不补齐或删除不合法的命中。
            raise ValueError(f"query_id={query_id}:命中ID或数量不合法")
        # 保留检索分数的Python浮点表示。
        row["scores"] = [float(value) for value in scores]
        # 非有限分数不能进入JSON或评分复现文件。
        if not all(isfinite(value) for value in row["scores"]):
            # 报告当前题号。
            raise ValueError(f"query_id={query_id}:分数必须有限")
        # 用已有逐题命中构造期望评分输入。
        expected = dict(zip(ids, row["scores"]))
        # 不允许逐题结果和评分输入保存不同文档或分数。
        if expected != run[query_id]:
            # 拒绝矛盾的实验产物。
            raise ValueError(f"query_id={query_id}:run与逐题结果不一致")
        # 保留空命中查询键。
        normalized_run[query_id] = expected
        # 指标与耗时只验证、汇总，不重新评分。
        for name in (*metrics, "latency_ms"):
            # 转成JSON原生浮点数。
            row[name] = float(row[name])
            # 指标有上下界，耗时只要求非负有限。
            if not isfinite(row[name]) or row[name] < 0 or (name != "latency_ms" and row[name] > 1):
                # 清楚定位哪一题的哪个字段不合法。
                raise ValueError(f"query_id={query_id}:{name}数值不合法")
    # 重排额外验证原候选来源和当前输出集合，不重新运行模型或评分。
    if config['retrieval_method'] == 'frozen_rerank':
        # 使用已经加载并通过核对的来源信息。
        source = config['candidate_source']
        # 所声明的原始数据必须与这次保存实际读取的输入一致。
        if any(_sha256_file(path) != source['input_sha256'][name]['sha256'] for name, path in inputs.items()):
            # 拒绝把另一版语料、查询或标签混入重排结果。
            raise ValueError('Reranking inputs differ from frozen candidate source')
        # 描述文件和三份原始检索产物都应保持原内容。
        source_files = [source['frozen_receipt'], *source['source_files'].values()]
        # 逐一核对关联的实际源文件。
        for item in source_files:
            # 已保存的来源如果变化，当前结果不能再引用旧身份。
            if _sha256_file(item['path']) != item['sha256']:
                # 来源文件名保留在错误中。
                raise ValueError(f"Frozen candidate source changed: {item['path']}")
        # 原逐题候选用于核对每题输出只来自自己的原始候选。
        source_rows = [json.loads(line) for line in Path(source['source_files']['results.jsonl']['path']).read_text(encoding='utf-8').splitlines() if line.strip()]
        # 按问题ID关联，不按原文件行号或可能重复的问题文字关联。
        original = {row['query_id']: row for row in source_rows}
        # 保留原实验全部查询，不能静默丢失空候选题。
        if len(source_rows) != len(original) or set(original) != set(normalized_run) or len(records) != source['query_count']:
            # 不改变评测分母。
            raise ValueError('Reranking query coverage differs from frozen source')
        # 每题只能重排自己原有的候选，截取数由本轮ks决定。
        for row in records:
            # 获取该题原始结果。
            old = original[row['query_id']]
            # 返回数量须等于预算内原候选数，且不得跨题换文档或改问题。
            if row['query'] != old['query'] or len(row['retrieved_ids']) != min(max(ks), len(old['retrieved_ids'])) or not set(row['retrieved_ids']) <= set(old['retrieved_ids']):
                # 明确定位对应问题。
                raise ValueError(f"query_id={row['query_id']}:reranking candidates differ from frozen source")
    # 按实际运行方法记录计时含义，避免把离线重排写成端到端召回耗时。
    latency_scope = 'frozen candidate copy and rerank only; excludes source retrieval, file/model loading and metric computation' if config['retrieval_method'] == 'frozen_rerank' else 'retrieve_fn call only; includes query encoding, excludes index construction and metric computation'
    if config.get('query_encoding', {}).get('policy') == 'precomputed_shared_queries':  # 数据库迁移对照已在两组之前统一编码查询。
        latency_scope = 'retrieve_fn call only; shared query-vector lookup, backend search, hit mapping and payload checks; excludes precomputed query encoding, model/index construction and metric computation'
    # 所有输入检查完成后准备输出路径。
    output = Path(result_dir).resolve()
    # 独立保存逐题结果、评分输入和汇总。
    paths = {"results": output / f"{run_name}_results.jsonl", "run": output / f"{run_name}_run.json", "summary": output / f"{run_name}_summary.json"}
    # 汇总使用全部查询行，包括空命中题。
    summary = {"dataset_name": config["dataset_name"], "split": config["split"], "retrieval_method": config["retrieval_method"], "config": config, "document_count": len(document_ids), "query_count": len(records), "metrics": {name: sum(row[name] for row in records) / len(records) for name in metrics}, "latency_ms": {"mean": sum(row["latency_ms"] for row in records) / len(records), "median": float(pd.Series([row["latency_ms"] for row in records]).median()), "scope": latency_scope}, "scorer": {"package": "pytrec-eval-terrier", "version": version("pytrec-eval-terrier")}, "input_sha256": {name: {"path": str(path), "sha256": _sha256_file(path)} for name, path in inputs.items()}, "files": {name: str(path) for name, path in paths.items()}, "provenance": "learner-computed per-query metrics; helper validates, aggregates and saves"}
    # 旧的整划分输出保持原布局，子集摘要额外明确原划分和本次分母。
    if "query_subset_ids" in config:
        # 具体题号已原样保留在config.query_subset_ids中。
        summary["query_scope"] = {"mode": "explicit_subset", "split_query_count": len(split_query_ids), "evaluated_query_count": len(query_ids)}
    # 所有内容先完成严格序列化，再创建文件。
    texts = {"results": "".join(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in records), "run": json.dumps(normalized_run, ensure_ascii=False, indent=2, allow_nan=False) + "\n", "summary": json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n"}
    # 已有结果不覆盖，保留原实验身份。
    for path in paths.values():
        # 三个目标中任何一个已存在就拒绝整次导出。
        if path.exists():
            # 调用者可使用新的运行名称。
            raise FileExistsError(path)
    # 确认全部验证通过后创建结果目录。
    output.mkdir(parents=True, exist_ok=True)
    # 保存本次创建的文件，用于普通写入失败时清理。
    created = []
    # 摘要最后写入，普通写入失败不留下半套结果。
    try:
        # 字典顺序对应逐题、run、摘要。
        for name, path in paths.items():
            # 排他创建可以避免误覆盖并发生成的同名文件。
            with path.open("x", encoding="utf-8") as stream:
                # 只记录本次已成功创建的文件。
                created.append(path)
                # 写入已完成验证和序列化的内容。
                stream.write(texts[name])
    # 仅清理本次创建的文件，不动已有实验。
    except Exception:
        # 写入失败时回收当前导出拥有的文件。
        for path in created:
            # 排他创建确保此处不删除别人的旧文件。
            path.unlink(missing_ok=True)
        # 原始异常保留给调用者。
        raise
    # 返回汇总，供CLI打印或后续独立核验。
    return summary
