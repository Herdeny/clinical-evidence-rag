"""证据检索HTTP入口；模型和连接由应用生命周期统一管理。"""

import argparse  # 沿用项目--config命令行风格。
from contextlib import AsyncExitStack, asynccontextmanager  # 同步连接与异步客户端均在退出时关闭。
import hashlib  # 保存实际服务配置的内容身份。
import json  # 读取公开配置并输出结构化请求日志。
import logging  # 使用服务器已有日志通道。
from pathlib import Path  # 路径由部署配置决定，不接受HTTP请求指定文件。
from threading import BoundedSemaphore  # 限制共享编码模型的同时在途请求。
from time import perf_counter  # 请求整体耗时与检索耗时分开。
from typing import Any, Literal  # 定义明确的请求和响应合同。
from uuid import uuid4  # 每个HTTP请求分配独立追踪标识。
from types import SimpleNamespace  # 为同步结构化调用附加本请求的用量记录。
import httpx  # 识别实际依赖连接失败。
from fastapi import FastAPI, HTTPException, Request, UploadFile  # JSON与单图multipart输入分别解析。
from fastapi.exceptions import RequestValidationError  # 请求格式错误使用422状态。
from fastapi.responses import JSONResponse  # 错误响应也返回追踪标识。
from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator  # HTTP边界负责严格输入与输出校验。
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse  # 依赖故障与业务异常分别处理。
from starlette.exceptions import HTTPException as StarletteHTTPException  # 统一404等HTTP错误格式。
import uvicorn  # 单进程承载当前共享模型。
from benchmark_data import load_retrieval_corpus  # 仅加载正文，不读取queries或qrels。
from retrieval_service import build_retriever, build_llm, search_evidence, run_evidence_qa  # HTTP与CLI共用资源和业务。
from qa_core import EvidenceAnswer  # 开放式回答按结论保留引用。
from retrieval_results_io import prepare_api_trace_store, save_api_trace, save_report_api_trace, save_report_upload, _sha256_file  # 问答与报告共用本地原件存储。
from report_extraction import ReportItem, extract_report_image_file  # HTTP复用已有五字段schema和单图业务。

logger = logging.getLogger('uvicorn.error')  # 请求日志不包含问题或报告正文。


class QAConfig(BaseModel):
    """问答的客户端选择与单次请求预算。"""
    model_config = ConfigDict(strict=True, extra='forbid')  # 拼错预算字段不能静默生效。
    enabled: bool = False  # 未启用时不读取模型凭据或创建客户端。
    model_name: StrictStr = 'deepseek_flash'  # 沿用已有公开模型配置键。
    review_task: Literal['clinical_decision', 'research_qa', 'label_qa'] = 'research_qa'  # 部署时选择评估目标。
    max_retrieval_rounds: int = Field(default=2, ge=1, le=2)  # 当前接口最多初查加一次补查。
    max_k: int = Field(default=10, ge=1, le=100)  # 问答上下文预算独立于纯检索上限。
    trace_db: StrictStr = 'cache/api/requests.sqlite3'  # 原始模型响应留在本地数据库，不写进公开日志。


class ReportConfig(BaseModel):
    """图片抽取的客户端、输入预算及本地原件位置。"""
    model_config = ConfigDict(strict=True, extra='forbid')  # 配置错误在初始化模型前拒绝。
    enabled: bool = False  # 默认不启动报告客户端。
    model_name: StrictStr = 'deepseek_flash_report'  # 沿用报告实测的8192输出预算及120秒超时。
    upload_dir: StrictStr = 'cache/api/reports'  # 上传原件不进入公开静态目录。
    trace_db: StrictStr = 'cache/api/requests.sqlite3'  # 默认与问答共用数据库的不同业务表。
    max_upload_bytes: int = Field(default=32 * 1024 * 1024, ge=1, le=32 * 1024 * 1024)  # 不超过现有视觉输入上限。
    max_concurrent_extractions: int = Field(default=1, ge=1)  # 上传与模型调用总在途数量有界。


class APIConfig(BaseModel):
    """部署配置只包含公开路径和已实现的检索选项。"""
    model_config = ConfigDict(strict=True, extra='forbid')  # 未知配置字段必须显式处理。
    corpus_id: StrictStr = Field(min_length=1)  # 响应中公开实际检索语料身份。
    corpus_path: StrictStr = Field(min_length=1)  # 服务只读取指定的正文文件。
    corpus_format: Literal['beir', 'evidence'] = 'beir'  # 两种输入归一到相同证据字段。
    method: Literal['dense', 'bm25', 'rrf'] = 'dense'  # 复用已有算法选择。
    embedding_model: StrictStr = 'qwen3_8b'  # 复用现有Embedding配置键。
    dense_backend: Literal['numpy', 'qdrant'] = 'qdrant'  # 服务默认使用已验收的持久化后端。
    completed_cache_path: StrictStr | None = None  # 显式复用旧矩阵的来源身份。
    collection_name: StrictStr | None = None  # 不从HTTP请求改变数据库集合。
    max_concurrent_searches: int = Field(default=1, ge=1)  # 当前单GPU模型默认串行接收检索任务。
    qa: QAConfig = Field(default_factory=QAConfig)  # 原检索配置省略此项仍可使用。
    reports: ReportConfig = Field(default_factory=ReportConfig)  # 报告功能独立开关，不改变QA参数。


