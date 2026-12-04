"""证据检索HTTP入口；模型和连接由应用生命周期统一管理。"""

import argparse  # 沿用项目--config命令行风格。
from contextlib import ExitStack, asynccontextmanager  # 将资源关闭绑定到应用退出。
import hashlib  # 保存实际服务配置的内容身份。
import json  # 读取公开配置并输出结构化请求日志。
import logging  # 使用服务器已有日志通道。
from pathlib import Path  # 路径由部署配置决定，不接受HTTP请求指定文件。
from threading import BoundedSemaphore  # 限制共享编码模型的同时在途请求。
from time import perf_counter  # 请求整体耗时与检索耗时分开。
from typing import Any, Literal  # 定义明确的请求和响应合同。
from uuid import uuid4  # 每个HTTP请求分配独立追踪标识。
import httpx  # 识别实际依赖连接失败。
from fastapi import FastAPI, HTTPException, Request  # 请求解析和HTTP接口。
from fastapi.exceptions import RequestValidationError  # 请求格式错误使用422状态。
from fastapi.responses import JSONResponse  # 错误响应也返回追踪标识。
from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator  # HTTP边界负责严格输入与输出校验。
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse  # 依赖故障与业务异常分别处理。
from starlette.exceptions import HTTPException as StarletteHTTPException  # 统一404等HTTP错误格式。
import uvicorn  # 单进程承载当前共享模型。
from benchmark_data import load_retrieval_corpus  # 仅加载正文，不读取queries或qrels。
from retrieval_service import build_retriever, search_evidence  # HTTP与CLI使用同一业务构造和检索实现。

logger = logging.getLogger('uvicorn.error')  # 请求日志不包含问题或报告正文。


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


def _error_response(request, status_code, code, message, *, details=None):
    trace_id = getattr(request.state, 'trace_id', str(uuid4()))  # 非常规错误路径也保留关联标识。
    error = {'code': code, 'message': message, 'trace_id': trace_id}  # 不把内部异常或文件路径返回客户端。
    logger.warning(json.dumps({'event': 'http_error', 'trace_id': trace_id, 'path': request.url.path, 'status_code': status_code, 'code': code}, ensure_ascii=False))  # 忙碌等提前返回路径也保留结构化错误事件。
    if details is not None:
        error['details'] = details  # 请求校验只返回字段位置和原因。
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


def create_app(config_dir=None):
    """创建应用和生命周期，不在模块导入时加载模型或连接数据库。"""
    root = Path(__file__).resolve().parent  # 相对数据与缓存路径均以项目为基准。
    config_dir = Path(config_dir).resolve() if config_dir is not None else root / 'configs'  # 保留显式--config入口。
    config_path = config_dir / 'api_config.json'  # 部署参数与Embedding／Qdrant配置分别管理。
    config_bytes = config_path.read_bytes()  # 解析和内容摘要使用同一份配置。
    settings = APIConfig.model_validate_json(config_bytes)  # 先拒绝错误配置，再初始化重资源。

    @asynccontextmanager
    async def lifespan(app):
        with ExitStack() as resources:  # 数据库连接覆盖整个服务生命周期。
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

    @app.middleware('http')
    async def request_context(request, call_next):
        request.state.trace_id = str(uuid4())  # 追踪标识不从外部任意字符串直接拼入日志。
        start = perf_counter()  # 请求整体耗时与业务返回的latency_ms分列。
        gate = None  # 只有证据检索请求占用编码资源名额。
        if request.method == 'POST' and request.url.path == search_path:
            runtime = app.state.runtime  # 生命周期尚未就绪时不执行核心函数。
            if runtime is None:
                return _error_response(request, 503, 'not_ready', '检索服务尚未就绪')
            gate = runtime['semaphore']  # 读取整批共用的资源控制器。
            if not gate.acquire(blocking=False):
                return _error_response(request, 503, 'retrieval_busy', '检索服务正忙，请稍后重试')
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
