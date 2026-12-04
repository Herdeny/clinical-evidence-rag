import json
import pandas as pd
from pathlib import Path

def load_fdarxbench_dataset(labels_path, qa_path):  # 将作者原件适配为标签、段落、盲测题目及独立标注。
    labels_path = Path(labels_path)  # 接受字符串或Path，不依赖启动目录以外的隐式数据位置。
    qa_path = Path(qa_path)  # 题目与说明书保持两个独立输入。
    labels_by_set_id = {}  # 保留完整说明书，供范围选择与全标签对照使用。
    corpus_rows = []  # 实际检索语料只来自labels文件。
    with labels_path.open(encoding="utf-8") as stream:  # 按物理行读取，保留来源记录行号。
        for line_number, line in enumerate(stream, start=1):  # 原始行号用于定位，不作为业务标识。
            if not line.strip():  # 空白物理行不代表一条说明书。
                continue  # 不改变后续原始行号。
            label = json.loads(line)  # JSON解析失败保留原生异常。
            if type(label) is not dict: raise TypeError("label record must be a dictionary")  # 每条原件使用字段对象。
            for field in ("set_id", "drug_id", "drug_name", "label_raw"):  # 核对本数据格式明确要求的字符串。
                if type(label[field]) is not str: raise TypeError(f"label {field} must be a string")  # 缺键仍保留KeyError。
            chunks = label["chunks"]  # 使用作者现成分段，不重新切分或编号。
            if type(chunks) is not list: raise TypeError("label chunks must be a list")  # 段落顺序由原列表确定。
            if any(type(text) is not str for text in chunks): raise TypeError("label chunks must contain strings")  # 不把对象隐式转换成正文。
            set_id = label["set_id"]  # 保留SPL标识的原始字符串。
            if not set_id.strip():  # 固定归档含空标识、空正文、空段落的占位记录。
                if chunks or label["label_raw"].strip(): raise ValueError("nonempty label has a blank set_id")  # 有正文的异常记录不能静默丢弃。
                continue  # 仅跳过完全没有标签内容的空记录，原件仍保留。
            if not label["label_raw"].strip(): raise ValueError("label_raw is blank")  # 有效标签须保留全标签正文。
            if set_id in labels_by_set_id: raise ValueError(f"duplicate nonblank label set_id: {set_id}")  # 不用字典覆盖隐藏真实产品冲突。
            labels_by_set_id[set_id] = label  # 完整保留作者字段，不合并不同产品。
            for index, text in enumerate(chunks):  # index始终是原doc_chunk_index。
                if not text.strip():  # 原始列表中的空段落不能成为检索上下文。
                    continue  # 跳过空正文，但不压缩后续段落编号。
                passage_id = f"PASSAGE_{index:04d}"  # 与作者label_raw内的标记对应。
                corpus_rows.append({  # 每个实际段落保留产品、文件与原始位置。
                    "id": f"fdarxbench:{set_id}:{passage_id}",  # 加入set_id，避免不同标签的局部编号相撞。
                    "set_id": set_id,  # 检索时按此字段限制到题目指定标签。
                    "drug_name": label["drug_name"],  # 使用说明书自身的产品名称。
                    "text": text,  # 原样保留包括章节标题的作者段落。
                    "source_id": set_id,  # 来源身份是标签记录，而非题目的生成路径。
                    "locator": {  # 定位到固定原件中的物理记录及原段落。
                        "dataset": "FDARxBench",  # 区分其他公共语料。
                        "source_file": str(labels_path.resolve()),  # 保存实际使用的原件位置。
                        "record_line": line_number,  # 原JSONL中的物理行号。
                        "drug_id": label["drug_id"],  # 保留作者另一产品标识，不推断其含义。
                        "doc_chunk_index": index,  # 段落原始下标，包含空段落留下的间隔。
                        "passage_id": passage_id,  # 支持回查全标签的对应标记。
                    },  # 文件SHA与归档版本由运行配置另行保存。
                })  # 实际候选中不加入QA.context或标准答案。
    if not corpus_rows: raise ValueError("FDARxBench label corpus is empty")  # 无可检索正文时停止。
    corpus_df = pd.DataFrame(corpus_rows)  # 沿用现有检索器使用的证据表结构。
    corpus_ids = set(corpus_df["id"])  # 用于核对作者上下文索引能否定位到实际段落。
    questions = []  # 只放可供生成使用的题目字段。
    gold_answers = {}  # 标准答案及任务类别保持独立，不进入生成输入。
    with qa_path.open(encoding="utf-8") as stream:  # 独立读取全部作者题目。
        for line in stream:  # 不使用splitlines，避免拆开正文中的Unicode分隔符。
            if not line.strip():  # 忽略空白物理行。
                continue  # 不生成空问题。
            row = json.loads(line)  # 保留作者原始字段值。
            if type(row) is not dict: raise TypeError("QA record must be a dictionary")  # 明确一条题目的容器类型。
            for field in ("qid", "set_id", "drug_name", "question", "answer", "task"):  # 检查题目主字段。
                if type(row[field]) is not str: raise TypeError(f"QA {field} must be a string")  # 不隐式转换题号或答案。
                if not row[field].strip(): raise ValueError(f"QA {field} is blank")  # 字符串类型正确后检查空值。
            if row["task"] not in ("factual", "multihop", "refusal"): raise ValueError("unknown FDARxBench task")  # 这里只校验公开任务类别。
            set_id = row["set_id"]  # 每道题的产品范围由原数据指定。
            if set_id not in labels_by_set_id: raise ValueError(f"QA label not found: {set_id}")  # 不回退到其他产品说明书。
            query_id = f"fdarxbench:{row['qid']}"  # 与其他benchmark题号使用不同命名空间。
            if query_id in gold_answers: raise ValueError(f"duplicate QA id: {query_id}")  # 不静默覆盖重复题目。
            if type(row["context"]) is not list: raise TypeError("QA context must be a list")  # context按作者格式保留候选上下文。
            if type(row["citations"]) is not list: raise TypeError("QA citations must be a list")  # 允许列表内部出现原件中的None，不伪造段落ID。
            author_context_ids = []  # 仅映射作者给定索引，不判断各段是否支持答案。
            for context in row["context"]:  # 拒答题允许没有context。
                if type(context) is not dict: raise TypeError("QA context item must be a dictionary")  # 每条候选上下文需可按字段读取。
                index = context["doc_chunk_index"]  # 标准关联使用下标，不使用citations中的章节字符串。
                if type(index) is not int: raise TypeError("doc_chunk_index must be an integer")  # bool不视为段落索引。
                if not 0 <= index < len(labels_by_set_id[set_id]["chunks"]): raise ValueError("context index is outside the label")  # 索引须指向本标签。
                evidence_id = f"fdarxbench:{set_id}:PASSAGE_{index:04d}"  # 与实际语料使用同一稳定ID。
                if evidence_id not in corpus_ids: raise ValueError("context index points to an empty chunk")  # 缺失正文不能当作有效定位。
                author_context_ids.append(evidence_id)  # 保留顺序与重复情况，评分时再定义集合口径。
            questions.append({  # 此表可以交给批量生成器，仍须显式选择提示词字段。
                "id": query_id,  # 统一题号。
                "task": "fdarxbench",  # 这里只标识benchmark，不暴露refusal等标准类别。
                "query": row["question"],  # 不改写原始问题。
                "set_id": set_id,  # 供范围内检索绑定使用。
                "drug_name": row["drug_name"],  # 题目已公开给出的产品信息。
            })  # 不放answer、context、citations或has_answer。
            gold_answers[query_id] = {  # 仅供离线评分与明确标记的诊断使用。
                "answer": row["answer"],  # 作者参考答案原文。
                "question_type": row["task"],  # 标准任务类别不提供给生成模型。
                "author_context_ids": author_context_ids,  # 作者候选位置，不直接称为全部支持证据。
                "context": row["context"],  # 保留has_answer等原始字段，不重写标注。
                "citations": row["citations"],  # 原始章节值与None照存，不能冒充PASSAGE标识。
                "references": row["references"],  # 保留原件的list或str，不混入实际候选库。
                "source": row["source"],  # 此字段记录题目生成路径，不充当说明书来源。
            }  # 参考答案与候选正文继续相互隔离。
    if not questions: raise ValueError("FDARxBench questions are empty")  # 不返回无题目的可运行数据集。
    return labels_by_set_id, corpus_df, pd.DataFrame(questions), gold_answers  # 同时支持全标签对照、实际检索、盲测生成及离线评分。