class SearchRequest(BaseModel):
    """搜索输入不包含标准答案、候选证据或数据库连接信息。"""
    model_config = ConfigDict(strict=True, extra='forbid')  # 错拼字段不能静默失效。
    query: StrictStr = Field(min_length=1, max_length=4096)  # 限制HTTP文本规模；模型token上限另行核对。
    k: int = Field(default=5, ge=1, le=100)  # 与当前已验收的Top-100预算对齐。
    source_id: StrictStr | None = Field(default=None, max_length=512)  # 可选限定真实来源字段。

    @field_validator('query', 'source_id')
    @classmethod
    def reject_blank(cls, value):
        if value is not None and not value.strip():  # 检查空白，但不改写原问题。
            raise ValueError('Text must not be blank')
        return value  # 保留数字、单位、否定词及原始文本。


class EvidenceHit(BaseModel):
    """沿用现有检索输出的原文与定位字段。"""
    model_config = ConfigDict(strict=True, extra='forbid')  # 不向响应混入内部模型或连接对象。
    id: StrictStr  # 原业务证据ID，不是数据库UUID。
    score: float = Field(allow_inf_nan=False)  # 非有限分数不作为有效结果。
    source_id: StrictStr  # 原始来源身份。
    locator: StrictStr | dict[str, Any]  # 保留文本定位或结构化定位。
    text: StrictStr  # 原证据正文。


class SearchResponse(BaseModel):
    """返回可回查的检索结果，不把相似度解释成医学置信度。"""
    model_config = ConfigDict(strict=True, extra='forbid')  # API保持明确的成功响应结构。
    trace_id: StrictStr  # 与响应头及服务日志关联。
    corpus_id: StrictStr  # 明确本次查询实际使用哪份语料。
    query: StrictStr  # 保留调用方的问题。
    hits: list[EvidenceHit]  # 允许真实空结果，不补造证据。
    latency_ms: float = Field(ge=0, allow_inf_nan=False)  # 只记录业务检索调用耗时。


class QARequest(SearchRequest):
    """复用检索字段，附加是否评估与补查及总轮数预算。"""
    agentic_retrieval: bool = False  # 默认普通RAG，只执行一次最终回答。
    max_retrieval_rounds: int = Field(default=2, ge=1, le=2)  # 总轮数包含初查。


class QAResponse(BaseModel):
    """返回实际结论、证据、缺口与调用记录。"""
    model_config = ConfigDict(strict=True, extra='forbid')  # 不直接暴露内部原始模型消息。
    trace_id: StrictStr  # 对应日志及响应头。
    corpus_id: StrictStr  # 当前实际检索语料。
    query: StrictStr  # 原问题。
    status: Literal['ok', 'unanswered']  # 技术失败走HTTP错误响应。
    answer: EvidenceAnswer | None  # 未生成时保持空值。
    hits: list[EvidenceHit]  # 最终使用的原文及定位。
    stop_reason: StrictStr | None  # 无证据、需澄清或预算耗尽分别保留。
    clarification_questions: list[str]  # 来自当前可用评估的病例条件缺口。
    missing_evidence: list[str]  # 来自当前可用评估的证据缺口。
    retrieval_rounds: int = Field(ge=1, le=2)  # 实际执行轮数。
    model_calls: list[dict[str, Any]]  # 本次各阶段实际调用、用量及耗时。
    latency_ms: dict[str, float | None]  # 检索、生成与整图分别计时，不相加重复计算。


class ReportResponse(BaseModel):
    """返回五字段抽取与整图来源，不声明字段框定位。"""
    model_config = ConfigDict(strict=True, extra='forbid')  # 原始模型消息仅进入本地轨迹。
    trace_id: StrictStr  # 每次抽取请求具有独立追踪标识。
    report_id: StrictStr  # 报告身份由原图摘要决定。
    status: Literal['ok']  # 技术失败由HTTP错误结构承载。
    image_info: dict[str, Any]  # 实际格式、尺寸和摘要，不包含服务器路径。
    locator: dict[str, Any]  # 当前仅能定位到上传原图。
    items: list[ReportItem]  # 复用离线抽取的五字段schema。
    model_calls: list[dict[str, Any]]  # 本次真实调用、用量及耗时。
    latency_ms: dict[str, float | None]  # 上传保存与图片准备、抽取分别计时。


