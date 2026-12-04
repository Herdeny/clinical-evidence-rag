from os import wait

from tqdm import tqdm
from embedding_cache_io import DocumentEmbeddingCache

def prepare_document_embeddings(
    evidences, embedding_model, *, evidence_path, cache_dir, chunk_size=512, # 512 是一次保存进度的证据条数，模型的 batch_size是 GPU 每次前向处理的条数，即使一次提交 512 条，GPU 每次仍只处理 batch_size 条
    dimension=384
):
    if not type(chunk_size) is int or chunk_size <= 0: raise ValueError("chunk_size should be positive int")
    with DocumentEmbeddingCache(
        evidences, embedding_model,
        evidence_path=evidence_path,
        cache_dir=cache_dir,
        dimension=dimension
    ) as cache:
        if cache.is_complete:
            embeddings = cache.load()
        else:
            start = cache.completed_rows
            total = cache.total_rows
            for index in tqdm(range(start, total, chunk_size)):
                end = min(chunk_size + index, total)
                texts = evidences.iloc[index:end]["text"].to_list()
                vectors = embedding_model.embed_documents(texts) # embed_documents 与其他的 embed_query 等有何不同？ # docunments 是多条正文组成的列表，输出多个向量组成的列表，而 query 是一条查询字符串输出一个向量
                cache.write_batch(index, vectors) # cache 既然是原文文本块，为什么要写回去？ write_batch是什么函数？ # write_batch 是自定义函数，负责检查向量形状、数值、归一化情况，写入磁盘上的向量矩阵后，更新成功保存的行数
                print(f"已缓存 {cache.completed_rows}/{cache.total_rows} 条 ({round((cache.completed_rows/cache.total_rows) * 100)}%)")
            embeddings = cache.finish() # 返回值是什么？ # 返回值是全部证据的完整向量矩阵，类型为只读的np.memamp，数值类型为 float32
        cache_info = cache.info
        return embeddings, cache_info


