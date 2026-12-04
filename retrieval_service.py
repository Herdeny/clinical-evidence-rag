"""检索资源装配与证据搜索，供CLI和HTTP入口共用。"""

import hashlib  # 固定公开配置及缓存的来源身份。
import json  # 读取既有模型和数据库配置。
from functools import partial, lru_cache  # 绑定检索资源，按需共享对照查询向量。
from logging import Filter
from pathlib import Path  # 解析显式配置和语料路径。
from pyexpat import model
from time import perf_counter  # 单独记录证据检索耗时。
from types import SimpleNamespace  # 保留已有查询编码接口的进程内复用方式。
from dotenv import load_dotenv  # 运行时按原入口规则加载客户端凭据。
from langchain_deepseek import ChatDeepSeek  # API与CLI共用原客户端类型。
from openai import APIError  # 接口失败与材料不足分别记录。
from qa_core import answer_evidence_question  # 通用问答不套用选择题或指定标签的提示词。
from evidence_review import build_evidence_retrieval_graph  # 复用现有检索、评估、改写节点及停止规则。
from embedding_adapter import build_embedding_model  # 统一模型构造与输出归一化。
from embedding_cache_io import load_completed_document_embeddings  # 只读复用历史文档快照。
from embedding_index import prepare_document_embeddings, prepare_qdrant_index  # 共用既有缓存与索引准备。
from retrieve_bm25 import build_bm25, retrieve_bm25  # 保留原BM25实现。
from retrieve_core import retrieve, retrieve_qdrant  # 保留原两种稠密后端。
from retrieve_rrf import retrieve_rrf  # 复用原融合编排。


def build_llm(config_dir, model_name, *, env_path):  # 为问答和审查共用客户端构造及公开配置记录。
    profile_path = config_dir / "llm_profiles.json"  # 读取调用方明确指定的配置目录。
    profile_bytes = profile_path.read_bytes()  # 只读取一次，解析和内容指纹使用相同字节。
    llm_profile = json.loads(profile_bytes)[model_name]  # 按现有配置键选择实际模型参数。
    load_dotenv(env_path, override=False)  # 沿用原入口的环境加载方式，不覆盖已有环境变量。
    llm = ChatDeepSeek(**llm_profile)  # 每次入口运行创建一个客户端，供整批调用复用。
    llm_config = {  # 只返回可写入运行记录的公开配置。
        "config_dir": str(config_dir.resolve()),  # 保留原QA配置目录字段。
        "profile_name": model_name,  # 保留原QA选择模型配置键的字段名。
        "llm_profile": llm_profile,  # 保留本次实际使用的公开模型参数。
        "llm_profile_path": str(profile_path.resolve()),  # 保留配置文件的绝对路径。
        "llm_profile_sha256": hashlib.sha256(profile_bytes).hexdigest(),  # 记录刚才解析的同一份配置内容。
    }  # 不将客户端或环境内容放入运行配置。
    return llm, llm_config  # 业务入口分别使用客户端和可序列化的公共信息。