class _RequestLLM:
    """同步模型调用的请求级观察器，共用原客户端。"""
    def __init__(self, llm, calls, raw_calls):
        self.llm, self.calls, self.raw_calls = llm, calls, raw_calls  # 公开用量和内部原始响应分别保留。

    def with_structured_output(self, schema, *, method, include_raw):
        stage = {'EvidenceAnswer': 'answer', 'EvidenceReview': 'evidence_review', 'RewriteResult': 'query_rewrite', 'ReportExtraction': 'extraction'}[schema.__name__]  # 接受现有业务的位置或关键字schema参数。
        runnable = self.llm.with_structured_output(schema=schema, method=method, include_raw=include_raw)  # 不更换原schema或提示词。
        def invoke(messages):
            call = {'stage': stage, 'response_received': False, 'usage_metadata': None, 'error_type': None, 'latency_ms': None}  # 未知用量不补零。
            self.calls.append(call)  # 异常路径也保留已进入调用的事实。
            raw_call = {'call': call, 'raw_response': None, 'error': None}  # 原始消息只写入本地轨迹。
            self.raw_calls.append(raw_call)  # 即使图后续失败也能回查已发生调用。
            start = perf_counter()  # 每次实际invoke分别计时。
            try:
                response = runnable.invoke(messages)  # 仍执行原模型封装的一次调用。
                call['response_received'] = True  # 收到返回不等于医学正确或引用校验通过。
                call['usage_metadata'] = getattr(response['raw'], 'usage_metadata', None)  # 解析失败仍保存已知成本。
                raw_call['raw_response'] = response['raw'].model_dump(mode='json') if response['raw'] is not None else None  # 原始工具参数可用于离线排错。
                return response  # 原生成和图节点继续进行自己的解析与校验。
            except Exception as exc:
                call['error_type'] = type(exc).__name__  # 记录类别，不回显异常中的输入或凭据。
                raw_call['error'] = str(exc)  # 内部诊断文本不进入公开HTTP响应。
                raise  # 不修改业务的异常类型和处理方式。
            finally:
                call['latency_ms'] = (perf_counter() - start) * 1000  # 失败调用也有耗时。
        return SimpleNamespace(invoke=invoke)  # 只适配现有业务使用的同步invoke接口。


def _error_response(request, status_code, code, message, *, details=None):
    trace_id = getattr(request.state, 'trace_id', str(uuid4()))  # 非常规错误路径也保留关联标识。
    error = {'code': code, 'message': message, 'trace_id': trace_id}  # 不把内部异常或文件路径返回客户端。
    logger.warning(json.dumps({'event': 'http_error', 'trace_id': trace_id, 'path': request.url.path, 'status_code': status_code, 'code': code}, ensure_ascii=False))  # 忙碌等提前返回路径也保留结构化错误事件。
    if details is not None:
        error['details'] = details  # 请求校验只返回字段位置和原因。
    if getattr(request.state, 'model_calls', None) is not None:
        error['model_calls'] = request.state.model_calls  # 失败请求保留已经发生的模型调用成本。
    return JSONResponse(status_code=status_code, content={'error': error}, headers={'X-Trace-ID': trace_id})  # 错误响应同样可追踪。


def _validate_search_payload(payload, runtime):
    if payload.source_id is not None and not runtime['supports_source_filter']:  # 不将来源条件静默丢弃。
        raise HTTPException(400, detail={'code': 'source_filter_unsupported', 'message': '当前检索配置不支持来源限定'})
    model = runtime['query_model']  # BM25没有Embedding模型，也没有该模型的截断上限。
    if model is None:
        return
    options = model.query_encode_kwargs or model.encode_kwargs  # 与当前LangChain查询接口的参数选择相同。
    prompt = options.get('prompt')  # 显式prompt优先，空字符串也保留。
    if prompt is None:
        name = options.get('prompt_name') or model._client.default_prompt_name  # 对齐未显式给prompt时的编码器选择。
        prompt = model._client.prompts.get(name, '') if name is not None else ''  # 当前配置都提供了显式prompt。
    input_text = prompt + payload.query.replace('\n', ' ')  # 对齐实际LangChain换行处理，再统计未截断长度。
    token_count = len(model._client.tokenizer(input_text, padding=False, truncation=False)['input_ids'])  # 只分词，不运行模型前向。
    if token_count > model._client.max_seq_length:  # 不让条件在编码器内被静默截掉。
        raise HTTPException(422, detail={'code': 'query_too_long', 'message': '查询超出当前模型输入上限，请缩短后重试'})