def _prepare_qdrant_inputs(evidences, embeddings, *, collection_name, cache_info, batch_size):
    """核对矩阵、证据及缓存身份，生成可序列化的点ID和payload。"""
    import hashlib  # 内容摘要将集合与实际输入绑定。
    import json  # Qdrant的payload必须可按JSON保存。
    from pathlib import Path  # 显式读取已经选定的缓存清单。
    from uuid import NAMESPACE_URL, uuid5  # 将任意原始证据ID稳定映射成Qdrant接受的UUID。
    import numpy as np  # 仅检查已有矩阵，不加载模型。
    from embedding_cache_io import _file_sha256, _json  # 复用原缓存的摘要和稳定序列化规则。

    if not isinstance(collection_name, str):  # 类型错误与内容错误分别处理。
        raise TypeError('collection_name must be a string')
    if not collection_name.strip():  # 空集合名不能代表一个可复用索引。
        raise ValueError('collection_name must not be blank')
    if type(batch_size) is not int:  # bool也不作为批大小。
        raise TypeError('batch_size must be an integer')
    if batch_size <= 0:  # 正整数才能用于批次步长。
        raise ValueError('batch_size must be positive')
    if not isinstance(cache_info, dict):  # 缓存信息沿用原接口的字典。
        raise TypeError('cache_info must be a dictionary')
    if not isinstance(embeddings, np.ndarray):  # np.memmap也是ndarray，允许只读磁盘映射。
        raise TypeError('embeddings must be a NumPy array')
    if embeddings.ndim != 2 or not len(embeddings) or embeddings.shape[1] == 0:  # 每条证据必须对应一个非空向量。
        raise ValueError('embeddings must be a nonempty two-dimensional matrix')
    if embeddings.dtype != np.dtype('float32'):  # 不在数据库迁移时悄悄改变向量精度。
        raise ValueError('embeddings must use float32')
    required = {'id', 'text', 'source_id', 'locator'}  # 保留现有检索器依赖的证据字段。
    if not required <= set(evidences.columns):  # 缺字段时不生成不完整的引用记录。
        raise ValueError('evidences must contain id, text, source_id and locator')
    if len(evidences) != len(embeddings) or not evidences['id'].is_unique:  # 不允许行对应错位或重复证据ID。
        raise ValueError('Evidence rows must match vectors and have unique IDs')
    payloads = evidences.to_dict(orient='records')  # 保留实际语料的全部字段，包括后续过滤所需元数据。
    for payload in payloads:  # 每条payload都保留原始业务ID和定位。
        for key in ('id', 'text', 'source_id'):  # 这些字段在当前证据接口中是非空字符串。
            if not isinstance(payload[key], str):  # 不将缺失值或对象强制转成字符串。
                raise TypeError(f'Evidence {key} must be a string')
            if not payload[key].strip():  # 空正文或空来源不能构成有效证据。
                raise ValueError(f'Evidence {key} must not be blank')
        if not isinstance(payload['locator'], (str, dict)):  # 兼容原来的文本定位和结构化定位。
            raise TypeError('Evidence locator must be a string or dictionary')
    payload_text = _json(payloads)  # NaN或无法JSON序列化的元数据保留原生异常。
    manifest_path = Path(cache_info['manifest_path']).resolve()  # 同时支持原缓存接口和只读复用接口。
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))  # 不信任脱离原件的手填维度信息。
    identity = manifest['identity']  # 此处读取的是历史文档编码身份。
    fingerprint = hashlib.sha256(_json(identity).encode('utf-8')).hexdigest()  # 使用与原缓存相同的指纹算法。
    if manifest['status'] != 'complete' or manifest['completed_rows'] != len(evidences):  # 不导入半成品矩阵。
        raise ValueError('Qdrant import requires a completed document cache')
    if fingerprint != cache_info['fingerprint'] or embeddings.shape != (identity['rows'], identity['dimension']):  # 核对来源身份和维度。
        raise ValueError('Cache identity does not match the import request')
    row_digest = hashlib.sha256()  # 标题等额外元数据不影响原文档编码身份。
    for payload in payloads:  # 正文和ID的顺序必须与原矩阵一致。
        row_digest.update((_json([payload['id'], payload['text']]) + '\n').encode('utf-8'))  # 使用原有序正文摘要。
    if row_digest.hexdigest() != identity['ordered_id_text_sha256']:  # 即使数量一致，也拒绝把向量配给另一批文本。
        raise ValueError('Evidence content or order differs from the embedding cache')
    array_path = manifest_path.parent / 'vectors.npy'  # 正式向量来源由清单所在目录确定。
    if _file_sha256(array_path) != manifest['array_sha256']:  # 拒绝已损坏或已变更的缓存文件。
        raise ValueError('Cached vector file SHA-256 mismatch')
    stored = np.load(array_path, mmap_mode='r', allow_pickle=False)  # 小批比较实际传入矩阵和已核验的文件。
    if stored.shape != embeddings.shape or stored.dtype != embeddings.dtype:  # 避免广播比较掩盖形状问题。
        raise ValueError('Cached vector file shape or dtype mismatch')
    for start in range(0, len(embeddings), 512):  # 数值检查分批执行，不复制整个矩阵。
        batch = embeddings[start:start + 512]  # 检查的对象是随后实际上传的向量。
        if not np.isfinite(batch).all() or not np.array_equal(batch, stored[start:start + 512]):  # 文件合法不代表传入数组没有被替换。
            raise ValueError('Import vectors are non-finite or differ from the completed cache')
        if identity['document_config']['encode_kwargs'].get('normalize_embeddings'):  # 只核对原编码明确承诺的归一化。
            norms = np.linalg.norm(batch.astype(np.float64), axis=1)  # 用较高精度记录检查值，不修改原向量。
            if not np.allclose(norms, 1.0, rtol=1e-3, atol=1e-5):  # 沿用原归一化约定。
                raise ValueError('Import vectors do not satisfy the declared L2 normalization')
    point_ids = [str(uuid5(NAMESPACE_URL, _json(['clinical-evidence-rag', collection_name, payload['id']]))) for payload in payloads]  # 同一集合内重复导入会更新同一个点。
    index_identity = {  # 这些字段足以区分模型向量、证据正文和可检索元数据的变化。
        'schema': 1, 'embedding_cache_fingerprint': fingerprint,  # 绑定固定缓存及其原始编码配置。
        'array_sha256': manifest['array_sha256'],  # 绑定实际上传的向量文件。
        'payload_sha256': hashlib.sha256(payload_text.encode('utf-8')).hexdigest(),  # 元数据改变也必须显式重建或换集合。
        'rows': len(payloads), 'dimension': embeddings.shape[1], 'distance': 'Dot',  # 与NumPy点积参考保持相同计算定义。
        'point_id_policy': 'uuid5_url_collection_evidence_v1',  # 原ID仍在payload中，不以UUID替换业务ID。
    }
    return payloads, point_ids, index_identity  # 后续批次循环只负责组装点和调用上传接口。