def _build_dense_backends(corpus_df, *, config_dir, cache_dir, evidence_path, embedding_model, backends, resources, completed_cache_path=None, collection_name=None, share_query_vectors=False):
    """构造所选稠密后端，共用一次模型加载和同一份文档向量。"""
    from importlib.metadata import version  # 记录当前运行包版本，与历史文档编码环境分开。

    if not backends or any(name not in ('numpy', 'qdrant') for name in backends):  # 拒绝未实现的存储后端。
        raise ValueError('Unknown dense backend')
    if 'qdrant' in backends and resources is None:  # 连接必须有明确的整批关闭位置。
        raise ValueError('Qdrant requires an ExitStack owned by the caller')
    config_path = Path(config_dir).resolve() / 'embedding_profiles.json'  # 使用现有模型配置入口。
    profile_bytes = config_path.read_bytes()  # 解析和指纹使用同一份实际字节。
    profile = json.loads(profile_bytes)[embedding_model]  # 未知配置键保留KeyError。
    embeddings = cache_info = None  # 未指定旧缓存时仍走原编码与断点恢复接口。
    if completed_cache_path is not None:  # 显式选择历史快照，不按目录时间猜测。
        print('核验并读取指定的完整文档向量缓存。', flush=True)  # 显示模型加载前的数据准备进度。
        embeddings, cache_info = load_completed_document_embeddings(corpus_df, evidence_path=evidence_path, cache_path=completed_cache_path)  # 不重新编码或修改旧清单。
        old_config = cache_info['document_config']  # 保留文档生成时的实际配置和包版本。
        for field in ('model_name', 'model_kwargs', 'encode_kwargs'):  # 查询指令不属于文档编码配置。
            if old_config[field] != profile[field]:  # 显式旧缓存不能配给另一模型或另一文档编码方式。
                raise ValueError(f'Completed cache differs from the selected document profile: {field}')
        if embeddings.shape[1] != profile['dimension']:  # 使用配置约定维度检查已保存矩阵。
            raise ValueError('Completed cache dimension differs from the selected profile')
    print(f"加载查询编码模型：{profile['model_name']}", flush=True)  # 每次构造只加载一次模型。
    model = build_embedding_model(profile=profile)  # 保留原LangChain模型封装和输出归一化策略。
    if model._client.get_embedding_dimension() != profile['dimension'] or model._client.max_seq_length != profile['max_seq_length']:  # 核对当前实际模型。
        raise ValueError('embedding_model_profile is not consistent with the real model')
    if embeddings is None:  # 未选择历史快照时保持原文档缓存逻辑。
        embeddings, cache_info = prepare_document_embeddings(corpus_df, model, evidence_path=evidence_path, cache_dir=cache_dir, chunk_size=512, dimension=profile['dimension'])  # 允许已有完整缓存、断点恢复或新建。
    query_model = model  # 普通单后端仍使用原模型对象。
    if share_query_vectors:  # 只在同进程对照中启用按查询文本复用。
        query_model = SimpleNamespace(embed_query=lru_cache(maxsize=None)(model.embed_query))  # 两个后端取得完全相同的浮点列表。
    dense_config = {  # 沿用原保存器已有字段，并补充实际来源身份。
        'device': model.model_kwargs['device'], 'embedding_dimension': profile['dimension'],  # 当前查询模型的设备及维度。
        'embedding_model_profile': profile, 'embeddings_cache': cache_info, 'embeddings_shape': list(embeddings.shape),  # 历史文档配置保留在cache_info中。
        'encode_kwargs': model.encode_kwargs, 'max_seq_length': profile['max_seq_length'],  # 当前选择的公开模型参数。
        'model_kwargs': model.model_kwargs, 'model_name': model.model_name,  # 不写入客户端或凭据。
        'query_encode_kwargs': model.query_encode_kwargs, 'query_prefix': model.query_encode_kwargs['prompt'],  # 明确本次实际查询指令。
        'output_normalization': getattr(model, 'output_normalization', 'model_native'),  # 不假定历史和当前查询配置相同。
        'profile_path': str(config_path), 'profile_sha256': hashlib.sha256(profile_bytes).hexdigest(),  # 固定实际配置文件。
        'runtime_packages': {name: version(name) for name in ('langchain-huggingface', 'sentence-transformers', 'torch', 'numpy')},  # 与旧文档编码版本分列。
        'shared_query_vectors': share_query_vectors,  # 标明对照的共享策略。
    }
    retrievers = {}  # 每个后端返回相同的(query,k)调用接口。
    if 'numpy' in backends:  # 保留原NumPy实现作为存储迁移参照。
        retrievers['numpy'] = partial(retrieve, embedding_model=query_model, evidences=corpus_df, embeddings=embeddings)  # 不改原点积与排序实现。
    if 'qdrant' in backends:  # 只有选择该后端才创建数据库客户端。
        from qdrant_client import QdrantClient  # NumPy和BM25不要求导入数据库客户端。
        qdrant_path = Path(config_dir).resolve() / 'qdrant_profiles.json'  # 使用已核对的项目内配置。
        qdrant_bytes = qdrant_path.read_bytes()  # 固定同一份连接和检索参数。
        qdrant_profile = json.loads(qdrant_bytes)['local']  # 当前只有已经部署的local配置。
        if version('qdrant-client') != qdrant_profile['client_version']:  # 客户端漂移须先明确记录。
            raise ValueError('Qdrant client version differs from configuration')
        if qdrant_profile['distance'] != 'Dot':  # 当前入库接口只实现了与原点积一致的度量。
            raise ValueError('Current Qdrant import requires Dot distance')
        if share_query_vectors and qdrant_profile['exact'] is not True:  # 首次存储迁移对照不能夹带近似检索变化。
            raise ValueError('Dense backend comparison requires exact Qdrant search')
        client = QdrantClient(url=qdrant_profile['url'], timeout=qdrant_profile['timeout'], prefer_grpc=qdrant_profile['prefer_grpc'])  # 共用一个REST连接池。
        resources.callback(client.close)  # 构造后立即登记，后续失败时也能关闭。
        server_info = client.info()  # 只读确认本轮实际连接的服务版本。
        if server_info.version != qdrant_profile['server_version']:  # 不把另一服务版本当作已固定配置。
            raise ValueError('Qdrant server version differs from configuration')
        collection_name = collection_name if collection_name is not None else f'{Path(evidence_path).parent.name}_{embedding_model}'  # 稳定默认集合名，不附加时间戳。
        print(f'准备Qdrant集合：{collection_name}', flush=True)  # 新建、恢复和复用使用同一个入库函数。
        index_info = prepare_qdrant_index(corpus_df, embeddings, client=client, collection_name=collection_name, cache_info=cache_info, batch_size=qdrant_profile['upsert_batch_size'])  # 分批写入或复用已核验的文档向量索引。
        retrievers['qdrant'] = partial(retrieve_qdrant, embedding_model=query_model, client=client, collection_name=collection_name, exact=qdrant_profile['exact'])  # 后续可由RRF或Agent复用。
        dense_config['qdrant'] = {'profile_path': str(qdrant_path), 'profile_sha256': hashlib.sha256(qdrant_bytes).hexdigest(), 'profile': qdrant_profile, 'actual_server_version': server_info.version, 'actual_client_version': version('qdrant-client'), 'index': index_info}  # 保存服务与索引的实际身份。
    return retrievers, dense_config  # 连接由调用方ExitStack持有到整批评测和保存结束。