def _validate_qa_payload(payload, runtime, qa_settings):
    """在模型调用前集中检查问答输入与部署预算。"""
    _validate_search_payload(payload, runtime)  # 首查先核对真实分词长度和来源过滤能力。
    if payload.k > qa_settings.max_k:
        raise HTTPException(422, detail={'code': 'qa_context_budget_exceeded', 'message': f'问答最多使用{qa_settings.max_k}条证据'})  # 不通过静默截断改变上下文。
    if payload.agentic_retrieval and payload.max_retrieval_rounds > qa_settings.max_retrieval_rounds:
        raise HTTPException(422, detail={'code': 'retrieval_budget_exceeded', 'message': '请求轮数超出当前服务预算'})  # 预算必须在发起模型调用前拒绝。
    if qa_settings.review_task == 'label_qa' and payload.source_id is None:
        raise HTTPException(422, detail={'code': 'source_required', 'message': '说明书问答需要明确指定来源'})  # 不混用不同产品的资料。


def _execute_qa_request(payload, request, runtime, qa_settings, config_bytes):
    """执行一次问答并保存该请求的完整调用轨迹。"""
    request.state.model_calls = []  # 跨图节点保留当前请求的实际调用。
    trace_record = {'request': payload.model_dump(), 'llm_config': runtime['llm_config'], 'retrieval_config': runtime['retrieval_config'], 'source_sha256': runtime['source_sha256'], 'service_config_sha256': hashlib.sha256(config_bytes).hexdigest(), 'model_calls': request.state.model_calls, 'raw_model_calls': [], 'record': None, 'execution_error': None}  # 原文、响应与运行身份只存本地。
    llm = _RequestLLM(runtime['llm'], request.state.model_calls, trace_record['raw_model_calls'])  # 包装共享客户端并保留本次调用原件。
    def checked_retrieve(query, k, **kwargs):
        checked = SimpleNamespace(query=query, source_id=payload.source_id)  # 原图已检查查询文本，每轮沿用同一来源。
        try:
            _validate_search_payload(checked, runtime)  # 补查查询也在编码前检查token上限。
        except HTTPException as exc:
            if query != payload.query and exc.detail.get('code') == 'query_too_long':
                raise HTTPException(502, detail={'code': 'followup_query_invalid', 'message': '模型生成的补查查询超出输入上限'}) from exc  # 生成错误不归咎于原始请求。
            raise  # 原始输入或其他依赖错误保留原含义。
        return runtime['retrieve_fn'](query, k, **kwargs)  # 保留服务函数绑定的Qdrant过滤条件。
    execution_error = None  # 存储故障不得覆盖已有业务异常。
    try:
        record = run_evidence_qa(payload.query, payload.k, retrieve_fn=checked_retrieve, llm=llm, source_id=payload.source_id, agentic_retrieval=payload.agentic_retrieval, max_retrieval_rounds=payload.max_retrieval_rounds, review_task=qa_settings.review_task)  # 原业务决定生成、澄清或停止。
        trace_record['record'] = record  # 完整业务历史与最终命中原样保存。
    except BaseException as exc:
        execution_error = exc  # 仅用于保存，不改变原异常传播。
        trace_record['execution_error'] = {'type': type(exc).__name__, 'message': str(exc)}  # 部分执行的模型调用仍可回查。
        raise  # 编程或依赖错误不改成正常拒答。
    finally:
        try:
            save_api_trace(runtime['trace_store'], trace_id=request.state.trace_id, corpus_id=runtime['corpus_id'], payload=trace_record)  # 成功、结构失败及部分执行均写入SQLite。
        except Exception:
            logger.exception(json.dumps({'event': 'trace_storage_error', 'trace_id': request.state.trace_id}))  # 记录存储故障及原请求标识。
            if execution_error is None:
                raise HTTPException(503, detail={'code': 'trace_storage_unavailable', 'message': '运行记录保存失败，请提供追踪标识排查'})  # 不假装已经完成可回查交付。
    return record  # 业务结果由路由映射成成功或错误响应。


def _build_qa_response(payload, request, runtime, record):
    """将内部业务记录映射为已有的公开响应字段。"""
    state = record['evidence_state']  # 普通RAG没有图状态。
    review_result = state['review_result'] if state is not None else None  # 最新评估只属于最终上下文。
    review = review_result['review'] if review_result is not None and review_result['status'] == 'ok' else None  # 不读取失败候选作结论。
    return {  # 对外只返回使用者所需的结果、证据与调用记录。
        'trace_id': request.state.trace_id, 'corpus_id': runtime['corpus_id'], 'query': payload.query,  # 请求及真实语料身份。
        'status': record['result']['status'], 'answer': record['result']['answer'], 'hits': record['hits'],  # 按结论引用与原文回查。
        'stop_reason': record['stop_reason'],  # 未生成时的明确停止原因。
        'clarification_questions': review['missing_case_facts'] if review is not None else [],  # 病例事实缺口与证据缺口分开。
        'missing_evidence': review['missing_evidence'] if review is not None else [],  # 不把待查内容当作已知事实。
        'retrieval_rounds': state['retrieval_rounds'] if state is not None else 1,  # 普通模式只执行一次检索。
        'model_calls': request.state.model_calls,  # 包括失败调用和已知／未知用量。
        'latency_ms': {key: record[key] for key in ('retrieve_latency_ms', 'qa_latency_ms', 'evidence_latency_ms')},  # 整图与内部阶段分开呈现。
    }


