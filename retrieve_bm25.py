import re
import json
import numpy as np
import pandas as pd  # 范围索引接收与现有构建函数一致的证据表。
from pathlib import Path
from rank_bm25 import BM25Okapi

def tokenize(text):
    pattern = r"[a-z]+|\d+(?:\.\d+)?"
    return re.findall(pattern, text.lower())

def build_bm25(evidences, *, k1=1.5, b=0.75, epsilon=0.25):
    texts = evidences['text'].to_list()
    corpus = list()
    for text in texts:
        if text == None: raise ValueError("证据正文为空")
        tokenize_text = tokenize(text)
        corpus.append(tokenize_text)
    if not corpus:
        raise ValueError("空语料")
    if not any(corpus):
        raise ValueError("所有正文都没有词项")
    results = BM25Okapi(corpus, k1=k1, b=b, epsilon=epsilon)
    if results.corpus_size != len(corpus): raise ValueError
    return results

def retrieve_bm25(query, k, *, bm25_index, evidences):
    if type(k) is not int or k <= 0: raise ValueError("k 必须为正整数")
    query_tokens = tokenize(query)
    scores = bm25_index.get_scores(query_tokens)
    order = np.argsort(-scores, kind="stable") # 稳定排序，对负分数排序相当于原分数降序
    results = list()
    for index in order[:k]:
        evidence = evidences.iloc[index]
        result = {
            "id": evidence['id'],
            "score": scores[index],
            "source_id": evidence['source_id'],
            "locator": evidence['locator'],
            "text": evidence['text']
        }
        results.append(result)
    return results

def build_bm25_by_source(evidences, *, k1=1.5, b=0.75, epsilon=0.25):  # 每个来源分别计算BM25词频统计，避免不同产品混入同一候选范围。
    if not isinstance(evidences, pd.DataFrame): raise TypeError("evidences must be a DataFrame")  # 不把记录列表误当成证据表。
    if evidences.empty: raise ValueError("evidences is empty")  # 没有正文时不建立空索引集合。
    for field in ("id", "text", "source_id", "locator"):  # 保留现有检索结果依赖的四个字段。
        if field not in evidences: raise KeyError(field)  # 缺字段保留明确的键错误。
    if evidences["id"].duplicated().any(): raise ValueError("duplicate evidence id")  # 同一证据不能同时代表两份正文。
    for source_id in evidences["source_id"]:  # 来源键用于后续的严格范围选择。
        if type(source_id) is not str: raise TypeError("source_id must be a string")  # 不隐式转换产品标识。
        if not source_id.strip(): raise ValueError("source_id is blank")  # 空范围不能回退为全库。
    indexes = dict()
    for source_id, source_evidences in evidences.groupby("source_id", sort=False):  # 每次取一个来源ID及其证据表。
        bm25_index = build_bm25(source_evidences, k1=k1, b=b, epsilon=epsilon)
        indexes[source_id] = {
            "evidences": source_evidences,  # 该说明书的段落表。
            "bm25_index": bm25_index,      # 这些段落对应的BM25索引。
            }
    return indexes  # 返回全部来源的索引集合。


def retrieve_bm25_by_source(query, k, *, source_id, indexes):  # 仅在指定来源内调用既有BM25检索。
    if type(query) is not str: raise TypeError("query must be a string")  # 查询保持原文本类型。
    if not query.strip(): raise ValueError("query is blank")  # 拒绝没有检索内容的输入。
    if type(k) is not int: raise TypeError("k must be an integer")  # bool不作为条数。
    if k <= 0: raise ValueError("k must be positive")  # 条数须为正。
    if type(source_id) is not str: raise TypeError("source_id must be a string")  # 范围键不做类型转换。
    if not source_id.strip(): raise ValueError("source_id is blank")  # 不使用缺失产品身份启动检索。
    if type(indexes) is not dict: raise TypeError("indexes must be a dictionary")  # 索引集合按来源标识查找。
    index = indexes[source_id]
    
    return retrieve_bm25(query, k, bm25_index=index["bm25_index"], evidences=index["evidences"])

def load_lucene_bm25(index_path, *, k1=0.9, b=0.4):
    index_dir = Path(index_path)
    if not index_dir.exists(): raise FileNotFoundError("Index-dir not found.")
    if not index_dir.is_dir(): raise NotADirectoryError("Index-dir is not a directory.")
    
    from pyserini.search.lucene import LuceneSearcher
    searcher = LuceneSearcher(str(index_dir))
    searcher.set_bm25(k1, b)
    return searcher

def retrieve_lucene_bm25(query, k, *, searcher):
    if not type(query) == str: raise TypeError("Query is not str.")
    if not query.strip(): raise ValueError("Query is empty.")  # 拒绝空字符串以及只有空格、换行的问题。
    if not type(k) == int: raise TypeError("K is not int.")
    if k <= 0: raise ValueError(f"Expected k positive int, but got {k}")

    hits = searcher.search(query, k=k)
    records = list()
    for hit in hits:
        document = json.loads(searcher.doc(hit.docid).raw())
        record = {
            "id": hit.docid,
            "score": float(hit.score),
            "text": document["contents"],
            "source_id": f"pubmed:{document["PMID"]}",
            "locator": f"MedRAG/pubmed | {document['id']} | contents"
        }
        records.append(record)
    return records
        
    
    