def build_retriever(method, corpus_df, *, config_dir, cache_dir, evidence_path, embedding_model="bge_small", dense_backend="numpy", completed_cache_path=None, collection_name=None, resources=None):  # 根据已读取的语料构造检索器，并返回方法配置。
    if method not in ("bm25", "dense", "rrf"):  # 共享函数只支持已经实现的三种方法。
        raise ValueError(f"Unknown method: {method}")  # 对不支持的方法给出明确错误。
    if dense_backend not in ('numpy', 'qdrant'):  # 后端选择与dense／bm25／rrf方法分开。
        raise ValueError('Unknown dense backend')
    if method == 'bm25' and (dense_backend != 'numpy' or completed_cache_path is not None or collection_name is not None):  # BM25不消费向量配置。
        raise ValueError('Dense backend options require dense or rrf')
    if dense_backend != 'qdrant' and collection_name is not None:  # 不静默忽略无效集合名。
        raise ValueError('collection_name requires the Qdrant backend')
    config = {"retrieval_method": method}

    if method in ("dense", "rrf"):
        dense_retrievers, dense_config = _build_dense_backends(corpus_df, config_dir=config_dir, cache_dir=cache_dir, evidence_path=evidence_path, embedding_model=embedding_model, backends=(dense_backend,), resources=resources, completed_cache_path=completed_cache_path, collection_name=collection_name)  # 普通运行只构造所选后端。
        dense_retrieve_fn = dense_retrievers[dense_backend]  # RRF也复用本次所选的稠密后端。
        config['dense'] = {**dense_config, 'backend': dense_backend}  # 保留原配置层级。

    if method in ("bm25", "rrf"):
        bm25_results = build_bm25(corpus_df, k1=1.5, b=0.75, epsilon=0.25)
        bm25_retrieve_fn = partial(
            retrieve_bm25,
            bm25_index=bm25_results,
            evidences=corpus_df
        )
        config["bm25"] = {
            "model_name": "rank_bm25.BM25Okapi",
            "device": "cpu",
            "query_prefix": "",
            "k1": 1.5,
            "b": 0.75,
            "epsilon": 0.25
        }

    if method == "dense":
        retrieve_fn = dense_retrieve_fn
        config["retrieval_method"] = "dense"
    elif method == "bm25":
        retrieve_fn = bm25_retrieve_fn
        config["retrieval_method"] = "bm25"
    elif method == "rrf":
        retrieve_fn = partial(
            retrieve_rrf,
            dense_retrieve_fn=dense_retrieve_fn,
            bm25_retrieve_fn=bm25_retrieve_fn,
            candidate_k=100,
            rrf_constant=60
        )
        config["retrieval_method"] = "rrf"
        config["rrf"] = {
            "candidate_k": 100,
            "rrf_constant": 60
        }
    return retrieve_fn, config