def _prepare_llm(config_dir, model_name, *, root, resources):
    """创建生命周期持有的客户端并登记关闭动作。"""
    llm, config = build_llm(config_dir, model_name, env_path=root / '.env')  # 仍使用原模型构造器。
    if llm.root_client is not None:
        resources.callback(llm.root_client.close)  # 同步连接池只关闭一次。
    if llm.root_async_client is not None:
        resources.push_async_callback(llm.root_async_client.close)  # 异步连接池同样回收。
    return llm, config  # 可供同一模型配置的两个业务共享。


def _execute_report_request(file, request, runtime, report_settings, config_bytes):
    """保存上传原件，调用单图业务，并保留成功及失败轨迹。"""
    if file.size == 0:
        raise HTTPException(422, detail={'code': 'empty_report', 'message': '上传图片不能为空'})  # 空文件不保存、不调用模型。
    if file.size is not None and file.size > report_settings.max_upload_bytes:
        raise HTTPException(413, detail={'code': 'report_too_large', 'message': '图片超过当前上传大小限制'})  # 实际multipart文件大小由框架统计。
    upload_start = perf_counter()  # 原件保存与图片编码分别计时。
    try:
        upload = save_report_upload(file.file, upload_dir=runtime['report_upload_dir'], max_bytes=report_settings.max_upload_bytes)  # 不使用文件名或声明MIME决定文件身份。
    except OverflowError as exc:
        raise HTTPException(413, detail={'code': 'report_too_large', 'message': '图片超过当前上传大小限制'}) from exc  # 分块读取仍严格核对上限。
    upload_latency_ms = (perf_counter() - upload_start) * 1000  # 包括摘要与落盘，不冒称网络传输耗时。
    report_id = f"report:{upload['image_sha256']}"  # 同图不同请求复用原件，但分别保留模型调用。
    request.state.model_calls = []  # 本次抽取不混入历史调用。
    trace_record = {'request': {'filename': file.filename, 'declared_content_type': file.content_type}, 'input': upload, 'llm_config': runtime['report_llm_config'], 'source_sha256': runtime['source_sha256'], 'service_config_sha256': hashlib.sha256(config_bytes).hexdigest(), 'model_calls': request.state.model_calls, 'raw_model_calls': [], 'record': None, 'execution_error': None}  # 原文件名只作为本地不可信元数据保留。
    llm = _RequestLLM(runtime['report_llm'], request.state.model_calls, trace_record['raw_model_calls'])  # 共用观察器，不加判分或重试。
    execution_error = None  # 存储错误不掩盖已有业务异常。
    try:
        record = extract_report_image_file(upload['image_path'], llm=llm, expected_sha256=upload['image_sha256'])  # 批量与HTTP使用同一单图函数。
        record['upload_latency_ms'] = upload_latency_ms  # 仅HTTP增加上传落盘耗时。
        trace_record['record'] = record  # 原始响应及已知失败成本完整保存。
    except BaseException as exc:
        execution_error = exc  # 记录后保留原异常类型。
        trace_record['execution_error'] = {'type': type(exc).__name__, 'message': str(exc)}  # 部分调用也可回查。
        raise  # 不将编程错误改成无字段。
    finally:
        try:
            save_report_api_trace(runtime['report_trace_store'], trace_id=request.state.trace_id, report_id=report_id, payload=trace_record)  # 按请求标识追加，不覆盖旧记录。
        except Exception:
            logger.exception(json.dumps({'event': 'trace_storage_error', 'trace_id': request.state.trace_id}))  # 不输出报告内容。
            if execution_error is None:
                raise HTTPException(503, detail={'code': 'trace_storage_unavailable', 'message': '运行记录保存失败，请提供追踪标识排查'})  # 不假装轨迹已经持久化。
    return report_id, record  # HTTP状态和公开字段由路由映射。