def load_fdarxbench_split(data_dir, split_manifest, *, split="dev"):  # 检索及问答共用原件校验和固定划分读取。
    import hashlib  # 划分内容与其绑定的原件都保留内容指纹。
    data_dir = Path(data_dir).resolve()  # 目录沿用作者归档的source布局。
    split_manifest = Path(split_manifest).resolve()  # 使用已冻结的项目分组，不重新随机选题。
    paths = {"data/labels/labels.jsonl": data_dir / "data/labels/labels.jsonl", "data/qa/qa.jsonl": data_dir / "data/qa/qa.jsonl"}  # 不复制为其他benchmark格式。
    split_bytes = split_manifest.read_bytes()  # 解析和身份记录使用相同字节。
    split_data = json.loads(split_bytes)  # 读取调用方明确给出的清单。
    input_sha256 = {str(split_manifest): hashlib.sha256(split_bytes).hexdigest()}  # 同时记录划分文件身份。
    for name, path in paths.items():  # 在选择题目之前确认原件仍与划分绑定。
        digest = hashlib.sha256(path.read_bytes()).hexdigest()  # 两份原件规模有限，沿用现有内容核对方式。
        if digest != split_data["source_sha256"][name]: raise ValueError(f"source changed since split freezing: {name}")  # 不静默接受改变后的数据。
        input_sha256[str(path)] = digest  # 运行配置使用实际输入路径。
    labels, corpus_df, questions_df, gold_answers = load_fdarxbench_dataset(paths["data/labels/labels.jsonl"], paths["data/qa/qa.jsonl"])  # 共用已完成的原生适配。
    selected = split_data["splits"][split]  # 未知划分保持明确的KeyError。
    selected_ids = selected["query_ids"]  # 清单决定题目集合及顺序。
    if type(selected_ids) is not list: raise TypeError("split query_ids must be a list")  # 不以集合转换掩盖原始容器问题。
    if not selected_ids or len(selected_ids) != len(set(selected_ids)): raise ValueError("split query_ids must be nonempty and unique")  # 固定分母不允许空集或重复。
    if not set(selected_ids) <= set(questions_df["id"]): raise ValueError("split contains unknown query IDs")  # 不静默丢题。
    selected_questions = questions_df.set_index("id").loc[selected_ids].reset_index()  # 严格保持冻结的题目顺序。
    if set(selected_questions["set_id"]) != set(selected["set_ids"]): raise ValueError("split label membership differs from its query IDs")  # 产品范围与题目集合须一致。
    selected_gold = {query_id: gold_answers[query_id] for query_id in selected_ids}  # 标注仅用于该划分的离线评分。
    data_config = {  # 只返回可序列化的数据身份及划分条件。
        "data_dir": str(data_dir), "split": split, "label_count": len(labels),  # 完整候选语料与参评问题分开记录。
        "question_label_count": len(selected["set_ids"]), "split_query_count": len(selected_ids),  # 问答分母包括拒答题。
        "split_manifest_path": str(split_manifest), "split_manifest_sha256": hashlib.sha256(split_bytes).hexdigest(),  # 保存实际清单身份。
        "split_protocol": split_data["protocol"], "input_sha256": input_sha256,  # 不称为作者官方划分。
    }  # 不将标准答案放进模型配置或上下文提供器。
    return labels, corpus_df, selected_questions, selected_gold, data_config  # 两种评测入口共用相同选择结果。

