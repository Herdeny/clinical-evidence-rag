import numpy as np

def retrieve(query, k, *, embedding_model, evidences, embeddings):
    if type(k) is not int or k <= 0: raise ValueError("k 必须为正整数")
    query_embedding = embedding_model.embed_query(query)
    scores = np.matmul(embeddings, query_embedding)
    rank = np.argsort(scores)
    top_indices = rank[-k::][::-1]
    
    hits = list()
    for rank, index in enumerate(top_indices):
        card = evidences.iloc[index]
        hits.append({
            'id': card['id'],
            'score': scores[index],
            'source_id': card['source_id'],
            'locator': card['locator'],
            'text': card['text']
        })
    return hits


def retrieve_qdrant(query, k, *, embedding_model, client, collection_name, exact=True, query_filter=None):
    """使用相同查询编码接口检索Qdrant，并返回原有证据格式。"""
    from qdrant_client import models  # 选择该后端时才需要Qdrant依赖。

    if not isinstance(query, str):  # 查询内容与查询类型分开校验。
        raise TypeError('query must be a string')
    if not query.strip():  # 空查询不调用模型。
        raise ValueError('query must not be blank')
    if type(k) is not int:  # 不把布尔值或浮点数作为条数。
        raise TypeError('k must be an integer')
    if k <= 0:  # 请求条数必须为正。
        raise ValueError('k must be positive')
    if not isinstance(collection_name, str):  # 集合名称不是文件路径或客户端对象。
        raise TypeError('collection_name must be a string')
    if not collection_name.strip():  # 不向默认或空名称集合回退。
        raise ValueError('collection_name must not be blank')
    if type(exact) is not bool:  # 精确检索是显式控制变量。
        raise TypeError('exact must be a boolean')
    if query_filter is not None and not isinstance(query_filter, models.Filter):  # 过滤使用SDK的结构化条件，不接受提示词。
        raise TypeError('query_filter must be a Qdrant Filter or None')

    query_embedding = embedding_model.embed_query(query)
    response = client.query_points(
        collection_name,
        query=query_embedding,
        limit=k,
        search_params=models.SearchParams(exact=exact),
        query_filter=query_filter,
        with_payload=True,
        with_vectors=False
    )
    hits = list()
    for _, point in enumerate(response.points):
        payload = point.payload
        hits.append({
            "id": payload["id"],  # 返回原证据ID，供引用和评测使用。
            "score": float(point.score),  # 当前查询与该文档的点积得分。
            "source_id": payload["source_id"],  # 保留来源身份。
            "locator": payload["locator"],  # 保留原文定位。
            "text": payload["text"],  # 返回原证据正文。
        })

    return hits