def prepare_qdrant_index(evidences, embeddings, *, client, collection_name, cache_info, batch_size=128):
    """将已完成的文档向量导入具有相同身份的Qdrant集合。"""
    from qdrant_client import models  # 只在选择Qdrant后端时导入可选依赖。

    payloads, point_ids, index_identity = _prepare_qdrant_inputs(evidences, embeddings, collection_name=collection_name, cache_info=cache_info, batch_size=batch_size)  # 先检查输入，后接触数据库。
    index_info = {'collection_name': collection_name, 'rows': len(payloads), 'dimension': embeddings.shape[1], 'distance': 'Dot', 'index_identity': index_identity, 'reused': False}  # 仅在成功完成或复用后返回。
    collection_exists = client.collection_exists(collection_name)  # 已有集合不得无条件删除或覆盖。
    if collection_exists:  # 先确认已有数据与本次输入同源。
        collection = client.get_collection(collection_name)  # 同时读取向量配置与集合元数据。
        vectors_config = collection.config.params.vectors  # 本接口使用单个未命名的稠密向量。
        metadata = (collection.config.metadata or {}).get('clinical_evidence_rag', {})  # 不接管缺少本项目身份的集合。
        if not isinstance(vectors_config, models.VectorParams) or vectors_config.size != embeddings.shape[1] or vectors_config.distance != models.Distance.DOT:  # 度量或维度改变需要另一个索引。
            raise ValueError('Existing Qdrant vector configuration differs from the request')
        if metadata.get('identity') != index_identity:  # 不能只凭集合名称相同就复用。
            raise ValueError('Existing Qdrant collection has a different index identity')
        if metadata.get('state') not in ('building', 'ready'):  # 仅恢复已明确记录的构建状态。
            raise ValueError('Unknown Qdrant index state')
        point_count = client.count(collection_name, exact=True).count  # 精确计数核对，不依赖异步统计字段。
        if point_count > len(payloads) or (metadata['state'] == 'ready' and point_count != len(payloads)):  # 出现额外点或完成状态与数量不符时停止。
            raise ValueError('Existing Qdrant point count differs from the index identity')
        if metadata['state'] == 'ready':  # 完整索引命中时不再上传。
            return {**index_info, 'reused': True}  # 返回实际复用状态。
    if collection_exists is False:  # 仅在不存在集合时创建，避免覆盖已有数据。
        client.create_collection(
            collection_name,
            vectors_config=models.VectorParams(size=embeddings.shape[1], distance=models.Distance.DOT),
            metadata={'clinical_evidence_rag': {'identity': index_identity, 'state': 'building'}}
        )  # 先创建集合，后续批次循环上传点。

    for start in tqdm(range(0, len(payloads), batch_size), desc="写入 Qdrant"):  # 批量上传点，避免一次性提交过多。
        end = min(start + batch_size, len(payloads))
        points = list()
        for index in range(start, end):
            points.append(models.PointStruct(id=point_ids[index], vector=embeddings[index].tolist(), payload=payloads[index]))  # 将NumPy向量转换为列表，Qdrant客户端会序列化为JSON。
        client.upsert(collection_name, points, wait=True)  # 上传点，Qdrant会根据UUID更新已有点，避免重复导入。

    if client.count(collection_name, exact=True).count != len(payloads):  # 全部批次成功后才允许发布完成状态。
        raise ValueError('Qdrant import finished with an unexpected point count')
    completed = client.update_collection(collection_name, metadata={'clinical_evidence_rag': {'identity': index_identity, 'state': 'ready'}})  # 中断时仍保留building，下一次按稳定点ID重传。
    if not completed:  # 未确认元数据更新时不报告索引完成。
        raise RuntimeError('Qdrant index completion was not acknowledged')
    return index_info  # 保持可JSON序列化的索引摘要，不返回连接对象。