def load_retrieval_corpus(corpus_path, *, corpus_format="beir"):
    """只读取检索正文及来源字段，不读取题目、选项或标准答案。"""
    corpus_path = Path(corpus_path)  # 保留调用方指定文件的逻辑位置。
    if corpus_format not in ("beir", "evidence"):
        raise ValueError("Unknown retrieval corpus format")  # 两种输入都转换为同一证据表接口。
    if not corpus_path.is_file():
        raise FileNotFoundError(corpus_path)  # 缺失原件不能被当成空库。
    corpus_df = pd.read_json(corpus_path, lines=True, dtype=False)  # 保留原ID和正文类型。
    if corpus_format == "beir":  # 与既有NFCorpus拼接及定位规则一致。
        corpus_df.rename(columns={"_id": "id", "text": "body"}, inplace=True)  # 原正文仍单独保留。
        if corpus_df["id"].duplicated().any():
            raise ValueError("Duplicate document IDs in corpus")  # 不合并不同记录或覆盖重复ID。
        corpus_df["text"] = (corpus_df["title"].fillna("") + " " + corpus_df["body"].fillna("")).str.strip()  # 保持原文档向量输入。
        if any(corpus_df["body"].isna() | corpus_df["body"].str.strip().eq("")):
            raise ValueError("body is empty in corpus")  # 保持原BEIR读取边界。
        corpus_df["source_id"] = corpus_df["id"]  # 不把MED编号猜成PMID。
        corpus_df["locator"] = [{"dataset": corpus_path.parent.name, "document_id": identifier} for identifier in corpus_df["id"]]  # 与原定位对象逐项一致。
    else:  # 规范证据JSONL已经带有真实来源和定位。
        required = {"id", "text", "source_id", "locator"}  # 不从题目或标签中补造来源。
        if required - set(corpus_df.columns) or corpus_df.empty:
            raise ValueError("Evidence corpus requires nonempty id/text/source_id/locator rows")
        if corpus_df["id"].duplicated().any():
            raise ValueError("Duplicate evidence IDs")  # 保留可唯一回查的业务身份。
        for row in corpus_df.to_dict(orient="records"):
            for field in ("id", "text", "source_id"):
                if not isinstance(row[field], str):
                    raise TypeError(f"Evidence {field} must be a string")
                if not row[field].strip():
                    raise ValueError(f"Evidence {field} must not be blank")
            if not isinstance(row["locator"], (str, dict)):
                raise TypeError("Evidence locator must be a string or dictionary")
    return corpus_df  # 调用方只取得可检索内容。