def search_evidence(query, k, *, retrieve_fn, source_id=None):
    """检索证据并返回命中及耗时；来源限定由已支持过滤的检索器执行。"""
    from qdrant_client import models  # 按需构造真实来源字段的过滤条件。

    search_start = perf_counter()
    if source_id is None:
        hits = retrieve_fn(query, k)
    else:
        match_value = models.MatchValue(value=source_id)  # 要精确匹配的来源ID。
        condition = models.FieldCondition(key="source_id", match=match_value)  # 指定检查payload中的source_id字段。
        source_filter = models.Filter(must=[condition])  # must列表中的条件必须全部满足。
        hits = retrieve_fn(query, k, query_filter=source_filter)  # 在满足条件的文档中检索Top-K。
    latency_ms = (perf_counter() - search_start) * 1000  # 转换为毫秒。
    return {
        "hits": hits,  # 原检索结果，保留正文、来源和定位。
        "latency_ms": latency_ms,  # 本次检索耗时，单位毫秒。
    }


def _scope_retriever(retrieve_fn, source_id):
    """为一次请求固定来源条件，所有补查共用同一限定。"""
    if not callable(retrieve_fn):
        raise TypeError('retrieve_fn must be callable')  # 资源应已由应用生命周期准备。
    if source_id is None:
        return retrieve_fn  # 无来源限定时使用原接口。
    if type(source_id) is not str:
        raise TypeError('source_id must be a string or None')  # 不将数字自动变成来源ID。
    if not source_id.strip():
        raise ValueError('source_id is blank')  # 空白不能充当来源身份。
    from qdrant_client import models  # 来源过滤沿用已经验收的字段及匹配方式。
    condition = models.FieldCondition(key='source_id', match=models.MatchValue(value=source_id))  # 精确匹配原来源。
    return partial(retrieve_fn, query_filter=models.Filter(must=[condition]))  # 不修改共享检索器或运行对象。


def _unanswered_evidence_result(query, evidence_state):
    """保存未生成回答的结果，区分业务停止与模型技术失败。"""
    error, status = None, 'unanswered'  # 无证据或需要澄清不是模型故障。
    if evidence_state is not None:
        reason = evidence_state['stop_reason']  # 原图已经记录实际停止原因。
        if reason == 'evidence_review_error':
            status = 'error'  # 技术停止不依赖错误文本是否为空。
            error = evidence_state['review_result']['error']  # 保留评估失败原因。
        elif reason == 'query_rewrite_error':
            status = 'error'  # 改写失败同样属于执行错误。
            error = evidence_state['rewrite_result']['error']  # 保留改写失败原因。
    return {  # 本阶段没有发生最终问答调用。
        'original_query': query, 'status': status, 'answer': None,  # 技术失败不作为正常拒答。
        'usage_metadata': None, 'response_metadata': None, 'raw_response': None,  # 图中的历史用量保留在evidence_state。
        'error': error,  # 缺证据时不编造接口错误。
    }


def _evidence_qa_api_error_result(query, exc):
    """最终回答接口未返回消息时保留失败与未知用量。"""
    return {  # 不将调用失败改写为材料不足。
        'original_query': query, 'status': 'error', 'answer': None,  # 无有效生成结果。
        'usage_metadata': None, 'response_metadata': None, 'raw_response': None,  # 没有返回的字段保持未知。
        'error': f'{type(exc).__name__}: {exc}',  # 内部记录供排障，HTTP层另做稳定错误映射。
    }


