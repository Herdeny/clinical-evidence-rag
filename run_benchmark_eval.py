import argparse
import json
import hashlib
import os  # OCR入口运行时读取已有服务凭据，不写入配置或结果。
from contextlib import ExitStack  # 在流式保存结束后关闭整批共用的HTTP客户端。
from pyexpat import model
from urllib import parse

from dotenv import load_dotenv  # 沿用项目环境加载方式。
from pathlib import Path
import pandas as pd
import httpx  # OCR专用接口与聊天模型调用分别管理。
from functools import partial, lru_cache  # 对照组在本次进程内复用同一查询向量。
from types import SimpleNamespace  # 为已有检索函数提供相同的embed_query接口。
from langchain_deepseek import ChatDeepSeek  # 创建整批共用的客户端。

from benchmark_data import load_beir_dataset, load_mirage_dataset, load_fdarxbench_split, load_medrepbench_dataset  # 原生数据各自使用明确的读取协议。
from benchmark_eval import evaluate_beir_retrieval, evaluate_query_rewrite_retrieval, evaluate_multiple_choice, evaluate_label_answers, evaluate_medrepbench_extraction  # 按任务选择已有评分函数。
from embedding_index import prepare_document_embeddings, prepare_qdrant_index  # 复用已有向量缓存及数据库入库接口。
from embedding_cache_io import load_completed_document_embeddings  # 显式只读复用已经完成的历史向量。
from embedding_adapter import build_embedding_model
from evidence_review import iter_answer_reviews, iter_answer_revisions, build_evidence_retrieval_graph  # 复用原审查、修订及证据检索图。
from retrieval_results_io import save_beir_results, save_qa_results, save_answer_review_results, save_answer_revision_results, save_report_extraction_results, _sha256_file  # 共用流式保存及输入摘要。
from retrieve_bm25 import build_bm25, retrieve_bm25, load_lucene_bm25, retrieve_lucene_bm25, build_bm25_by_source, retrieve_bm25_by_source  # 复用已完成的来源内索引与检索。
from retrieve_core import retrieve, retrieve_qdrant  # NumPy参考与Qdrant沿用相同的结果字段。
from retrieve_rrf import retrieve_rrf
from qa_core import iter_question_answers, iter_label_answers  # 选择题与说明书开放式问答使用各自的生成接口。
from report_extraction import iter_report_extractions, iter_report_revalidations, grade_report_extraction, _index_report_extractions, REPORT_GRADE_NORMALIZATION_POLICY, _cached_report_ocr, _ocr_cache_location  # 共用原响应、缓存及来源身份。

def check_output_paths(result_dir, run_names):  # 在读取数据或加载模型前，检查本轮全部输出前缀。
    for run_name in run_names:  # 同时支持单组输出和原问题／改写问题两组输出。
        for suffix in ("results.jsonl", "summary.json", "run.json"):  # 每个前缀对应项目现有的三份输出。
            output_path = result_dir / f"{run_name}_{suffix}"  # 根据完整前缀构造实际文件路径。
            if output_path.exists():  # 任一文件已存在时就停止，不创建目录或文件。
                raise FileExistsError(output_path)  # 保留具体冲突路径，供调用方更换运行编号。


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