def load_beir_dataset(data_dir, *, split="dev"):    
    data_dir_path = Path(data_dir).resolve()
    qrels_dir_path = data_dir_path / "qrels" / f"{split}.tsv"
    corpus_path = data_dir_path / "corpus.jsonl"
    queries_path = data_dir_path / "queries.jsonl"
    
    if split not in ("train", "test", "dev"):
        raise ValueError(f"split must be train/test/dev, but got {split}")
    if not qrels_dir_path.is_file():
        raise FileNotFoundError(f"{qrels_dir_path} is not exists")
    if not corpus_path.is_file():
        raise FileNotFoundError(f"{corpus_path} is not exists")
    if not queries_path.is_file():
        raise FileNotFoundError(f"{queries_path} is not exists")
    
    corpus_df = load_retrieval_corpus(corpus_path, corpus_format="beir")  # 与在线服务共用正文读取，题目与标注仍由本函数独立读取。

    qrels_df = pd.read_csv(
        qrels_dir_path,
        sep='\t',
        dtype={
            "query-id": str,
            "corpus-id": str,
            "score": int
        })
    if qrels_df.empty:
        raise ValueError("qrels is empty")
    
    if qrels_df.duplicated(subset=["query-id", "corpus-id"]).any():
        raise ValueError("query-corpus pair duplicated in qrels")
    
    qrels = dict()
        
    for _, qrel in qrels_df.iterrows():
        query_id = qrel["query-id"]
        document_id = qrel["corpus-id"]
        score = qrel["score"]
        if qrel["query-id"] in qrels:
            qrels[query_id][document_id] = score
        else:
            qrels[query_id] = {document_id: score}
    
    queries_df = pd.read_json(queries_path, lines=True, dtype=False).rename(columns={"_id": "id", "text": "query"})
    
    if queries_df["id"].duplicated().any():
        raise ValueError("queries id duplicated")
    
    if (set(qrels) - set(queries_df["id"])):
        raise ValueError("qrels id not fount in queries")
    
    if (set(qrels_df["corpus-id"]) - set(corpus_df["id"])):
        raise ValueError("missing document incitement")
    
    queries_df = queries_df[queries_df["id"].isin(qrels)]
    
    return corpus_df, queries_df, qrels
    
def apply_query_rewrites(queries_df, rewrite_records):
    if queries_df["id"].duplicated().any(): raise ValueError("Duplicated id in queries_df")
    
    record_map = dict()
    
    for record in rewrite_records:
        query_id = record["query_id"]
        if query_id in record_map:
            raise ValueError(f"{query_id} duplicated in record_map")
        record_map[query_id] = record
    
    unknown_ids = set(record_map) - set(queries_df["id"])
    if unknown_ids: raise ValueError(f"Unknown ids in queries_df: {unknown_ids}")
    
    mask = queries_df["id"].isin(record_map)
    result_df = queries_df[mask].copy()
    
    result_df["original_query"] = result_df["query"]
    result_df["query_source"] = ""
    result_df["rewrite_status"] = ""
    
    for index, row in result_df.iterrows():
        record = record_map[row["id"]]
        if not record["original_query"] == row["original_query"]: raise ValueError("Inconsistent between record and result")
        if record["status"] == "ok": 
            query = record["retrieval_query"].strip()
            if not query: raise ValueError("Query is blank")
            query_source = "llm_rewrite_query"
            rewrite_status = "ok"
        elif record["status"] == "error":
            query = record["original_query"]
            if not query: raise ValueError("Query is blank")
            query_source = "original_fallback"
            rewrite_status = "error"
        else:
            raise ValueError(f"Incorrect status: {record["status"]}")
        
        result_df.at[index, "query"] = query
        result_df.at[index, "query_source"] = query_source
        result_df.at[index, "rewrite_status"] = rewrite_status
    
    return result_df
    