def run_evidence_qa(query, k, *, retrieve_fn, llm, source_id=None, agentic_retrieval=False, max_retrieval_rounds=2, review_task='research_qa'):
    """编排一次证据问答，支持普通检索或已有图的有限补查。"""
    if type(query) is not str:
        raise TypeError('query must be a string')  # 不改写调用方的问题类型。
    if not query.strip():
        raise ValueError('query is blank')  # 无效问题在检索前拒绝。
    if type(k) is not int:
        raise TypeError('k must be an integer')  # 布尔值不作为候选预算。
    if k < 1:
        raise ValueError('k must be positive')  # HTTP上限由请求schema约束。
    if type(agentic_retrieval) is not bool:
        raise TypeError('agentic_retrieval must be a boolean')  # 不把字符串当作开关。
    if type(max_retrieval_rounds) is not int:
        raise TypeError('max_retrieval_rounds must be an integer')  # 初查也占用一轮。
    if max_retrieval_rounds < 1:
        raise ValueError('max_retrieval_rounds must be positive')  # 具体服务的最大预算由部署配置约束。
    if type(review_task) is not str:
        raise TypeError('review_task must be a string')  # 评估目标按明确枚举选择。
    if review_task not in ('clinical_decision', 'research_qa', 'label_qa'):
        raise ValueError('invalid review_task')  # 沿用已有三种评估准则。
    if review_task == 'label_qa' and source_id is None:
        raise ValueError('label_qa requires an explicit source_id')  # 不对混合产品材料执行指定标签评估。
    scoped_retrieve_fn = _scope_retriever(retrieve_fn, source_id)  # 当前请求的来源范围不会泄漏到其他请求。
    record = {  # 每次请求都创建独立的结果对象。
        'query': query, 'source_id': source_id, 'agentic_retrieval': agentic_retrieval,  # 保留实际执行选项。
        'hits': [], 'result': None, 'stop_reason': None,  # 实际证据、回答及停止原因。
        'retrieve_latency_ms': None, 'qa_latency_ms': None, 'evidence_latency_ms': None,  # 未执行的阶段不补零。
        'evidence_state': None,  # 普通RAG不伪造图历史。
    }
    initial_state = {  # 图使用原问题，每轮状态与其他请求隔离。
        'query': query, 'retrieval_query': query, 'k': k,  # 初查不改写问题。
        'retrieval_rounds': 0, 'max_retrieval_rounds': max_retrieval_rounds,  # 总预算包含初查。
        'hits': [], 'review_result': None, 'rewrite_result': None,  # 尚未取得或评估证据。
        'retrieval_history': [], 'review_history': [], 'rewrite_history': [],  # 保留所有实际调用及成本。
        'action': None, 'stop_reason': None,  # 后续由原图决定是否作答。
    }

    if agentic_retrieval is False:
        retrieval_result = search_evidence(query, k, retrieve_fn=scoped_retrieve_fn)  # 普通RAG不改写问题或补查。
        record['hits'] = retrieval_result['hits']  # 保留原检索结果。
        record['retrieve_latency_ms'] = retrieval_result['latency_ms']  # 仅
        should_answer = bool(record["hits"])  # 有命中时才调用问答。
        if should_answer:
            record["stop_reason"] = None
        else:
            record["stop_reason"] = "no_evidence"  # 没有命中时不调用问答。
    elif agentic_retrieval is True:
        evidence_graph = build_evidence_retrieval_graph(
            retrieve_fn=scoped_retrieve_fn,
            llm=llm,
            review_task=review_task
        )
        evidence_start = perf_counter()
        final_state = evidence_graph.invoke(
            initial_state,  # 传入初始状态，图中各节点按需修改。
            config={"recursion_limit": 3 * max_retrieval_rounds + 1}  # 限制图中递归调用的最大深度。
        )

        record["evidence_state"] = final_state  # 保留图中所有历史调用和评估结果。
        record["evidence_latency_ms"] = (perf_counter() - evidence_start) * 1000  # 转换为毫秒。
        record["hits"] = final_state["hits"]  # 保留最终检索结果
        record["stop_reason"] = final_state["stop_reason"]  # 图中最终停止原因。
        record["retrieve_latency_ms"] = sum(round_info["retrieve_latency_ms"] for round_info in final_state["retrieval_history"])  # 累计所有检索轮次的耗时。
        should_answer = final_state["action"] == "generate"  # 图中最终动作决定是否调用问答。

    if should_answer is False:
        record["result"] = _unanswered_evidence_result(query, record["evidence_state"])  # 没有生成回答时保留状态。
    else:
        qa_start = perf_counter()
        try:
            answer_result = answer_evidence_question(
                query=query,
                hits=record["hits"],
                llm=llm
            )
            record["result"] = answer_result  # 保留问答结果。
        except APIError as exc:
            record["result"] = _evidence_qa_api_error_result(query, exc)  # 保留调用失败信息。
        finally:
            record["qa_latency_ms"] = (perf_counter() - qa_start) * 1000  # 转换为毫秒。
        if record["result"]["status"] == "error":
            record["stop_reason"] = "answer_generation_error"  # 问答失败时标记技术停止。

    return record  # 返回完整的检索、问答和图状态，供HTTP接口或CLI使用。