def _run_dense_backend_comparison(corpus_df, queries_df, qrels, retrievers, dense_config, *, config, run_name, result_dir):
    """复用原评分和保存函数，记录同一查询向量下的存储后端差异。"""
    import numpy as np  # 仅为共享查询向量计算内容摘要和分数差异。
    from time import perf_counter  # 编码耗时与后端检索耗时分开。
    from tqdm import tqdm  # 显示完整开发集的查询编码进度。

    query_model = retrievers['numpy'].keywords['embedding_model']  # 两个回调共享同一个缓存接口。
    print(f'编码并共享全部{len(queries_df)}道题的查询向量。', flush=True)  # 编码在两组计时前完成。
    start = perf_counter()  # 只统计本次完整查询编码阶段。
    query_vectors = [query_model.embed_query(text) for text in tqdm(queries_df['query'], desc='查询编码', unit='题')]  # 相同文本只调用一次模型。
    encoding_ms = (perf_counter() - start) * 1000  # 不摊入某一个后端的检索延迟。
    query_matrix = np.asarray(query_vectors, dtype=np.float32)  # 摘要使用明确的FP32表示，不修改传给原检索器的列表。
    query_encoding = {  # 保存这次共享输入的实际身份和编码范围。
        'policy': 'precomputed_shared_queries', 'query_count': len(queries_df),  # 两组使用同一查询集合和顺序。
        'unique_query_count': query_model.embed_query.cache_info().currsize,  # 文本重复时不重复编码。
        'float32_vectors_sha256': hashlib.sha256(query_matrix.tobytes(order='C')).hexdigest(),  # 用于核对本次两组的共享向量。
        'ordered_queries_sha256': hashlib.sha256(json.dumps(queries_df[['id', 'query']].to_dict(orient='records'), ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest(),  # 绑定题号、文本和顺序。
        'precompute_latency_ms': encoding_ms, 'latency_scope': 'query encoding before both backend evaluations',  # 查询编码只计一次。
    }
    cards = {row['id']: row for row in corpus_df.to_dict(orient='records')}  # 用实际语料核对返回的原文与定位。
    summaries, frames = {}, {}  # 两组保留独立指标、逐题结果和评分输入。
    for backend in ('numpy', 'qdrant'):  # 固定执行顺序并在结果中记录。
        def checked_retrieve(query, k, *, selected=backend):  # 校验两个后端返回的相同业务合同。
            hits = retrievers[selected](query, k)  # 调用所选后端的检索函数。
            for hit in hits:  # 不仅核对ID，还核对引用所需内容。
                card = cards[hit['id']]  # 未知ID保留KeyError，不能补造来源。
                if any(hit[field] != card[field] for field in ('text', 'source_id', 'locator')):  # 数据库存取不能改变原文与定位。
                    raise ValueError(f"Retrieved evidence content differs from the corpus: {hit['id']}")
            return hits  # 不重新排序、改分或删除结果。
        print(f'评测{backend}：{len(queries_df)}道题。', flush=True)  # 每组直接运行完整题目集合。
        eval_df, run = evaluate_beir_retrieval(queries_df, qrels, checked_retrieve, ks=tuple(config['ks']))  # 沿用原评分算法。
        frames[backend] = eval_df  # 供后续逐题差异分析使用。
        selected_config = {**dense_config, 'backend': backend}  # 方法配置层级保持原风格。
        if backend == 'numpy':  # 数据库服务身份只属于数据库组。
            selected_config.pop('qdrant', None)  # 共用模型准备不等于NumPy调用了数据库检索。
        group_config = {**config, 'dense': selected_config, 'query_encoding': query_encoding, 'backend_comparison': {'enabled': True, 'execution_order': ['numpy', 'qdrant'], 'payload_correspondence_check': True}}  # 明确计时和对照条件。
        summaries[backend] = save_beir_results(eval_df, run, config=group_config, run_name=f'{run_name}_{backend}', result_dir=result_dir)  # 复用原三份产物保存格式。
    numpy_rows = frames['numpy'].set_index('query_id').to_dict(orient='index')  # 按题号关联，不依赖文件行号碰巧一致。
    qdrant_rows = frames['qdrant'].set_index('query_id').to_dict(orient='index')  # 保留实际排序和分数。
    per_query = []  # 每题都保留对应分数及排序差异。
    for query_id in queries_df['id']:  # 使用原开发集顺序。
        left, right = numpy_rows[query_id], qdrant_rows[query_id]  # 不从任一后端反推评测分母。
        left_scores = dict(zip(left['retrieved_ids'], left['scores']))  # 分数比较按文档ID对齐。
        right_scores = dict(zip(right['retrieved_ids'], right['scores']))  # 排名不同不造成分数错配。
        common = left_scores.keys() & right_scores.keys()  # 共同返回文档才能直接比较已保存分数。
        errors = [abs(left_scores[key] - right_scores[key]) for key in common]  # 不把另一文档的分数配到当前位置。
        row = {  # 不强迫并列或近似并列结果具有相同排序。
            'query_id': query_id, 'common_document_count': len(common),  # 给出实际可比较范围。
            'max_abs_score_difference': max(errors) if errors else None,  # 没有共同文档时不填假0。
            'common_scores_close': bool(all(np.isclose(left_scores[key], right_scores[key], rtol=1e-5, atol=1e-6) for key in common)) if common else None,  # 仅做数值诊断，不改变原始结果。
            'numpy_only_ids': [key for key in left['retrieved_ids'] if key not in right_scores],  # 保留边界候选差异待分析。
            'qdrant_only_ids': [key for key in right['retrieved_ids'] if key not in left_scores],  # 不自动把差异认作并列或错误。
        }
        for k in config['ks']:  # 同时比较Top-10和Top-100。
            row[f'same_order_at_{k}'] = left['retrieved_ids'][:k] == right['retrieved_ids'][:k]  # 顺序完全一致。
            row[f'same_set_at_{k}'] = set(left['retrieved_ids'][:k]) == set(right['retrieved_ids'][:k])  # 候选相同但顺序可不同。
        per_query.append(row)  # 包含一致题，避免只展示改善样例。
    comparison = {  # 这是检索存储迁移结果，不是临床推理准确率。
        'status': 'completed', 'query_count': len(queries_df), 'query_encoding': query_encoding,  # 记录真实输入与执行状态。
        'metrics': {backend: summaries[backend]['metrics'] for backend in summaries},  # 两组真实相关性指标。
        'metric_delta_qdrant_minus_numpy': {key: summaries['qdrant']['metrics'][key] - value for key, value in summaries['numpy']['metrics'].items()},  # 不要求预设收益。
        'same_order_query_counts': {str(k): sum(row[f'same_order_at_{k}'] for row in per_query) for k in config['ks']},  # 保留不同K的排序统计。
        'same_set_query_counts': {str(k): sum(row[f'same_set_at_{k}'] for row in per_query) for k in config['ks']},  # 与严格顺序统计分列。
        'score_tolerance': {'rtol': 1e-5, 'atol': 1e-6, 'scope': 'diagnostic for common returned documents only; no score or ranking edits'},  # 精度阈值不用于篡改指标。
        'latency_scope': 'backend lookup, hit mapping and payload checks using shared precomputed queries; encoding reported separately',  # 说明两组延迟边界。
        'group_run_names': {name: f'{run_name}_{name}' for name in summaries}, 'per_query': per_query,  # 指向原保存格式。
    }
    comparison_path = Path(result_dir) / f'{run_name}_comparison.json'  # 只新增本轮对照摘要，不新增根脚本。
    with comparison_path.open('x', encoding='utf-8') as stream:  # 禁止覆盖历史对照。
        json.dump(comparison, stream, ensure_ascii=False, indent=2, allow_nan=False)  # 不把非有限数值写入结果。
        stream.write('\n')  # 保持项目JSON文件的结尾换行。
    print(f'后端逐题对照：{comparison_path}', flush=True)  # 给出可回查位置。
    return summaries  # CLI与原问题／改写两组模式一样显示两组指标。


def main(method, config_dir, data_dir, split, cache_dir, run_name, *, embedding_model="bge_small", rewrite_path=None, dataset_format="beir", split_manifest=None, dense_backend="numpy", completed_cache_path=None, collection_name=None, compare_dense_backends=False):
    if dense_backend not in ('numpy', 'qdrant'):  # 在读取数据和加载模型前检查新参数。
        raise ValueError('Unknown dense backend')
    if type(compare_dense_backends) is not bool:  # 不接受字符串作为对照开关。
        raise TypeError('compare_dense_backends must be a boolean')
    if compare_dense_backends and (method != 'dense' or dataset_format != 'beir' or rewrite_path is not None):  # 每次只比较存储后端，不混入方法或改写变化。
        raise ValueError('Backend comparison requires BEIR dense retrieval without query rewriting')
    if method == 'bm25' and (dense_backend != 'numpy' or completed_cache_path is not None or collection_name is not None):  # BM25没有稠密向量输入。
        raise ValueError('Dense backend options require dense or rrf')
    if dataset_format != 'beir' and (compare_dense_backends or dense_backend != 'numpy' or completed_cache_path is not None or collection_name is not None):  # 未接入的原生来源范围不可静默失效。
        raise ValueError('Dense backend options currently require the BEIR layout')
    if dataset_format not in ("beir", "fdarxbench"): raise ValueError("unknown dataset_format")  # 不猜测目录中的数据类型。
    if dataset_format == "beir" and split_manifest is not None: raise ValueError("split_manifest requires fdarxbench format")  # 旧BEIR继续使用自己的qrels划分。
    if dataset_format == "fdarxbench":  # 原生布局只增加入口适配，不改检索及评分函数。
        if method != "bm25": raise ValueError("FDARxBench source-scoped retrieval currently requires bm25")  # 其他范围内检索方法尚未实现。
        if rewrite_path is not None: raise ValueError("FDARxBench rewrite comparison is not implemented")  # 不把旧BEIR改写协议静默套到新任务。
        if split_manifest is None: raise ValueError("split_manifest is required for FDARxBench")  # 只能采用预先冻结的分组清单。
        root = Path(__file__).resolve().parent  # 输出仍使用项目结果目录。
        run_name = run_name if run_name else f"fdarxbench_bm25_scoped_{split}"  # 显式名称优先，不生成时间戳或虚假的Embedding名称。
        check_output_paths(root / "results", (run_name,))  # 在读原件、建索引或创建结果前保护旧产物。
        print("读取固定说明书、问题和划分清单。", flush=True)  # 显示进入数据准备阶段。
        labels, corpus_df, selected_questions, gold_answers, data_config = load_fdarxbench_split(data_dir, split_manifest, split=split)  # 检索与开放式问答共用原件校验。
        data_dir = Path(data_config["data_dir"])  # 身份核对使用读取器返回的实际路径。
        split_manifest = Path(data_config["split_manifest_path"])  # 保持原保存器的输入文件记录。
        labels_path = data_dir / "data/labels/labels.jsonl"  # 使用作者标签原文件。
        qa_path = data_dir / "data/qa/qa.jsonl"  # 题目及标准标注独立读取。
        selected_ids = selected_questions["id"].tolist()  # 共用读取器已经核对集合、产品范围及顺序。
        qrels = {query_id: {evidence_id: 1 for evidence_id in gold_answers[query_id]["author_context_ids"]} for query_id in selected_ids if gold_answers[query_id]["author_context_ids"]}  # 仅把作者位置转换成现有评分器的输入格式。
        queries_df = selected_questions[selected_questions["id"].isin(qrels)].copy()  # 无正例位置的拒答题不进入Recall分母。
        if queries_df.empty: raise ValueError("selected split has no author context positions")  # 不把空评分集合输出为成功运行。
        source_by_query = selected_questions.set_index("id")["set_id"].to_dict()  # 检索范围只来自题目公开产品身份。
        bm25_params = {"k1": 1.5, "b": 0.75, "epsilon": 0.25}  # 与原rank_bm25构建默认值保持一致。
        ks = (1, 3, 5, 10)  # 固定本组实验的位置召回截断点。
        config = {  # 保存实际数据、算法和评测范围，不放模型客户端。
            "dataset_name": "FDARxBench", "dataset_format": dataset_format,  # 明确这不是NFCorpus或标准BEIR目录。
            "data_dir": str(data_dir), "config_dir": str(Path(config_dir).resolve()),  # 沿用原参数名及公开路径记录。
            "split": split, "ks": list(ks), "retrieval_method": method,  # 与本次实际调用一致。
            "corpus_text": "author label chunks verbatim; empty chunks omitted without reindexing",  # 不使用QA.context正文扩充语料。
            "query_template": "{query}", "query_subset_ids": queries_df["id"].tolist(),  # 题号不作为检索文本，选项与gold不传入回调。
            "bm25": {"model_name": "rank_bm25.BM25Okapi", "device": "cpu", "query_prefix": "", **bm25_params},  # 参数与构建索引共用。
            "retrieval_scope": "question.set_id only; independent BM25 statistics per source",  # 不在全药品库检索后再删掉其他来源。
            "label_count": len(labels), "question_label_count": data_config["question_label_count"],  # 分开记录语料来源与所选划分来源。
            "split_manifest_path": str(split_manifest), "split_manifest_sha256": data_config["split_manifest_sha256"],  # 保存明确的自划版本。
            "split_protocol": data_config["split_protocol"],  # 不能称为作者官方划分。
            "evaluation_scope": {"target": "author_context_positions_not_medical_support", "split_query_count": len(selected_ids), "evaluated_query_count": len(queries_df), "excluded_no_positive_context_count": len(selected_ids) - len(queries_df), "excluded_query_ids": [query_id for query_id in selected_ids if query_id not in qrels]},  # 保留拒答题身份，后续QA仍覆盖完整划分。
            "source_sha256": {filename: hashlib.sha256((root / filename).read_bytes()).hexdigest() for filename in ("benchmark_data.py", "retrieve_bm25.py", "benchmark_eval.py", "run_benchmark_eval.py", "retrieval_results_io.py")},  # 绑定读取、核心、评分和落盘源码。
        }  # 真实结果与软件检查记录分开保存。
        print(f"构建{len(labels)}份来源内BM25索引，共{len(corpus_df)}段。", flush=True)  # 构建耗时不并入逐题检索耗时。
        indexes = build_bm25_by_source(corpus_df, **bm25_params)  # 按来源独立构建索引，保持索引和证据表对应。
        def retrieve_for_query(query, k, *, query_id):  # 为既有评测器绑定题目公开范围。
            return retrieve_bm25_by_source(query, k, source_id=source_by_query[query_id], indexes=indexes)  # 不读取gold或qrels决定检索结果。
        print(f"评测{split}全部{len(queries_df)}道有位置标注的问题；另{len(selected_ids) - len(queries_df)}道无正例位置。", flush=True)  # 明确本次指标分母。
        eval_df, run = evaluate_beir_retrieval(queries_df, qrels, retrieve_for_query, ks=ks, pass_query_id=True)  # 原评分函数保持，按题号选择产品范围。
        return save_beir_results(eval_df, run, config=config, run_name=run_name, result_dir=root / "results", source_inputs={"files": {"labels": labels_path, "qa": qa_path, "split_manifest": split_manifest}, "document_ids": corpus_df["id"].tolist(), "query_ids": selected_ids})  # 原保存器记录实际原件，不制造中间BEIR副本。
    if not method in ("bm25", "dense", "rrf"): raise ValueError("Unknown method: " + method)
    
    default_name = f"{data_dir.name}_{method}_{embedding_model}_{split}"  # 保留原NumPy默认名称。
    if compare_dense_backends:
        default_name += "_backend_comparison"  # 对照采用稳定名称，不生成时间戳。
    elif dense_backend == "qdrant":
        default_name += "_qdrant"  # 单数据库组与原参考组区分。
    run_name = run_name if run_name else default_name  # 显式名称始终优先。

    result_dir = Path(__file__).resolve().parent / "results"  # 沿用项目原来的输出目录。
    prefixes = (f"{run_name}_numpy", f"{run_name}_qdrant") if compare_dense_backends else ((run_name,) if rewrite_path is None else (f"{run_name}_original", f"{run_name}_rewritten"))  # 启动前保护全部组的原始产物。
    check_output_paths(result_dir, prefixes)  # 输出检查先于数据读取、模型加载和数据库操作。
    if compare_dense_backends and (result_dir / f"{run_name}_comparison.json").exists():  # 额外保护逐题差异摘要。
        raise FileExistsError(result_dir / f"{run_name}_comparison.json")
        
    corpus_df, queries_df, qrels = load_beir_dataset(data_dir, split=split)
    
    if rewrite_path is not None:  # 只有提供了改写文件，才读取保存记录。
        rewrite_bytes = rewrite_path.read_bytes()  # 读取文件字节，后续计算SHA也使用这份内容。
        rewrite_records = [json.loads(line) for line in rewrite_bytes.decode("utf-8").splitlines() if line.strip()]  # 将JSONL解析为记录字典列表。
        

    config = {
            "cache_path": str(cache_dir.resolve()),
            "corpus_text": "title + space + body; strip",
            "dataset_name": data_dir.name,
            "data_dir": str(data_dir.resolve()),
            "ks": [10, 100],
            "query_template": "{query}",
            "split": split,
            "retrieval_method": method
        }

    config['source_sha256'] = {name: _sha256_file(Path(__file__).resolve().parent / name) for name in ('run_benchmark_eval.py', 'benchmark_data.py', 'benchmark_eval.py', 'embedding_index.py', 'embedding_cache_io.py', 'embedding_adapter.py', 'retrieve_core.py', 'retrieval_results_io.py')}  # 固定本轮实际源码身份。
    with ExitStack() as resources:  # 数据库连接覆盖构建、评测和保存，异常时也关闭。
        if compare_dense_backends:  # 两组共用一次模型加载和一次查询编码。
            retrievers, dense_config = _build_dense_backends(corpus_df, config_dir=config_dir, cache_dir=cache_dir, evidence_path=data_dir / 'corpus.jsonl', embedding_model=embedding_model, backends=('numpy', 'qdrant'), resources=resources, completed_cache_path=completed_cache_path, collection_name=collection_name, share_query_vectors=True)  # 不另建平行评测入口。
            return _run_dense_backend_comparison(corpus_df, queries_df, qrels, retrievers, dense_config, config=config, run_name=run_name, result_dir=result_dir)  # 原指标和保存器保持。
        retrieve_fn, retrieval_config = build_retriever(  # 共用检索器构造逻辑。
                method, corpus_df,  # 传入所选方法和已经读取的语料表。
                config_dir=config_dir,  # 沿用模型配置目录。
                cache_dir=cache_dir,  # 沿用向量缓存目录。
                evidence_path=data_dir / "corpus.jsonl",  # BEIR调用者明确提供实际语料文件。
                embedding_model=embedding_model,  # 传递已有模型配置选择。
                dense_backend=dense_backend, completed_cache_path=completed_cache_path,  # 指定后端及可选的完整旧缓存。
                collection_name=collection_name, resources=resources,  # 连接在整批保存结束后关闭。
            )  # 得到检索回调和方法配置。
        config.update(retrieval_config)  # 将方法配置合并进原有运行配置。
    
        if rewrite_path is None:
            eval_df, run = evaluate_beir_retrieval(queries_df, qrels, retrieve_fn, ks=(10,100))
            summary = save_beir_results(
                eval_df,
                run,
                config=config,
                run_name=run_name,
                result_dir=Path(__file__).resolve().parent / "results"
            )
            return summary
        else:
            paired = evaluate_query_rewrite_retrieval(queries_df, qrels, retrieve_fn, rewrite_records=rewrite_records, ks=(10, 100))  # 由当前检索方法比较同一批原问题和保存表达。
            summaries = {}
            config["query_subset_ids"] = paired["query_inputs"]["id"].tolist()  # 将实际参评表的题号列转成列表。
            config["rewrite_source"] = {  # 组装本轮改写输入的来源信息。
                "path": str(rewrite_path.resolve()),  # 将改写文件绝对路径保存为字符串。
                "sha256": hashlib.sha256(rewrite_bytes).hexdigest(),  # 使用前面已经读入的字节计算指纹。
                "query_inputs": paired["query_inputs"].to_dict(orient="records"),  # 将输入表转换成每行一个字典的列表。
            }  # 结束来源信息字典。
            for key in ("original", "rewritten"):
                group = paired[key]
                group_config = {**config, "query_variant": key}
                summary = save_beir_results(
                    group["eval_df"],
                    group["run"],
                    config=group_config,
                    run_name=f"{run_name}_{key}",
                    result_dir=Path(__file__).resolve().parent / "results"
                )
                summaries[key]=summary
            return summaries

def main_qa(config_dir, benchmark_path,
            *, 
            model_name, 
            mode, task=None, limit=None, run_name=None, retrieve_fn=None, retrieval_config=None, k=32,
            method="bm25", evidence_path=None, cache_dir=None, embedding_model="bge_small",
            index_path=None, agentic_retrieval=False, max_retrieval_rounds=2, review_task="clinical_decision",
            dataset_format="beir", data_dir=None, split="dev", split_manifest=None, context_mode=None, judge_model_name="deepseek_v4_pro", max_workers=1, dense_backend="numpy", completed_cache_path=None, collection_name=None):
    dense_options = dense_backend != 'numpy' or completed_cache_path is not None or collection_name is not None  # 只检查明确指定的新增后端参数。
    if dense_backend not in ('numpy', 'qdrant'):
        raise ValueError('Unknown dense backend')
    if dense_options and (dataset_format != 'beir' or mode != 'rag' or method not in ('dense', 'rrf') or index_path is not None or retrieve_fn is not None):  # 不让新参数在闭卷、Lucene或来源内标签分支中被忽略。
        raise ValueError('Dense backend options require corpus-based dense or rrf RAG')
    if dataset_format not in ("beir", "fdarxbench"): raise ValueError("unknown dataset_format")  # 数据协议由调用方显式选择。
    if type(max_workers) is not int: raise TypeError("max_workers must be an integer")  # 并发参数在加载数据或创建客户端前检查。
    if max_workers < 1: raise ValueError("max_workers must be positive")  # 默认一题串行。
    if dataset_format != "fdarxbench" and max_workers != 1: raise ValueError("question workers currently require FDARxBench label QA")  # 不静默忽略旧选择题分支尚未接入的参数。
    if dataset_format == "fdarxbench":  # 原生开放式问答不经过选择题读取或选项构造。
        from tqdm import tqdm  # 逐题显示真实生成及条件判分的进度。
        if benchmark_path is not None: raise ValueError("FDARxBench uses data_dir and split_manifest, not benchmark_path")  # 原生文件不冒充MIRAGE题库。
        if data_dir is None or split_manifest is None: raise ValueError("FDARxBench requires data_dir and split_manifest")  # 两种条件必须使用同一固定划分。
        if mode != "rag": raise ValueError("FDARxBench label QA requires rag mode")  # 本阶段只比较两种给定标签材料。
        if context_mode not in ("retrieved", "full_label"): raise ValueError("FDARxBench label QA requires a context_mode")  # 不凭参数缺省猜测是否做问答。
        if task not in (None, "fdarxbench"): raise ValueError("FDARxBench has no multiple-choice subtask")  # 标准factual等类别不用于筛选生成输入。
        if method != "bm25": raise ValueError("FDARxBench currently supports source-scoped bm25")  # 不记录尚未实现的检索方法。
        if retrieve_fn is not None or retrieval_config is not None or evidence_path is not None or index_path is not None: raise ValueError("FDARxBench uses its native label corpus and context provider")  # 防止混入其他语料或无范围回调。
        if type(agentic_retrieval) is not bool: raise TypeError("agentic_retrieval must be a boolean")  # 不用字符串或整数表示是否启用图。
        if agentic_retrieval:  # 说明书图只管理给定产品范围内的取材。
            if context_mode != "retrieved": raise ValueError("label agentic retrieval requires retrieved context mode")  # 全标签不再执行补查。
            if review_task != "label_qa": raise ValueError("label agentic retrieval requires review_task label_qa")  # 不套用临床病例或论文评估标准。
            if type(max_retrieval_rounds) is not int: raise TypeError("max_retrieval_rounds must be an integer")  # 初查计入总预算。
            if max_retrieval_rounds < 1: raise ValueError("max_retrieval_rounds must be positive")  # 允许一轮对照。
        elif review_task != "clinical_decision": raise ValueError("nondefault review_task requires agentic retrieval")  # 普通标签条件不运行证据评估。
        if context_mode == "retrieved":  # 全标签模式不使用检索条数。
            if type(k) is not int: raise TypeError("k must be an integer")  # 不接受布尔值充当预算。
            if k < 1: raise ValueError("k must be positive")  # 保持与现有检索接口一致。
        if limit is not None:  # 限量仅用于显式调试，正式对照不传此参数。
            if type(limit) is not int: raise TypeError("limit must be an integer")  # 类型错误与取值错误分开。
            if limit < 1: raise ValueError("limit must be positive")  # 不输出空运行。
        root = Path(__file__).resolve().parent  # 输出和环境位置沿用项目约定。
        config_dir = Path(config_dir).resolve()  # 两个模型共用用户指定的配置目录。
        context_name = "bm25_retrieved" if context_mode == "retrieved" else "full_label"  # 全标签条件不在名称中声称执行了BM25。
        if agentic_retrieval: context_name = f"bm25_agentic_r{max_retrieval_rounds}"  # 默认名称区分图预算和已完成的普通检索结果。
        run_name = run_name if run_name else f"fdarxbench_{context_name}_{split}_{model_name}"  # 显式名称优先，默认不添加时间戳。
        check_output_paths(root / "results", (run_name,))  # 在读数据、构建索引或创建客户端前检查输出。
        print("读取固定说明书、问题和划分清单。", flush=True)  # 显示数据准备进度。
        labels, corpus_df, questions_df, gold_answers, data_config = load_fdarxbench_split(data_dir, split_manifest, split=split)  # 共用原生读取与原件校验。
        available_count = len(questions_df)  # 正式dev应为3696，包含全部拒答题。
        if limit is not None: questions_df = questions_df.iloc[:limit].copy()  # 仅在显式指定时截取题目，不截取材料。
        gold_answers = {query_id: gold_answers[query_id] for query_id in questions_df["id"]}  # 与评分题目保持一致，不传给上下文提供器。
        source_by_query = questions_df.set_index("id")["set_id"].to_dict()  # 产品范围只来自题目公开身份。
        bm25_params = {"k1": 1.5, "b": 0.75, "epsilon": 0.25}  # 沿用已完成的来源内检索条件。
        if context_mode == "retrieved":  # 每个来源使用自己的BM25统计。
            print(f"构建{len(labels)}份来源内BM25索引，共{len(corpus_df)}段；每题取Top-{k}。", flush=True)  # 建索引时间不计入逐题取材。
            indexes = build_bm25_by_source(corpus_df, **bm25_params)  # 复用已完成的检索构建函数。
            def retrieve_for_query(query, count, *, query_id):  # 普通检索和图共用同一题号到来源的映射。
                return retrieve_bm25_by_source(query, count, source_id=source_by_query[query_id], indexes=indexes)  # 查询改变不改变产品身份。
            def context_fn(query, *, query_id):  # 为生成器绑定题目公开的标签范围。
                return retrieve_for_query(query, k, query_id=query_id)  # 不用作者context或gold选段落。
        else:  # 全标签条件仅准备原段落映射，不构建或搜索索引。
            contexts = {source_id: group.to_dict(orient="records") for source_id, group in corpus_df.groupby("source_id", sort=False)}  # 保留全部非空原段落及顺序／定位。
            def context_fn(query, *, query_id):  # 两组共用同一回调接口，query仍由生成器原样传入。
                return contexts[source_by_query[query_id]]  # 不按K或字符数静默截断。
        llm, llm_config = build_llm(config_dir, model_name, env_path=root / ".env")  # 每批只构造一个生成客户端。
        judge_llm, judge_config = build_llm(config_dir, judge_model_name, env_path=root / ".env")  # 独立判分模型只供生成后评测。
        evidence_graph = None  # 普通Top-K及全标签不构造图。
        if agentic_retrieval:  # 节点、索引及运行时客户端均整批复用。
            evidence_graph = build_evidence_retrieval_graph(retrieve_fn=retrieve_for_query, llm=llm, rrf_constant=60, review_task="label_qa", pass_query_id=True)  # 图状态携带题号，检索文本仍是原问题或缺口查询。
        source_files = ("benchmark_data.py", "qa_core.py", "benchmark_eval.py", "run_benchmark_eval.py", "retrieval_results_io.py", "retrieve_bm25.py")  # 所有标签条件共用的运行模块。
        if agentic_retrieval: source_files += ("evidence_review.py", "query_rewrite.py", "retrieve_rrf.py")  # 补充影响评估、查询和最终排名的实际源码。
        config = {  # 固定数据、两种材料条件、生成与判分配置及实际源码身份。
            **data_config, **llm_config, "dataset_name": "FDARxBench", "dataset_format": dataset_format, "qa_format": "label_open_ended",  # 原生开放式结果不按选择题解释。
            "mode": mode, "context_mode": context_mode, "context_truncation": "none",  # 材料缺失与全标签缺答案分开解释。
            "task": "fdarxbench", "limit": limit, "available_count": available_count, "selected_count": len(questions_df),  # 不按生成成功与否改分母。
            "max_workers": max_workers, "result_order": "input", "worker_queue_capacity": max_workers,  # 题内顺序不变，由主线程按输入顺序保存。
            "query_subset_ids": questions_df["id"].tolist(), "evidence_count": len(corpus_df),  # 保留实际顺序与完整候选规模。
            "k": k if context_mode == "retrieved" else None, "retrieval_method": "bm25" if context_mode == "retrieved" else None,  # 全标签取用不伪装成检索。
            "retrieval_scope": "question.set_id only; independent BM25 statistics per source" if context_mode == "retrieved" else "all nonempty author chunks of question.set_id in original order",  # 两组产品范围相同。
            "bm25": {"model_name": "rank_bm25.BM25Okapi", "device": "cpu", "query_prefix": "", **bm25_params} if context_mode == "retrieved" else None,  # 全标签不记录虚假的索引参数。
            "grading": {"model_name": judge_model_name, **judge_config, "rubric": "author A/B/C meanings with Chinese structured prompt", "call_scope": "successful answerable responses on non-refusal gold questions only"},  # 生成模型不接收参考答案或标准类别。
            "evidence_retrieval": {"enabled": agentic_retrieval, "review_task": "label_qa" if agentic_retrieval else None, "max_retrieval_rounds": max_retrieval_rounds if agentic_retrieval else None, "rrf_constant": 60 if agentic_retrieval else None, "pass_query_id": True if agentic_retrieval else None, "role": "context_acquisition_only" if agentic_retrieval else None, "answer_policy": "generate once from final actual hits after handled graph stops; do not reclassify a failed review as sufficient; programming/data errors propagate" if agentic_retrieval else None},  # 自评只控制是否补查，最终合法拒答仍由回答函数决定。
            "evaluation_scope": "all selected questions; technical failures score zero; valid refusal is not a technical error; project split and prompts are not an exact paper-condition reproduction",  # 明确自动判分边界。
            "source_sha256": {filename: hashlib.sha256((root / filename).read_bytes()).hexdigest() for filename in source_files},  # 绑定本轮实际运行模块。
        }  # 不保存客户端、密钥或生成前参考答案。
        records = iter_label_answers(questions_df, gold_answers, llm=llm, judge_llm=judge_llm, context_fn=context_fn, context_mode=context_mode, evidence_graph=evidence_graph, k=k, max_retrieval_rounds=max_retrieval_rounds, max_workers=max_workers)  # 调度层复用原单题取材、生成及判分流程。
        score_fn = partial(evaluate_label_answers, questions_df, gold_answers)  # 生成完成后按题号关联参考标注。
        print(f"执行{split}全部选中的{len(questions_df)}道说明书问答，context_mode={context_mode}。", flush=True)  # 正式对照包含764道拒答题。
        return save_qa_results(tqdm(records, total=len(questions_df), desc="说明书问答", unit="题"), score_fn=score_fn, config=config, run_name=run_name, result_dir=root / "results")  # 共用流式落盘和逐阶段调用成本。
    if context_mode is not None or split_manifest is not None: raise ValueError("label context parameters require fdarxbench format")  # 原选择题入口保持自己的材料协议。
    from importlib.metadata import version  # 记录本次实际使用的图框架版本。
    if type(review_task) is not str: raise TypeError("review_task must be a string")  # 评估目标由调用方显式提供。
    if review_task not in ("clinical_decision", "research_qa"): raise ValueError("invalid review_task")  # 保留临床决策与研究问答两种准则。
    if type(agentic_retrieval) is not bool: raise TypeError("agentic_retrieval must be a boolean")  # 不将字符串或整数当作开关。
    if review_task == "research_qa" and not agentic_retrieval: raise ValueError("research_qa requires agentic_retrieval")  # 非默认评估目标只用于实际启用的证据图。
    if agentic_retrieval:
        if mode != "rag": raise ValueError("agentic_retrieval requires rag mode")  # 证据图用于检索增强问答。
        if type(max_retrieval_rounds) is not int: raise TypeError("max_retrieval_rounds must be an integer")  # 预算不接受布尔值。
        if max_retrieval_rounds < 1: raise ValueError("max_retrieval_rounds must be positive")  # 总预算包含初次检索。
    root = Path(__file__).resolve().parent
    run_mode_name = "agentic_rag" if agentic_retrieval else mode  # 默认名称区分普通RAG和证据图流程。
    run_name = run_name if run_name else f"qa_{task or 'all'}_{run_mode_name}_{model_name}"
    check_output_paths(root / "results", (run_name,))  # 在题目读取及模型／索引构造前检查单组输出。
    
    questions_df, gold_answers = load_mirage_dataset(benchmark_path, task=task)
    available_count = len(questions_df)
    if limit is not None:  # None才表示没有设置上限，0也需要进入检查。
        if type(limit) != int: raise TypeError("limit must be an integer")  # 题数应为整数，不是字符串。
        if limit <= 0: raise ValueError("limit must be positive")  # 整数类型正确后再检查范围。
        questions_df = questions_df.iloc[:limit].copy()  # 必须赋回变量，后面的生成才会使用截取后的表。
    gold_answers = {query_id: gold_answers[query_id] for query_id in questions_df["id"]}  # 与实际选中的题目同步。
    searcher = None
    resources = ExitStack()  # 持有本轮可选数据库连接，覆盖生成器的完整消费过程。
    try:
        if mode == "rag":
            if type(k) != int: raise TypeError("k must be an integer")  # 检索条数必须是整数。
            if k <= 0: raise ValueError("k must be positive")  # 类型正确后，再检查取值范围。
            
            if retrieve_fn is not None and index_path is not None: raise ValueError("Params conflicts")
            
            if retrieve_fn is None:
                if index_path:
                    if method != "bm25": raise ValueError("Unpredicted method.")
                    if evidence_path is not None: raise ValueError("Params confilcts.")
                    manifest_path = index_path.parent / f"{index_path.name}_manifest.json"  # 按约定找到索引旁的身份清单。
                    manifest_bytes = manifest_path.read_bytes()  # 保留原始字节，供读取和计算SHA共用。
                    index_manifest = json.loads(manifest_bytes)  # 将清单转换为字典。
                    if not index_manifest["backend"] == "pyserini.lucene": raise ValueError("Unpredicted backend")
                    if not index_manifest["index_dir_name"] == index_path.name: raise ValueError("Unpredicted index_dir_name")
                    expected_files = {item["name"]: item["size_bytes"] for item in index_manifest["files"]}  # 从清单得到预期文件名及大小。
                    actual_files = {path.name: path.stat().st_size for path in index_path.iterdir() if path.is_file()}  # 从实际目录得到文件名及大小。
                    if expected_files != actual_files: raise ValueError("Non-consistent files list.")
                    
                    searcher = load_lucene_bm25(index_path)
                    if searcher.num_docs != index_manifest["document_count"]: raise ValueError("Unpredicted documents.")
                    retrieve_fn = partial(
                        retrieve_lucene_bm25,
                        searcher=searcher
                    )

                    retrieval_config = {
                        "retrieval_method": "bm25",
                        "evidence_count": searcher.num_docs,
                        "backend": "pyserini.lucene",  # 与清单中的后端名称一致，使用句点。
                        "index_path": str(index_path.resolve()),  # 将索引绝对路径转为可保存的字符串。
                        "index_manifest_path": str(manifest_path.resolve()),  # 记录清单文件路径。
                        "index_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),  # 对已读取的清单字节计算十六进制摘要。
                        "index_manifest": index_manifest,
                        "bm25": {"k1": 0.9, "b": 0.4}
                    }
                else:
                    if evidence_path is None:  # 没有现成检索器时，必须提供语料文件。
                        raise ValueError("evidence_path is required in rag mode")  # 在创建LLM客户端前停止。
                    corpus_df = pd.read_json(evidence_path, lines=True, dtype=False)  # 路径已提供，再读取语料。
                    if corpus_df.empty: raise ValueError("Corpus_df is blank")
                    if any(key not in corpus_df.columns for key in ("id", "text", "source_id", "locator")): raise ValueError("Lack essential keys")
                    if corpus_df["id"].duplicated().any(): raise ValueError("Duplicated ID")
                    if cache_dir is None:
                        cache_dir = root / "cache" / "embeddings"
                    retrieve_fn, retrieval_config = build_retriever(  # 复用已经验收的三种检索构造。
                        method, corpus_df,  # 传入所选方法和实际证据表。
                        config_dir=config_dir,  # 使用已有模型配置目录。
                        cache_dir=cache_dir,  # 使用本次缓存目录。
                        evidence_path=evidence_path,  # 使用实际语料文件固定缓存身份。
                        embedding_model=embedding_model,  # 沿用Embedding配置选择。
                        dense_backend=dense_backend, completed_cache_path=completed_cache_path,  # 显式传入后端与历史缓存。
                        collection_name=collection_name, resources=resources,  # 整批结束时统一关闭连接。
                    )  # 返回的回调会交给现有批量问答函数。
                    evidence_digest = hashlib.sha256()  # 创建文件摘要计算器。
                    with evidence_path.open("rb") as stream:  # 以二进制方式读取实际语料。
                        for block in iter(lambda: stream.read(1024 * 1024), b""):  # 每次读取1MiB，读到空字节停止。
                            evidence_digest.update(block)  # 将每块内容加入同一个摘要。
                    retrieval_config.update({
                        "evidence_path": str(evidence_path.resolve()),
                        "evidence_sha256": evidence_digest.hexdigest(),
                        "evidence_count": len(corpus_df),
                        "cache_path": str(cache_dir.resolve()),
                        "corpus_text": "text",
                    })
                
            if not callable(retrieve_fn):  # 无论回调来自文件构造还是外部传入，都必须可调用。
                raise TypeError("retrieve_fn must be callable")  # 类型不符合调用要求。
            if not isinstance(retrieval_config, dict):  # 运行配置必须能够按字典保存。
                raise TypeError("retrieval_config must be a dictionary")  # 拒绝错误类型。
            if not retrieval_config:  # 字典类型正确后，再检查是否为空。
                raise ValueError("retrieval_config must not be empty")  # 避免缺少检索配置记录。
                
        evidence_control = {  # 同一份参数同时供构图及运行记录使用。
            "enabled": agentic_retrieval,  # 是否启用有限补查。
            "review_task": review_task if agentic_retrieval else None,  # 保存本次实际使用的评估目标。
            "framework": "langgraph" if agentic_retrieval else None,  # 普通RAG不声明使用图。
            "framework_version": version("langgraph") if agentic_retrieval else None,  # 固定实际框架版本。
            "max_retrieval_rounds": max_retrieval_rounds if agentic_retrieval else None,  # 总检索上限，包含初查。
            "rrf_constant": 60 if agentic_retrieval else None,  # 多轮原始排名的融合参数。
            "query_input": "question_only" if agentic_retrieval else None,  # 选项和标准答案不进入证据图。
            "unanswered_policy": "retain_in_denominator_and_score_zero" if agentic_retrieval else None,  # 未作答不伪装成合法选项。
        }
        llm, llm_config = build_llm(config_dir, model_name, env_path=root / ".env")  # 输入检查后构造整批共用的客户端及公开信息。
        evidence_graph = None  # 普通RAG不使用证据图，启用后整批复用同一张图。
        if agentic_retrieval:
            evidence_graph = build_evidence_retrieval_graph(
                retrieve_fn=retrieve_fn,
                llm=llm,
                rrf_constant=evidence_control["rrf_constant"],
                review_task=evidence_control["review_task"],  # 参数与运行记录使用同一取值。
            )
        
        records = iter_question_answers(  # 执行批量问答。
            questions_df,  # 本批题目。
            llm=llm,  # 问答模型客户端。
            mode=mode,  # 问答模式。
            retrieve_fn=retrieve_fn,  # 普通RAG使用的检索器。
            k=k,  # 检索条数。
            evidence_graph=evidence_graph,  # 可选的证据检索图。
            max_retrieval_rounds=max_retrieval_rounds,  # 每题检索预算。
        )
        
        score_fn = partial(evaluate_multiple_choice, questions_df, gold_answers)  # 固定题目和标准答案，回答记录由保存器稍后传入。
        
        source_files = (  # 保存影响本次生成、评分和落盘行为的源码身份。
            "benchmark_data.py",  # 题目读取与标准答案分离。
            "qa_core.py",  # 单题生成及批量迭代。
            "benchmark_eval.py",  # 离线评分规则。
            "run_benchmark_eval.py",  # 本次运行入口。
            "retrieval_results_io.py",  # 流式保存和用量汇总。
            "retrieve_bm25.py"
        )  # 源码均位于项目根目录。
        if method in ("dense", "rrf") and mode == "rag":
            source_files += ("retrieve_core.py", "embedding_index.py", "embedding_cache_io.py", "embedding_adapter.py")  # 固定实际稠密后端和向量来源处理源码。
        if agentic_retrieval:
            source_files += ("evidence_review.py", "query_rewrite.py", "retrieve_rrf.py")  # 补充影响证据图、定向查询及融合行为的源码身份。

        config = {  # 只记录公开配置和实际运行身份。
            "benchmark_path": str(benchmark_path.resolve()),  # 题库文件绝对路径，转字符串供JSON保存。
            "benchmark_sha256": hashlib.sha256(benchmark_path.read_bytes()).hexdigest(),  # 固定本次题库内容。
            **llm_config,  # 展开公共构造函数返回的原有五个配置字段。
            "task": task,  # 指定的子任务；None表示读取所选文件中的全部任务。
            "limit": limit,  # 用户请求的题数上限；None表示不限制。
            "available_count": available_count,  # 应用limit之前的可用题数。
            "selected_count": len(questions_df),  # 实际选中的题数，不直接使用limit。
            "query_subset_ids": questions_df["id"].tolist(),  # 保存实际参评题号及顺序。
            "mode": mode,  # 本轮为无检索还是RAG。
            "k": k if mode == "rag" else None,  # 无检索模式不记录虚假的检索预算。
            "retrieval_config": retrieval_config if mode == "rag" else None,  # 保存检索器公开配置，不保存检索函数对象。
            "evidence_retrieval": evidence_control,  # 记录实际启用状态、预算、融合参数和未作答口径。
            "source_sha256": {  # 按文件名保存各模块的内容指纹。
                filename: hashlib.sha256((root / filename).read_bytes()).hexdigest()  # 计算当前源码文件的SHA-256。
                for filename in source_files  # 依次处理上面列出的五个模块。
            },  # 以后可以核对本次使用的具体实现。
        }  # 随后将此配置交给save_qa_results。
        
        summary = save_qa_results(  # 保存层开始迭代records时，才会逐题触发生成。
        records,  # 直接传生成器。
        score_fn=score_fn,  # 全部记录保存后，再调用你的评分函数。
        config=config,  # 保存公开配置和输入身份。
        run_name=run_name,  # 使用前面确定的名称。
        result_dir=root / "results",  # 沿用项目结果目录。
    )  # 返回包含metrics、generation、latency和per_query的摘要。
        
        return summary
    finally:
        if searcher is not None:
            searcher.close()
        resources.close()  # 即使批量问答失败，也释放已登记的Qdrant连接。

def main_answer_review(config_dir, answers_path, *, model_name, task=None, limit=None, run_name=None, reviews_path=None, benchmark_path=None, use_feedback=True):  # 沿用原入口，反馈开关只控制修订生成时是否提供旧答案和审查。
    from importlib.metadata import version  # 记录实际图框架版本，不读取密钥或环境变量。
    if type(use_feedback) is not bool: raise TypeError("use_feedback must be a boolean")  # 拒绝字符串或整数冒充开关。
    if not use_feedback and reviews_path is None: raise ValueError("disabling revision feedback requires reviews_path")  # 原单纯审查分支没有答案修订反馈可关闭。
    if (reviews_path is None) != (benchmark_path is None): raise ValueError("revision requires both reviews_path and benchmark_path")  # 修订必须同时具备旧审查和离线评分题库。
    root = Path(__file__).resolve().parent
    max_attempts = 2  # 本轮固定总调用预算，同一个值用于编排和公开元数据。
    name_prefix = "answer_revision" if reviews_path is not None else "answer_review"  # 原审查默认名保持，修订使用独立可解释前缀。
    if not use_feedback: name_prefix += "_no_feedback"  # 仅为新增对照区分默认名称，显式run_name仍由下一行优先采用。
    run_name = run_name if run_name else f"{name_prefix}_{task or 'all'}_{model_name}"  # 显式名称优先，不增加必填参数或时间戳。
    check_output_paths(root / "results", (run_name,))  # 提前检查本轮三份输出，单元素元组需要逗号。
    answer_records = []  # 收集原回答记录。
    source_digest = hashlib.sha256()  # 为整份输入文件计算指纹。
    with answers_path.open("rb") as stream:  # 按二进制物理行读取。
        for line in stream:  # 每次取得一行原始字节。
            source_digest.update(line)  # 所有字节都计入文件指纹。
            if line.strip():  # 空白行不作为题目解析。
                answer_records.append(json.loads(line))  # 将这一行解析成字典后加入列表。
    
    if not answer_records:  # 空文件或只有空白行时没有可处理题目。
        raise ValueError("answer records are empty")  # 在构造客户端前拒绝空输入。
    if any(type(record) is not dict for record in answer_records):  # 每行JSON必须是原回答记录字典。
        raise TypeError("each answer record must be a dictionary")  # 在按字段读取前区分记录类型错误。
    if task is not None:  # 只有显式指定任务时才筛选。
        answer_records = [record for record in answer_records if record["task"] == task]  # 保持原顺序，不过滤原回答失败的题。
        if not answer_records:  # 没有匹配题目时停止。
            raise ValueError(f"no answer records for task: {task}")  # 不把零题运行当成完成。
    available_count = len(answer_records)  # 记录任务筛选后、应用数量上限前的题数。
    if limit is not None:  # None表示使用全部选中任务的记录。
        if type(limit) is not int:  # 沿用现有QA入口的题数类型约定。
            raise TypeError("limit must be an integer")  # 类型不符使用TypeError。
        if limit <= 0:  # 整数类型正确后，再检查取值范围。
            raise ValueError("limit must be positive")  # 非正题数使用ValueError。
        answer_records = answer_records[:limit]  # 保留实际要审查的前若干题。
    query_subset_ids = []  # 收集实际选中的题号，供运行配置和重复检查共用。
    for record in answer_records:  # 校验选中记录的标识和原回答状态。
        query_id = record["query_id"]  # 缺少必需字段时保留原生KeyError。
        if type(query_id) is not str:  # 题号应保持原文件中的字符串身份。
            raise TypeError("query_id must be a string")  # 不自动转换或改写题号。
        if not query_id.strip():  # 空字符串及纯空白题号无法可靠关联原记录。
            raise ValueError("query_id is blank")  # 拒绝无效取值。
        original_result = record["result"]  # 原回答状态位于内层结果字典。
        if type(original_result) is not dict:  # 在访问状态字段前确认结果类型。
            raise TypeError("original result must be a dictionary")  # 原失败题也应有包含状态的结果字典。
        if original_result["status"] not in ("ok", "error"):  # error是合法输入，后续由生成器保留跳过记录。
            raise ValueError("invalid original answer status")  # 未知状态不能悄悄算作成功或失败。
        query_subset_ids.append(query_id)  # 保留实际题号及顺序，不修改原记录。
    if len(query_subset_ids) != len(set(query_subset_ids)):  # 每道题只对应一条原回答记录。
        raise ValueError("duplicate query_id in selected answer records")  # 在任何审查调用前拒绝重复题号。

    if reviews_path is not None:  # 仅修订分支复用第二份旧审查文件。
        review_records = []  # 保留全量旧审查，迭代器按选中题号查找。
        review_digest = hashlib.sha256()  # 指纹覆盖整份旧审查原始字节。
        with reviews_path.open("rb") as stream:  # 按物理行读取JSONL，不拆正文Unicode分隔符。
            for line in stream:  # 空白行也计入文件身份。
                review_digest.update(line)  # 与实际读取的同一份字节计算摘要。
                if line.strip(): review_records.append(json.loads(line))  # 不重新运行原审查。
        if not review_records: raise ValueError("review records are empty")  # 空旧审查不能驱动修订。
        if any(type(record) is not dict for record in review_records): raise TypeError("each review record must be a dictionary")  # 所有记录应保留结构化外层信息。
        benchmark_digest = hashlib.sha256(benchmark_path.read_bytes()).hexdigest()  # 固定本轮离线评分题库身份。
        questions_df, gold_answers = load_mirage_dataset(benchmark_path, task=task)  # 继续使用现有公开题库适配器。
        questions_df = questions_df.set_index("id", drop=False, verify_integrity=True).loc[query_subset_ids].reset_index(drop=True)  # 按原回答实际选中题号和顺序取题，不再独立截取前N题。
        gold_answers = {query_id: gold_answers[query_id] for query_id in query_subset_ids}  # gold只留在离线评分回调需要的集合。
        for record, question in zip(answer_records, questions_df.to_dict(orient="records")):  # 在客户端构造前核对同题身份。
            if record["task"] != question["task"] or record["result"]["original_query"] != question["query"] or record["options"] != question["options"]: raise ValueError("saved answer differs from benchmark task, query or options")  # 不对不同题干或选项的结果评分。
        max_revisions = 1  # 本阶段固定最多重新作答一次，与原审查预算分开。

    llm, llm_config = build_llm(  # 整批共用一个客户端，并取得公开配置。
    config_dir,  # 使用调用方指定的配置目录。
    model_name,  # 使用调用方选择的模型配置键。
    env_path=root / ".env",  # 明确指定项目环境文件。
)  # 不再重复读取模型配置或手工创建ChatDeepSeek。

    source_files = (  # 记录本轮实际使用的源码。
    "evidence_review.py",  # 单题审查和批量迭代。
    "run_benchmark_eval.py",  # 本轮入口。
    "retrieval_results_io.py",  # 流式保存和统计。
)  # 在开始审查前计算这些文件的指纹。
    if reviews_path is not None: source_files += ("qa_core.py", "benchmark_data.py", "benchmark_eval.py")  # 修订额外涉及生成、题库读取和评分，完整记录其源码身份。

    config = {  # 保存公开参数和输入身份。
        **llm_config,  # 展开公共函数返回的五个模型配置字段。
        "source_results_path": str(answers_path.resolve()),  # 原回答文件的绝对路径。
        "source_results_sha256": source_digest.hexdigest(),  # 原回答文件的完整内容指纹。
        "task": task,  # 本轮指定的任务，None表示全部。
        "limit": limit,  # 本轮指定的数量上限。
        "available_count": available_count,  # 截取前可用题数。
        "selected_count": len(answer_records),  # 实际选中题数。
        "query_subset_ids": query_subset_ids,  # 实际选中的题号及顺序。
        "review_control": {  # 记录实际启用的图及预算，区别于历史单轮审查。
            "framework": "langgraph",  # 此分支复用已经验收的审查图。
            "framework_version": version("langgraph"),  # 绑定本轮实际安装版本。
            "max_attempts": max_attempts,  # 与传给迭代器的预算完全一致。
            "latency_scope": "graph.invoke wall time per reviewed question",  # 总耗时包括该题所有审查轮次。
        },  # 不改变模型配置键、CLI参数或默认运行名称。
        "source_sha256": {  # 按文件名记录源码指纹。
            filename: hashlib.sha256((root / filename).read_bytes()).hexdigest()  # 计算当前源码内容的SHA-256。
            for filename in source_files  # 遍历本轮使用的三个模块。
        },  # 不放入客户端实例或密钥。
    }  # 随后交给保存函数。

    if reviews_path is not None:  # 复用已有回答和审查结果执行修订评测。
        config.pop("review_control")  # 此分支执行修订图，不把旧单纯审查控制写作本轮实际设置。
        config.update({  # 增量记录两份冻结输入、题库及实际预算。
            "source_review_results_path": str(reviews_path.resolve()),  # 旧审查文件绝对路径。
            "source_review_results_sha256": review_digest.hexdigest(),  # 已读取旧审查的完整SHA。
            "benchmark_path": str(benchmark_path.resolve()),  # 评分使用的公开题库路径。
            "benchmark_sha256": benchmark_digest,  # 题库内容身份。
            "revision_control": {  # 只记录公开设置，不放客户端、环境或gold内容。
                "framework": "langgraph",  # 实际执行已经验收的修订图。
                "framework_version": version("langgraph"),  # 本轮安装版本。
                "use_feedback": use_feedback,  # 记录实际传给生成节点的开关，与历史feedback共同回查实验条件。
                "max_revisions": max_revisions,  # 与修订迭代器实际使用的生成预算保持一致。
                "max_review_attempts": max_attempts,  # 与传给迭代器的每候选审查预算一致。
                "outer_recursion_limit": 2 * max_revisions + 2,  # 沿用已实测通过的外层图步数公式。
                "trigger": "usable initial review with answer_reason_consistent == False",  # 不根据标准答案选择触发题。
                "latency_scope": "graph.invoke wall time per usable-original question",  # 包含零调用题的图路由开销。
            },  # 原单纯审查分支继续使用原review_control。
        })  # 不更改原回答和旧审查文件。
        score_fn = partial(evaluate_multiple_choice, questions_df, gold_answers)
        records = iter_answer_revisions(answer_records, review_records, llm=llm, max_revisions=max_revisions, max_review_attempts=max_attempts, use_feedback=use_feedback)  # 将反馈配置传入批量修订流程。
        return save_answer_revision_results(records, score_fn=score_fn, config=config, run_name=run_name, result_dir= root / "results")
    
    records = iter_answer_reviews(answer_records, llm=llm, max_attempts=max_attempts)  # 创建图批量生成器，调用预算与记录一致。
    return save_answer_review_results(  # 保存函数逐题消费生成器时，才执行审查。
        records,  # 直接传生成器。
        config=config,  # 保存本轮公开配置。
        run_name=run_name,  # 使用前面确定的名称。
        result_dir=root / "results",  # 沿用项目结果目录。
    )  # 返回review、generation和latency摘要。


def main_report_extraction(config_dir, source_dir, *, model_name, limit=None, run_name=None, max_workers=1, judge_model_name="deepseek_v4_pro_report", extraction_path=None, revalidate_path=None, input_mode="image", ocr_model_name="deepseek_ocr", ocr_cache_dir=None):
    """执行报告抽取及LLM判分，并单列作者协议的精确规则对照。"""
    for name, value in (("config_dir", config_dir), ("source_dir", source_dir)):
        if not isinstance(value, (str, Path)):
            raise TypeError(f"{name} must be a string or Path")
    if not isinstance(model_name, str):
        raise TypeError("model_name must be a string")
    if not model_name.strip():
        raise ValueError("model_name is empty")
    if not isinstance(judge_model_name, str):
        raise TypeError("judge_model_name must be a string")
    if not judge_model_name.strip():
        raise ValueError("judge_model_name is empty")
    if extraction_path is not None and not isinstance(extraction_path, (str, Path)):
        raise TypeError("extraction_path must be a string or Path")
    if revalidate_path is not None and not isinstance(revalidate_path, (str, Path)):
        raise TypeError("revalidate_path must be a string or Path")
    if revalidate_path is not None and extraction_path is not None:
        raise ValueError("choose either new grading or offline revalidation")
    if not isinstance(input_mode, str):
        raise TypeError("input_mode must be a string")
    if input_mode not in ("image", "ocr"):
        raise ValueError("input_mode must be image or ocr")
    if not isinstance(ocr_model_name, str):
        raise TypeError("ocr_model_name must be a string")
    if not ocr_model_name.strip():
        raise ValueError("ocr_model_name is empty")
    if ocr_cache_dir is not None and not isinstance(ocr_cache_dir, (str, Path)):
        raise TypeError("ocr_cache_dir must be a string or Path")
    if (input_mode != "image" or ocr_cache_dir is not None) and (extraction_path is not None or revalidate_path is not None):
        raise ValueError("OCR input cannot be combined with extraction reuse or offline revalidation")
    if input_mode != "ocr" and (ocr_cache_dir is not None or ocr_model_name != "deepseek_ocr"):
        raise ValueError("OCR configuration requires OCR input")
    if type(max_workers) is not int:
        raise TypeError("max_workers must be an integer")
    if max_workers < 1:
        raise ValueError("max_workers must be positive")
    if limit is not None:
        if type(limit) is not int:
            raise TypeError("limit must be an integer or None")
        if limit < 1:
            raise ValueError("limit must be positive")
    root = Path(__file__).resolve().parent
    config_dir = Path(config_dir).resolve()
    source_dir = Path(source_dir).resolve()
    default_name = f"medrepbench_grading_{judge_model_name}" if extraction_path is not None else f"medrepbench_image_{model_name}"  # 两种实际工作使用各自的稳定默认名称。
    if input_mode == "ocr":
        default_name = f"medrepbench_ocr_{model_name}"  # 保持可选、稳定的默认名称。
    if revalidate_path is not None:
        default_name = "medrepbench_revalidation"  # 离线操作不借未加载模型命名。
    run_name = run_name if run_name is not None else default_name
    if not isinstance(run_name, str):
        raise TypeError("run_name must be a string")
    if not run_name.strip() or Path(run_name).name != run_name or run_name in (".", ".."):
        raise ValueError("run_name must be a nonempty filename prefix")
    check_output_paths(root / "results", [run_name])  # 在读取数据和创建客户端前保护结果。

    manifest_path = source_dir.parent / "source_manifest.json"
    metadata_path = source_dir / "datasets-meta-zhCN.csv"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    input_sha256 = {str(path): _sha256_file(path) for path in (manifest_path, metadata_path)}
    files_by_path = {entry["path"]: entry for entry in manifest["files"]}
    metadata_record = files_by_path["datasets-meta-zhCN.csv"]
    if input_sha256[str(metadata_path)] != metadata_record["sha256"]:
        raise ValueError("report metadata differs from the source manifest SHA-256")
    reports_df, gold_items, data_info = load_medrepbench_dataset(source_dir, manifest_path)
    available_count = len(reports_df)
    extraction_records = None  # 不传历史文件时沿用原图片抽取。
    source_results_path = revalidate_path if revalidate_path is not None else extraction_path  # 两种复用操作读取同一JSONL合同。
    extraction_reuse = {"enabled": source_results_path is not None}  # 不把历史调用计入新费用。
    if source_results_path is not None:
        source_results_path = Path(source_results_path).resolve()  # 固定本轮实际读取的历史文件路径。
        extraction_bytes = source_results_path.read_bytes()  # 解析和摘要基于同一次读取。
        extraction_records = [json.loads(line) for line in extraction_bytes.decode("utf-8").splitlines() if line.strip()]  # 读取原JSONL，保留全部响应字段。
        _index_report_extractions(reports_df, extraction_records)  # 应用limit前核对原完整集合，避免静默遗漏或跨版本复用。
        extraction_reuse.update({
            "path": str(source_results_path),  # 原始抽取及判分产物位置。
            "sha256": hashlib.sha256(extraction_bytes).hexdigest(),  # 固定本次真正读取的内容。
            "source_record_count": len(extraction_records),  # 区分原文件总量与本轮选中量。
            "scope": "Reuse extraction and reparse stored grading responses; no new model calls" if revalidate_path is not None else "Reuse extraction result and prepared image identity; discard historical grading and timings; count only new grading calls",  # 区分新判分与离线重校验。
        })
        input_sha256[str(source_results_path)] = extraction_reuse["sha256"]  # 历史响应也是本轮评价输入。
    if limit is not None:
        reports_df = reports_df.iloc[:limit].copy()
        gold_items = {report_id: gold_items[report_id] for report_id in reports_df["id"]}
        if extraction_records is not None:
            selected_ids = set(reports_df["id"])  # 按当前报告集合取对应的历史预测。
            extraction_records = [record for record in extraction_records if record["report_id"] in selected_ids]
    selected_readable = int(reports_df["input_status"].eq("ready").sum())
    ocr_config = {"enabled": False}  # 图片直读及离线重校验不创建OCR客户端。
    ocr_profile = None
    if input_mode == "ocr":
        ocr_path = config_dir / "ocr_profiles.json"
        ocr_bytes = ocr_path.read_bytes()  # 解析与来源摘要用同一份公开配置。
        ocr_profile = json.loads(ocr_bytes)[ocr_model_name]
        if ocr_profile["backend"] != "deepseek_ocr":
            raise ValueError("unsupported OCR backend")
        concurrency_limit = ocr_profile["max_concurrency"]  # 服务限制与配置核验日期一起保存。
        if type(concurrency_limit) is not int:
            raise TypeError("OCR max_concurrency must be an integer")
        if concurrency_limit < 1 or max_workers > concurrency_limit:
            raise ValueError("report workers exceed the configured OCR concurrency limit")
        ocr_cache_dir = Path(ocr_cache_dir).resolve() if ocr_cache_dir is not None else root / "cache" / "ocr"
        initial_cache = {}  # 记录运行开始前已存在的选中图缓存。
        for report in reports_df.loc[reports_df["input_status"].eq("ready")].to_dict("records"):
            _, _, path = _ocr_cache_location(report["image_sha256"], ocr_profile, ocr_cache_dir)
            if path.is_file():
                initial_cache[str(path)] = _sha256_file(path)
        ocr_config = {"enabled": True, "model_name": ocr_model_name, "profile": ocr_profile, "config_path": str(ocr_path), "config_sha256": hashlib.sha256(ocr_bytes).hexdigest(), "cache_dir": str(ocr_cache_dir), "initial_cache_sha256": initial_cache, "cache_identity_policy": "ocr_raw_v1: image SHA, backend, endpoint and purpose", "request_policy": "one invocation per uncached ready image; no automatic retries", "usage_scope": "OCR reported tokens are reference-only and separate from extraction/grading tokens; page counts are not an account invoice", "region_policy": "preserve raw OCR text and layout-block positions; region parsing failure does not prevent text extraction"}
        input_sha256[str(ocr_path)] = ocr_config["config_sha256"]
    llm = None  # 仅重判时不创建图片抽取客户端。
    llm_config = None  # 未加载的模型不记录成当前使用的配置。
    if extraction_records is None:
        llm, llm_config = build_llm(config_dir, model_name, env_path=root / ".env")
    judge_llm = None  # 离线重校验不创建任何模型客户端。
    judge_config = None
    if revalidate_path is None:
        judge_llm, judge_config = build_llm(config_dir, judge_model_name, env_path=root / ".env")

    config = {
        "task": "medrepbench_objective_extraction",
        "dataset_format": "medrepbench",
        "source_dir": str(source_dir),
        "source_manifest": str(manifest_path),
        "data_info": data_info,
        "available_report_count": available_count,
        "selected_report_count": len(reports_df),
        "selected_readable_count": selected_readable,
        "report_subset_ids": reports_df["id"].tolist(),
        "benchmark_scope": "Selected author Laboratory reports with nonempty items; unavailable source images retained; no train/dev/test split is asserted",
        "max_workers": max_workers,
        "result_order": "input",
        "llm": llm_config,
        "report_input": input_mode if extraction_records is None else "reused_extraction",  # 来源复用不声称新图像处理。
        "ocr": ocr_config,
        "extraction_reuse": extraction_reuse,  # 原预测身份与本次新增模型成本分开。
        "grading": None if revalidate_path is not None else {"model_name": judge_model_name, **judge_config, "call_scope": "one grading invocation after each successful extraction, including empty predicted item lists"},
        "revalidation": {"enabled": revalidate_path is not None, "policy": REPORT_GRADE_NORMALIZATION_POLICY, "source_results_path": str(source_results_path) if revalidate_path is not None else None},  # 原响应身份由input_sha256固定。
        "image_input": {"detail": "high", "client_transform": "none", "mime_source": "decoded file content"},
        "evaluation": {
            "llm_grading": True,
            "primary_protocol": "project-defined per-reference-item LLM field judgments over complete predictions",
            "author_protocol_comparison": "MedRepBench objective normalization, top-gold-count truncation and greedy name matching; reported separately",
            "groups": ["all_reports", "readable_reports"],
        },
        "input_sha256": input_sha256,
        "source_sha256": {
            name: _sha256_file(root / name)
            for name in ("benchmark_data.py", "benchmark_eval.py", "report_extraction.py", "qa_core.py", "retrieval_results_io.py", "run_benchmark_eval.py")
        },
    }
    if input_mode == "ocr":
        config["image_input"] = {"client_transform": "none", "mime_source": "decoded file content", "encoding": "original bytes via multipart upload"}  # OCR未发送视觉detail参数。
    execution_mode = "复用抽取，仅执行判分" if extraction_records is not None else "图片抽取后判分"  # 终端明确本轮调用范围。
    if input_mode == "ocr":
        execution_mode = "OCR缓存或单次识别→完整原文抽取→LLM判分"
    if revalidate_path is not None:
        execution_mode = "离线重校验原判分响应，零模型调用"
    print(f"读取{len(reports_df)}份报告；可读{selected_readable}份；来源不可读{len(reports_df) - selected_readable}份；并发{max_workers}；{execution_mode}。", flush=True)
    score_fn = partial(evaluate_medrepbench_extraction, reports_df, gold_items, grading_method="llm")
    author_score_fn = partial(evaluate_medrepbench_extraction, reports_df, gold_items, grading_method="author")
    with ExitStack() as clients:  # 消费完整个流式迭代器之后才关闭共用客户端。
        ocr_fn = None
        if input_mode == "ocr":
            api_key = os.environ.get("DEEPSEEK_API_KEY")  # build_llm已沿用现有项目环境加载方式。
            if not api_key or not api_key.strip():
                raise ValueError("DEEPSEEK_API_KEY is not configured")
            client = clients.enter_context(httpx.Client())  # 默认不自动重试，可由报告线程共用连接池。
            ocr_fn = partial(_cached_report_ocr, client=client, api_key=api_key, config=ocr_profile, cache_dir=ocr_cache_dir, producer_run=run_name)
        if revalidate_path is not None:
            records = iter_report_revalidations(reports_df, extraction_records, gold_items=gold_items, max_workers=max_workers)  # 同一保存器记录零新增模型用量。
        else:
            def grading_fn(report_id, predicted_items):
                return grade_report_extraction(gold_items[report_id], predicted_items, llm=judge_llm)

            records = iter_report_extractions(reports_df, llm=llm, max_workers=max_workers, grading_fn=grading_fn, extraction_records=extraction_records, input_mode=input_mode, ocr_fn=ocr_fn)
        clients.callback(records.close)  # 保存中断时先回收任务，再关闭仍被工作线程使用的客户端。
        return save_report_extraction_results(records, score_fn=score_fn, author_score_fn=author_score_fn, config=config, run_name=run_name, result_dir=root / "results")


if __name__ == "__main__":
    root = Path(__file__).resolve().parent

    parser = argparse.ArgumentParser()
    parser.add_argument("--method", choices=["dense", "bm25", "rrf"], default="bm25") # 指定检索方法
    parser.add_argument("--cache", type=Path, default=root / "cache" / "embeddings") # 指定缓存文件路径
    parser.add_argument("--config", type=Path, default=root / "configs") # 指定配置文件路径
    parser.add_argument("--data-dir", type=Path, default=root / "data" / "external" / "nfcorpus" / "prepared" / "nfcorpus" ) # 指定数据文件路径
    parser.add_argument("--dataset-format", choices=["beir", "fdarxbench", "medrepbench"], default="beir", help="数据布局；medrepbench使用--data-dir指定原件source目录")  # 报告布局显式进入字段抽取。
    parser.add_argument("--split-manifest", type=Path, default=None, help="原生benchmark预先冻结的项目划分清单")  # 不在评测中重新分组。
    parser.add_argument("--embedding-model", choices=["bge_small", "qwen3_8b"], default="bge_small")
    parser.add_argument("--dense-backend", choices=["numpy", "qdrant"], default="numpy", help="Dense或RRF的稠密检索后端；原命令默认保持NumPy")  # 方法与存储后端分别选择。
    parser.add_argument("--completed-cache", type=Path, default=None, help="显式复用包含manifest.json和vectors.npy的完整历史文档缓存目录")  # 不改变原--cache父目录的含义。
    parser.add_argument("--collection", default=None, help="Qdrant集合名；默认数据目录名加Embedding配置名")  # 可选稳定默认名称，不附加时间戳。
    parser.add_argument("--compare-dense-backends", action="store_true", default=False, help="同进程比较NumPy和Qdrant，复用同一批查询向量")  # 使用原评分与保存器。
    parser.add_argument("--split", choices=["dev", "train", "test", "heldout"], default="dev") # heldout仅用于显式原生数据协议，BEIR读取仍检查原有划分。
    parser.add_argument("--rewrite-results", type=Path, default=None) # 改写结果路径
    parser.add_argument("--run-name") # 指定本次结果名称
    
    parser.add_argument("--benchmark", type=Path, default=None) # QA 题库路径，同时决定是否进入 QA 分支
    parser.add_argument("--answer-results", type=Path, default=None, help="审查或修订已保存的回答JSONL")  # 原回答路径继续沿用现有参数。
    parser.add_argument("--review-results", type=Path, default=None, help="复用已保存的审查JSONL执行答案修订")  # 第二份输入存在时才进入新增修订分支。
    parser.add_argument("--extraction-results", type=Path, default=None, help="MedRepBench复用历史抽取JSONL，仅执行新的字段判分")  # 原入口增量支持重判，不新增运行脚本。
    parser.add_argument("--revalidate-results", type=Path, default=None, help="MedRepBench离线重校验已保存判分响应，不调用模型")  # 与新判分明确区分。
    parser.add_argument("--report-input", choices=["image", "ocr"], default="image", help="报告字段输入：图片直读，或OCR原文；默认图片直读")  # 增量选择输入路径。
    parser.add_argument("--ocr-model-name", default="deepseek_ocr", help="OCR服务公开配置键，不代表可选择的底座权重版本")  # 沿用model-name命名风格。
    parser.add_argument("--ocr-cache", type=Path, default=None, help="OCR原响应缓存目录，默认项目cache/ocr")  # 不复用embedding缓存参数。
    parser.add_argument("--no-revision-feedback", dest="use_feedback", action="store_false", default=True, help="在答案修订分支重新作答时不提供原答案和审查反馈")  # 不传时保持原行为，传入此标志才将开关设为False。
    parser.add_argument("--model-name", default="deepseek_flash") # 选择已有 LLM 配置
    parser.add_argument("--judge-model-name", default="deepseek_v4_pro", help="说明书问答或报告字段的独立判分模型配置")  # 沿用既有模型配置文件。
    parser.add_argument("--context-mode", choices=["retrieved", "full_label"], default=None, help="在FDARxBench中启用开放式问答，选择检索段落或全部非空说明书段落")  # 不传时保留原检索评测。
    parser.add_argument("--task", default=None) # 选择子任务，例如 pubmedqa, 默认读取全部任务
    parser.add_argument("--limit", type=int, default=None) # 可选题数上限，默认处理全部选中题目
    parser.add_argument("--workers", type=int, default=1, help="每组同时处理的题目或报告数，默认1；用于原生说明书QA和报告抽取")  # 单条输入内部执行顺序保持。
    parser.add_argument("--mode", choices=["closed_book", "rag"], default="closed_book")
    
    parser.add_argument("--evidences", type=Path, default=None)  # 指定RAG实际检索的证据文件。
    parser.add_argument("--k", type=int, default=32)  # 指定每题送入生成阶段的检索条数。
    parser.add_argument("--index", type=Path, default=None)
    parser.add_argument("--agentic-retrieval", action="store_true", default=False, help="在RAG问答中启用证据评估和有限补查")  # 不传时保持原单次检索。
    parser.add_argument("--max-retrieval-rounds", type=int, default=2, help="证据图允许的总检索轮数，包含初查，默认2")  # 只在启用证据图时使用。
    parser.add_argument("--review-task", choices=["clinical_decision", "research_qa", "label_qa"], default="clinical_decision", help="证据评估目标：临床决策、文献研究或说明书问答")  # 与选择题库子任务的--task分开。
    
                            
    args = parser.parse_args()
    dense_options = args.dense_backend != 'numpy' or args.completed_cache is not None or args.collection is not None  # 默认值不改变历史其他任务。
    if args.compare_dense_backends and (args.method != 'dense' or args.dataset_format != 'beir' or any(value is not None for value in (args.benchmark, args.answer_results, args.rewrite_results, args.context_mode, args.index))):  # 对照只改变存储后端。
        parser.error('--compare-dense-backends requires BEIR dense retrieval without QA, Lucene or query rewriting')
    if dense_options and (args.dataset_format != 'beir' or args.method not in ('dense', 'rrf') or args.answer_results is not None or args.index is not None or (args.benchmark is not None and args.mode != 'rag')):  # 防止新增参数被无关分支静默忽略。
        parser.error('Dense backend options require BEIR dense/rrf retrieval or corpus-based RAG')
    if args.collection is not None and args.dense_backend != 'qdrant' and not args.compare_dense_backends:  # 只有数据库组使用集合名。
        parser.error('--collection requires --dense-backend qdrant or --compare-dense-backends')
    report_extraction = args.dataset_format == "medrepbench"
    if not report_extraction and (args.report_input != "image" or args.ocr_cache is not None or args.ocr_model_name != "deepseek_ocr"):
        parser.error("OCR parameters require --dataset-format medrepbench")
    if args.report_input == "ocr" and (args.extraction_results is not None or args.revalidate_results is not None):
        parser.error("--report-input ocr cannot be combined with saved extraction reuse")
    if args.report_input != "ocr" and (args.ocr_cache is not None or args.ocr_model_name != "deepseek_ocr"):
        parser.error("OCR configuration requires --report-input ocr")
    if args.extraction_results is not None and not report_extraction:
        parser.error("--extraction-results requires --dataset-format medrepbench")  # 其他任务不接受报告抽取结果。
    if args.revalidate_results is not None and not report_extraction:
        parser.error("--revalidate-results requires --dataset-format medrepbench")
    if args.revalidate_results is not None and args.extraction_results is not None:
        parser.error("--revalidate-results and --extraction-results cannot be used together")
    if args.workers < 1: parser.error("--workers must be positive")  # 在任何输出或客户端构造前拒绝无效并发数。
    if args.workers != 1 and not (report_extraction or (args.dataset_format == "fdarxbench" and args.context_mode is not None and args.answer_results is None)):
        parser.error("--workers requires FDARxBench label QA or MedRepBench report extraction")  # 只接入已支持并发的执行层。
    if args.context_mode is not None and args.dataset_format != "fdarxbench":  # 原选择题不使用原生说明书材料模式。
        parser.error("--context-mode requires --dataset-format fdarxbench")  # 在读取数据或构造客户端前拒绝冲突。
    if report_extraction:
        if any(value is not None for value in (args.benchmark, args.answer_results, args.review_results, args.split_manifest, args.rewrite_results, args.evidences, args.index, args.task, args.context_mode)) or args.agentic_retrieval:
            parser.error("MedRepBench report extraction uses --data-dir without QA, retrieval or split inputs")
        if args.split != "dev" or args.mode != "closed_book":
            parser.error("MedRepBench report extraction does not use --split or --mode; leave their shared defaults unchanged")
    elif args.dataset_format != "beir" or args.split_manifest is not None:  # 原生检索及问答共用明确的数据和划分参数。
        if args.benchmark is not None or args.answer_results is not None:
            parser.error("FDARxBench uses --data-dir and --split-manifest, without --benchmark or --answer-results")  # 避免把原生文件送入选择题读取器。
        if args.dataset_format == "beir" or args.split_manifest is None:
            parser.error("FDARxBench requires --dataset-format fdarxbench and --split-manifest")  # 两个参数共同明确原件与划分。
    if args.review_task == "research_qa" and not args.agentic_retrieval:
        parser.error("--review-task research_qa requires --agentic-retrieval")  # 避免非默认评估目标被静默忽略。
    native_label_graph = args.dataset_format == "fdarxbench" and args.context_mode == "retrieved"  # 原生标签图不使用选择题benchmark路径。
    if args.review_task == "label_qa" and not (args.agentic_retrieval and native_label_graph):
        parser.error("--review-task label_qa requires FDARxBench retrieved context and --agentic-retrieval")  # 标签标准仅用于实际启用的标签图。
    if args.agentic_retrieval and (not (args.benchmark is not None or native_label_graph) or args.answer_results is not None or args.mode != "rag"):
        parser.error("--agentic-retrieval requires rag mode and either --benchmark or FDARxBench retrieved context, without --answer-results")  # 在创建客户端或加载索引前拒绝分支冲突。
    if args.agentic_retrieval and native_label_graph and args.review_task != "label_qa":
        parser.error("FDARxBench agentic retrieval requires --review-task label_qa")  # 不将默认临床提示静默用于说明书。
    if not args.use_feedback and args.review_results is None:  # 关闭反馈只对复用旧审查的修订分支有意义。
        parser.error("--no-revision-feedback requires --review-results")  # 在构造客户端或创建输出前拒绝无效参数组合。
    if args.review_results is not None and (args.answer_results is None or args.benchmark is None):  # 修订使用原回答、旧审查和公开评分题库三份输入。
        parser.error("--review-results requires --answer-results and --benchmark")  # 在创建客户端或写文件前拒绝不完整参数。
    if args.review_results is None and args.answer_results is not None and args.benchmark is not None:  # 原单纯审查与直接题库生成的旧互斥关系保持。
        parser.error("--answer-results and --benchmark cannot be used together")  # 显示参数用法并以标准命令行错误退出。

    method = args.method
    cache_dir = args.cache
    config_dir = args.config
    embedding_model = args.embedding_model
    data_dir =  args.data_dir
    split = args.split
    rewrite_results_path = args.rewrite_results
    run_name = args.run_name
    index_path = args.index
    
    benchmark = args.benchmark
    answer_results_path = args.answer_results  # 保留Path或None，后续据此选择审查分支。
    model_name = args.model_name
    task = args.task
    limit = args.limit
    mode = args.mode
    
    if report_extraction:
        summary = main_report_extraction(config_dir, data_dir, model_name=model_name, limit=limit, run_name=run_name, max_workers=args.workers, judge_model_name=args.judge_model_name, extraction_path=args.extraction_results, revalidate_path=args.revalidate_results, input_mode=args.report_input, ocr_model_name=args.ocr_model_name, ocr_cache_dir=args.ocr_cache)
        summary_keys = ["metrics", "author_protocol_metrics", "generation", "normalization", "input_processing", "latency"]  # 同时显示格式层处理，避免误解为模型提分。
        if args.revalidate_results is not None:
            summary_keys.append("revalidation")
        if args.report_input == "ocr":
            summary_keys.append("ocr")  # OCR页数／参考用量不混入聊天模型token。
        print(json.dumps({key: summary[key] for key in summary_keys}, ensure_ascii=False, indent=2))
    elif answer_results_path is not None:
        summary = main_answer_review(config_dir, answer_results_path, model_name=model_name, task=task, limit=limit, run_name=run_name, reviews_path=args.review_results, benchmark_path=benchmark, use_feedback=args.use_feedback)  # 沿用原入口并转交命令行布尔值。
        summary_keys = ("original_metrics", "metrics", "comparison", "revision", "generation", "latency") if args.review_results is not None else ("review", "generation", "latency")  # 修订显示前后评分，原审查显示字段保持。
        print(json.dumps({key: summary[key] for key in summary_keys}, ensure_ascii=False, indent=2))  # 逐题原始内容仍由保存函数写入JSONL。
    elif args.context_mode is not None:  # 在同一QA入口启用原生标签问答，不新增运行脚本。
        if rewrite_results_path is not None: parser.error("FDARxBench label QA does not use --rewrite-results")  # 当前对照只改变材料提供方式。
        summary = main_qa(  # 复用已有客户端构造、输出保护和流式保存。
            config_dir, None, model_name=model_name, mode=mode, task=task, limit=limit, run_name=run_name,  # 不伪造选择题benchmark路径。
            method=method, evidence_path=args.evidences, index_path=index_path, k=args.k,  # 原生分支会检查其他语料入口冲突。
            agentic_retrieval=args.agentic_retrieval, review_task=args.review_task,  # 不把旧证据图静默套入标签任务。
            max_retrieval_rounds=args.max_retrieval_rounds,  # 一轮对照与两轮补查使用同一个入口。
            max_workers=args.workers,  # 两个实验进程分别限制自己的题目并发数。
            dataset_format=args.dataset_format, data_dir=data_dir, split=split, split_manifest=args.split_manifest,  # 绑定固定作者原件与项目划分。
            context_mode=args.context_mode, judge_model_name=args.judge_model_name,  # 两组分别记录材料方式与独立判分模型。
        )  # 实际调用仅在保存器消费生成器时发生。
        print(json.dumps({key: summary[key] for key in ("metrics", "generation", "latency")}, ensure_ascii=False, indent=2))  # 逐题原始结果仍保存在JSONL。
    elif benchmark:
        summary = main_qa(  # 调用已经完成的QA入口。
                    config_dir,  # 公开配置目录，已经由argparse转换为Path。
                    benchmark,  # 实际选择的QA题库路径。
                    model_name=model_name,  # 选择模型配置。
                    mode=mode,  # 选择闭卷或检索增强问答模式。
                    task=task,  # None表示读取题库内全部任务。
                    limit=limit,  # None表示不限制题数。
                    run_name=run_name,  # 原样传入，由main_qa处理默认名称。
                    method=method,
                    evidence_path=args.evidences,
                    cache_dir=cache_dir,
                    embedding_model=embedding_model,
                    dense_backend=args.dense_backend, completed_cache_path=args.completed_cache, collection_name=args.collection,  # 选择题RAG复用同一后端构造。
                    k=args.k,
                    index_path=index_path,
                    agentic_retrieval=args.agentic_retrieval,
                    max_retrieval_rounds=args.max_retrieval_rounds,
                    review_task=args.review_task,  # 将命令行选择转交QA入口。
                )  # 返回评分、用量、耗时及逐题评分。
        print(json.dumps({key: summary[key] for key in ("metrics", "generation", "latency")}, ensure_ascii=False, indent=2))  # 显示QA评分、用量和耗时，逐题详情保存在文件中。
        
    else:        
        summary = main(
            method,
            config_dir,
            data_dir,
            split,
            cache_dir,
            run_name,
            embedding_model=embedding_model,
            rewrite_path=rewrite_results_path,
            dataset_format=args.dataset_format,  # 原有默认BEIR保持不变。
            split_manifest=args.split_manifest,  # 原生布局明确传递冻结清单。
            dense_backend=args.dense_backend, completed_cache_path=args.completed_cache, collection_name=args.collection,  # 不修改已有缓存和方法参数的名称。
            compare_dense_backends=args.compare_dense_backends,  # 对照由同一入口执行两组完整题目。
            )

        if args.compare_dense_backends:  # 两组共享查询向量，分别显示真实指标。
            print(json.dumps({backend: item['metrics'] for backend, item in summary.items()}, ensure_ascii=False, indent=2))
        elif rewrite_results_path is None:  # 原模式返回一个摘要。
            print(summary["metrics"])  # 沿用原来的指标输出。
        else:  # 改写模式返回两个组的摘要。
            print(json.dumps({variant: item["metrics"] for variant, item in summary.items()}, ensure_ascii=False, indent=2))  # 分别打印两组指标。