def load_mirage_dataset(benchmark_path, *, task=None):
    benchmark = json.loads(benchmark_path.read_text(encoding="utf-8"))
    questions = list()
    gold_answers = dict()
    
    if task is None:
        selected_tasks = list(benchmark)
    else:
        if task not in benchmark:
            raise ValueError(f"Unknown task: {task}")
        selected_tasks = [task]
    
    for task in selected_tasks:
        for quest in sorted(benchmark[task]):
            global_id = f"{task}:{quest}"
            query = benchmark[task][quest]["question"]
            options = benchmark[task][quest]["options"]
            answer = benchmark[task][quest]["answer"]
            
            if not type(query) == str or not query.strip(): raise ValueError("Invalid query")
            if not type(options) == dict or not options: raise ValueError("Invalid options")
            for key, value in options.items():
                if not type(key) == str or not key.strip(): raise ValueError("Invalid option key")
                if not type(value) == str or not value.strip(): raise ValueError("Invalid option value")
            if answer not in options: raise ValueError("Invalid answer")
            
            question = {
                "id": global_id,
                "task": task,
                "query": query,
                "options": options
            }
            
            questions.append(question)
            gold_answers[global_id] = answer

    questions_df = pd.DataFrame(questions)

    return questions_df, gold_answers


def load_medrepbench_dataset(source_dir, manifest_path):
    """读取客观字段任务的报告记录、独立标注和数据身份，保留不可读取的输入记录。"""
    for name, value in (("source_dir", source_dir), ("manifest_path", manifest_path)):
        if not isinstance(value, (str, Path)): raise TypeError(f"{name} must be a string or Path")
    source_dir = Path(source_dir).resolve()
    manifest_path = Path(manifest_path).resolve()
    if not source_dir.exists(): raise FileNotFoundError(source_dir)
    if not source_dir.is_dir(): raise NotADirectoryError(source_dir)
    if not manifest_path.is_file(): raise FileNotFoundError(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["repo_id"] != "MedRepBench/MedRepBench": raise ValueError("manifest belongs to another dataset")
    csv_path = source_dir / "datasets-meta-zhCN.csv"
    if not csv_path.is_file(): raise FileNotFoundError(csv_path)
    metadata_df = pd.read_csv(csv_path, encoding="utf-8-sig", dtype=str, keep_default_na=False)
    for field in ("image", "meta", "items"):
        if field not in metadata_df: raise KeyError(field)
    files_by_path = {entry["path"]: entry for entry in manifest["files"]}
    decoded_paths = {entry["path"] for entry in manifest["inventory"]["image_dimensions"]}
    
    reports = []
    gold_items = {}
    for index, row in metadata_df.iterrows():  # index用于记录原CSV位置。
        meta = json.loads(row["meta"] or "{}")  # meta是对象。
        items = json.loads(row["items"] or "[]")  # items是列表。
        if meta.get("type") == "Laboratory" and items:  # 保留有标注的检验报告。
            relative_path = "censored/" + row["image"]  # 用于查找文件信息和解码记录。
            report_id = "medrepbench:" + row["image"]  # 报告与标准标注共用的ID。
            
            reports.append({
                "id": report_id,  # 后面关联gold_items时使用同一个ID。
                "image": row["image"],  # 保留作者文件名，供原始评价格式关联。
                "image_path": str(source_dir / relative_path),  # 路径保存为可写入JSON的字符串。
                "image_sha256": files_by_path[relative_path]["sha256"],  # 先找到文件记录，再取摘要。
                "input_status": "ready" if relative_path in decoded_paths else "source_image_unreadable",  # 查询的是路径字符串。
                "source_id": f"medrepbench:{manifest['revision']}:{row['image']}",  # 标识具体版本的图片。
                "locator": {
                    "metadata_file": str(csv_path),  # 标注所在文件。
                    "record_index": int(index),  # 从0开始的CSV记录序号。
                },
            })
            
            gold_items[report_id] = items  # 原样保存标注，不放入报告表。
    
    reports_df = pd.DataFrame(reports)
    data_info = {
        "version": manifest["revision"],  # 作者数据版本。
        "license": manifest["license"],  # 原许可声明。
        "selected_num": len(reports_df),  # 选中的报告总数。
        "readable_num": int(reports_df["input_status"].eq("ready").sum()),  # 可读报告数。
        "unreadable_num": int(reports_df["input_status"].eq("source_image_unreadable").sum()),  # 来源不可读报告数。
    }
    return reports_df, gold_items, data_info  # 公开输入、标准标注和数据身份分别返回。