def _build_report_response(report_id, request, record):
    """公开抽取字段和整图来源，内部路径及原始消息留在SQLite。"""
    info = record['image_info']  # 已由实际原图读取结果提供。
    return {  # 不按本地文件扩展名推断格式。
        'trace_id': request.state.trace_id, 'report_id': report_id, 'status': 'ok',  # 请求身份与原图身份分别保留。
        'image_info': {key: value for key, value in info.items() if key != 'image_path'},  # 服务器保存位置不暴露给客户端。
        'locator': {'page': 1, 'image_sha256': info['image_sha256'], 'spatial_granularity': 'image'},  # 只声明原图级定位。
        'items': record['result']['items'], 'model_calls': request.state.model_calls,  # 不用参考答案或额外judge筛选字段。
        'latency_ms': {key: record[key] for key in ('upload_latency_ms', 'image_prepare_latency_ms', 'extraction_latency_ms')},  # 沿用核心函数的精度。
    }


def create_app(config_dir=None):
    """创建应用和生命周期，不在模块导入时加载模型或连接数据库。"""
    root = Path(__file__).resolve().parent  # 相对数据与缓存路径均以项目为基准。
    config_dir = Path(config_dir).resolve() if config_dir is not None else root / 'configs'  # 保留显式--config入口。
    config_path = config_dir / 'api_config.json'  # 部署参数与Embedding／Qdrant配置分别管理。
    config_bytes = config_path.read_bytes()  # 解析和内容摘要使用同一份配置。
    settings = APIConfig.model_validate_json(config_bytes)  # 先拒绝错误配置，再初始化重资源。

    @asynccontextmanager
    async def lifespan(app):
        async with AsyncExitStack() as resources:  # 启动失败及正常退出均回收已创建资源。
            llm = llm_config = None  # 纯检索模式不创建聊天客户端。
            trace_store = None  # 关闭问答时不创建问答数据库。
            if settings.qa.enabled:
                llm, llm_config = _prepare_llm(config_dir, settings.qa.model_name, root=root, resources=resources)  # 客户端只创建一次，构造本身不调用模型。
                trace_store = prepare_api_trace_store(root / settings.qa.trace_db)  # 在接收付费调用前确认存储可用。
            report_llm = report_llm_config = report_trace_store = report_upload_dir = None  # 关闭报告功能时不创建原件目录。
            if settings.reports.enabled:
                report_llm, report_llm_config = (llm, llm_config) if settings.qa.enabled and settings.reports.model_name == settings.qa.model_name else _prepare_llm(config_dir, settings.reports.model_name, root=root, resources=resources)  # 同模型配置共用客户端，独立配置单独初始化。
                report_trace_store = prepare_api_trace_store(root / settings.reports.trace_db)  # 报告与问答默认共库、分表保存。
                report_upload_dir = (root / settings.reports.upload_dir).resolve()  # 路径仅来自公开部署配置。
                report_upload_dir.mkdir(parents=True, exist_ok=True)  # 启动时确认可创建原件目录。
            corpus_path = (root / settings.corpus_path).resolve()  # 路径来自部署配置。
            corpus_df = load_retrieval_corpus(corpus_path, corpus_format=settings.corpus_format)  # 不读取评测题目或gold。
            completed_cache = (root / settings.completed_cache_path).resolve() if settings.completed_cache_path is not None else None  # 保留历史矩阵的显式选择。
            retrieve_fn, retrieval_config = build_retriever(settings.method, corpus_df, config_dir=config_dir, cache_dir=root / 'cache/embeddings', evidence_path=corpus_path, embedding_model=settings.embedding_model, dense_backend=settings.dense_backend, completed_cache_path=completed_cache, collection_name=settings.collection_name, resources=resources)  # 模型和索引只准备一次。
            dense_fn = retrieve_fn if settings.method == 'dense' else (retrieve_fn.keywords['dense_retrieve_fn'] if settings.method == 'rrf' else None)  # 构造器内部已明确各路资源的绑定方式。
            runtime = {  # 运行对象留在进程内，不直接序列化到HTTP响应。
                'corpus_id': settings.corpus_id, 'retrieve_fn': retrieve_fn, 'retrieval_config': retrieval_config,  # 业务调用及实际方法信息。
                'query_model': dense_fn.keywords['embedding_model'] if dense_fn is not None else None,  # 用于准确核对查询token长度。
                'client': dense_fn.keywords.get('client') if dense_fn is not None else None,  # 就绪探针复用实际连接。
                'supports_source_filter': settings.method == 'dense' and settings.dense_backend == 'qdrant',  # 只公开当前真正支持的过滤能力。
                'semaphore': BoundedSemaphore(settings.max_concurrent_searches),  # 避免共享GPU资源被无界并发占用。
                'llm': llm, 'llm_config': llm_config,  # 客户端及公开参数留在进程内。
                'trace_store': trace_store,  # 文件路径不接受HTTP请求修改。
                'report_llm': report_llm, 'report_llm_config': report_llm_config, 'report_trace_store': report_trace_store, 'report_upload_dir': report_upload_dir,  # 上传与问答分别保存业务身份。
                'report_semaphore': BoundedSemaphore(settings.reports.max_concurrent_extractions),  # 报告调用不占用检索GPU名额。
                'source_sha256': {name: _sha256_file(root / name) for name in ('api.py', 'qa_core.py', 'retrieval_service.py', 'evidence_review.py', 'query_rewrite.py', 'report_extraction.py', 'retrieval_results_io.py')},  # 在启动时固定实际服务源码。
            }
            app.state.runtime = runtime  # 请求处理函数取得同一批共享资源。
            logger.info(json.dumps({'event': 'service_ready', 'corpus_id': settings.corpus_id, 'method': settings.method, 'backend': settings.dense_backend, 'config_sha256': hashlib.sha256(config_bytes).hexdigest()}, ensure_ascii=False))  # 不记录问题正文或凭据。
            try:
                yield  # 资源准备完成后才接收请求。
            finally:
                app.state.runtime = None  # 停止对外提供运行对象。
                runtime.clear()  # 释放模型和检索器的进程内引用。

    app = FastAPI(title='Clinical Evidence RAG', version='0.1.0', lifespan=lifespan)  # 提供自动OpenAPI和/docs。
    app.state.runtime = None  # 启动前明确标记尚未就绪。
    search_path = '/api/v1/search'  # 路由与资源并发控制使用同一路径。
    qa_path = '/api/v1/qa'  # 问答复用当前服务与已加载索引。
    report_path = '/api/v1/reports/extract'  # 单张检验报告图片上传及五字段抽取。

    @app.middleware('http')
    async def request_context(request, call_next):
        request.state.trace_id = str(uuid4())  # 追踪标识不从外部任意字符串直接拼入日志。
        start = perf_counter()  # 请求整体耗时与业务返回的latency_ms分列。
        gate = None  # 只有证据检索请求占用编码资源名额。
        if request.method == 'POST' and request.url.path in (search_path, qa_path, report_path):
            runtime = app.state.runtime  # 生命周期尚未就绪时不执行核心函数。
            if runtime is None:
                return _error_response(request, 503, 'not_ready', '检索服务尚未就绪')
            if request.url.path == qa_path and runtime['llm'] is None:
                return _error_response(request, 503, 'qa_disabled', '当前服务未启用问答')  # 未启用时不启动模型或读取凭据。
            if request.url.path == report_path and runtime['report_llm'] is None:
                return _error_response(request, 503, 'report_extraction_disabled', '当前服务未启用报告抽取')  # 不接收文件后再隐式启用模型。
            is_report = request.url.path == report_path  # 报告与GPU检索各自遵守部署并发预算。
            gate = runtime['report_semaphore'] if is_report else runtime['semaphore']  # 整个上传及抽取请求持有名额。
            if not gate.acquire(blocking=False):
                return _error_response(request, 503, 'report_extraction_busy' if is_report else 'retrieval_busy', '服务正忙，请稍后重试')  # 忙碌时不进入模型调用。
        try:
            response = await call_next(request)  # 同步检索路由由FastAPI在线程池中调用。
        except (httpx.RequestError, ResponseHandlingException, UnexpectedResponse):
            logger.exception(json.dumps({'event': 'dependency_error', 'trace_id': request.state.trace_id}))  # 保留排障栈，响应只给稳定错误码。
            response = _error_response(request, 503, 'dependency_unavailable', '检索依赖暂不可用')
        except Exception:
            logger.exception(json.dumps({'event': 'request_error', 'trace_id': request.state.trace_id}))  # 编程错误仍记录为服务器内部错误。
            response = _error_response(request, 500, 'internal_error', '服务处理失败，请提供追踪标识排查')
        finally:
            if gate is not None:
                gate.release()  # 成功、校验失败和依赖故障都释放名额。
        response.headers['X-Trace-ID'] = request.state.trace_id  # 成功与失败均关联到同一请求。
        logger.info(json.dumps({'event': 'http_request', 'trace_id': request.state.trace_id, 'method': request.method, 'path': request.url.path, 'status_code': response.status_code, 'http_latency_ms': (perf_counter() - start) * 1000}, ensure_ascii=False))  # 不写问题或报告正文。
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        details = [{'loc': list(item['loc']), 'type': item['type'], 'message': item['msg']} for item in exc.errors()]  # 不回显输入内容或异常对象。
        return _error_response(request, 422, 'invalid_request', '请求字段不符合接口要求', details=details)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request, exc):
        detail = exc.detail if isinstance(exc.detail, dict) else {'code': 'request_rejected', 'message': str(exc.detail)}  # 统一HTTP错误外壳。
        return _error_response(request, exc.status_code, detail['code'], detail['message'])

    @app.get('/api/v1/health')
    async def health():
        return {'status': 'ok'}  # 存活探针不运行模型或访问依赖。

    @app.get('/api/v1/ready')
    def ready(request: Request):
        runtime = request.app.state.runtime  # 使用实际已装配资源。
        if runtime is None:
            return _error_response(request, 503, 'not_ready', '检索服务尚未就绪')
        if runtime['client'] is not None:
            index = runtime['retrieval_config']['dense']['qdrant']['index']  # 就绪检查绑定实际服务的索引身份。
            try:
                collection = runtime['client'].get_collection(index['collection_name'])  # 仅做只读依赖检查。
                metadata = (collection.config.metadata or {}).get('clinical_evidence_rag', {})  # 检查可用索引是否仍与启动时一致。
                if metadata.get('state') != 'ready' or metadata.get('identity') != index['index_identity'] or runtime['client'].count(index['collection_name'], exact=True).count != index['rows']:
                    raise ValueError('Active collection identity or count changed')
            except Exception:
                logger.exception(json.dumps({'event': 'readiness_error', 'trace_id': request.state.trace_id}))  # 依赖不可用时不报告正常。
                return _error_response(request, 503, 'dependency_unavailable', '检索索引暂不可用')
        return {'status': 'ready', 'corpus_id': runtime['corpus_id'], 'retrieval_method': settings.method, 'backend': settings.dense_backend if settings.method != 'bm25' else 'rank_bm25', 'source_filter_supported': runtime['supports_source_filter']}  # 报告真实已装配能力。

    @app.post(search_path, response_model=SearchResponse)
    def search(payload: SearchRequest, request: Request):
        runtime = request.app.state.runtime  # 资源已由生命周期准备，不在每题中重复加载。
        _validate_search_payload(payload, runtime)  # 检查过滤能力及模型真实token上限。
        result = search_evidence(payload.query, payload.k, source_id=payload.source_id, retrieve_fn=runtime['retrieve_fn'])  # 业务检索函数不直接访问HTTP请求。
        return {  # 按接口约定补齐请求信息和检索结果。
        "trace_id": request.state.trace_id,  # 与响应头及日志对应的请求标识。
            "corpus_id": runtime["corpus_id"],  # 当前服务使用的语料标识。
            "query": payload.query,  # 保留原始查询。
            "hits": result["hits"],  # 包含正文、来源和定位的命中列表。
            "latency_ms": result["latency_ms"],  # 本次检索耗时，单位毫秒。
        }

    @app.post(qa_path, response_model=QAResponse)
    def evidence_qa(payload: QARequest, request: Request):
        runtime = request.app.state.runtime  # 生命周期准备好的共享资源。
        _validate_qa_payload(payload, runtime, settings.qa)  # 输入与预算只在入口检查。
        record = _execute_qa_request(payload, request, runtime, settings.qa, config_bytes)  # 执行及持久化由同一请求流程负责。
        if record['result']['status'] == 'error':
            return _error_response(request, 502, 'qa_failed', '问答模型调用或结果校验失败', details={'stop_reason': record['stop_reason']})  # 技术失败独立返回。
        return _build_qa_response(payload, request, runtime, record)  # 映射公开字段并交给响应schema校验。

    @app.post(report_path, response_model=ReportResponse, max_body_size=settings.reports.max_upload_bytes + 64 * 1024, form_limits={'max_files': 1, 'max_fields': 0})
    def extract_report(file: UploadFile, request: Request):
        runtime = request.app.state.runtime  # 同步文件和模型调用由FastAPI线程池执行。
        report_id, record = _execute_report_request(file, request, runtime, settings.reports, config_bytes)  # 上传保存与业务执行分别封装。
        if record['result']['status'] != 'ok':
            if not record['model_called']:
                return _error_response(request, 422, 'invalid_report_image', '文件不是符合输入限制的单帧报告图片')  # 无效原图不产生模型调用。
            return _error_response(request, 502, 'report_extraction_failed', '报告抽取模型调用或结果校验失败')  # 已发生的用量随错误响应保留。
        return _build_report_response(report_id, request, record)  # 复用原字段schema，不宣称医学准确性。

    return app  # 工厂调用只创建配置和路由，重资源等到lifespan启动。


if __name__ == '__main__':
    parser = argparse.ArgumentParser()  # 沿用项目显式配置目录入口。
    parser.add_argument('--config', type=Path, default=Path(__file__).resolve().parent / 'configs')  # 不增加兼容别名。
    parser.add_argument('--host', default='127.0.0.1')  # 本地开发默认监听回环地址。
    parser.add_argument('--port', type=int, default=8000)  # 与参考服务常用端口保持清晰对应。
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('--port must be between 1 and 65535')
    uvicorn.run(create_app(args.config), host=args.host, port=args.port, workers=1)  # 单进程内共享当前8B模型。
