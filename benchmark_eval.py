from typing import Set
import pytrec_eval
import pandas as pd 
from tqdm import tqdm
from time import perf_counter
from math import isfinite
from rerank_core import rerank
from benchmark_data import apply_query_rewrites
from sklearn.metrics import f1_score

def evaluate_beir_retrieval(queries_df, qrels, retrieve_fn, ks=(10, 100), pass_query_id=False):
    if not ks or any(type(k) is not int or k <= 0 for k in ks) or len(ks) != len(set(ks)):
        raise ValueError(f"ks should be positive int, not NaN and different, but got {ks}")
    if queries_df.empty:
        raise ValueError(f"queries is empty")
    if queries_df['id'].duplicated().any():
        raise ValueError("queries_df")
    if not (set(qrels) == set(queries_df["id"])):
        raise ValueError("missing qrels id")
    
    run = dict()
    eval_rows = list()
    
    for _, query in tqdm(queries_df.iterrows(), total=len(queries_df)):
        query_text = query["query"]
        query_id = query["id"]
        run[query_id] = {}
        try:
            if pass_query_id:
                time_1 = perf_counter()
                retrieved_results = retrieve_fn(query_text, max(ks), query_id=query_id)
                time_2 = perf_counter()
            else:
                time_1 = perf_counter()
                retrieved_results = retrieve_fn(query_text, max(ks))
                time_2 = perf_counter()
            if len(retrieved_results) > max(ks):
                raise ValueError("retrieved results exceed the max ks")
            duration_ms = (time_2 - time_1) * 1000
            retrieved_ids = list()
            scores = list()
            for retrieved_result in retrieved_results:
                document_id = retrieved_result["id"]
                score = float(retrieved_result["score"])
                
                if document_id in run[query_id]:
                    raise ValueError("duplicated document_id")
                
                if not isfinite(score):
                    raise ValueError("score is infinite")
                    
                retrieved_ids.append(document_id)
                scores.append(score)
                
                run[query_id].setdefault(retrieved_result["id"], float(retrieved_result["score"]))
        except Exception as exc:
            raise RuntimeError(f"query_id={query_id}: {exc}") from exc # RuntimeError是什么 Error？ from exc 是什么意思？
            # from exc 表示提出的异常是由 exc 直接引起的，如果没有 from，就会有 exc 和 RuntimeError 两个异常。RuntimeError：运行时出错
            
        eval_row = {
                    "query_id": query_id,
                    "query": query_text,
                    "latency_ms": duration_ms,
                    "retrieved_ids": retrieved_ids,
                    "scores": scores
                    }
        eval_rows.append(eval_row)
    
    # 使用标注等级，计算两个截断位置的 nDCG 和 Recall。
    # 请求用 ndcg_cut.10，取结果用 ndcg_cut_10，保存到表中用 ndcg_at_10
    ndcg_cut_text = "ndcg_cut." + ",".join(map(str, ks)) # map 函数：对 ks 中的每个元素执行 str 函数
    recall_text = "recall." + ",".join(map(str, ks)) # join 函数：将字符串列表拼接为一个字符串
    evaluator = pytrec_eval.RelevanceEvaluator(qrels, {ndcg_cut_text, recall_text})
    # 返回按查询 ID 组织的逐题指标。
    per_query = evaluator.evaluate(run)
    
    for index, eval_row in enumerate(eval_rows):
        query_id = eval_row['query_id']
    
        for k in ks:
            eval_rows[index][f"ndcg_at_{k}"] = per_query[query_id][f"ndcg_cut_{k}"]
            eval_rows[index][f"recall_at_{k}"] = per_query[query_id][f"recall_{k}"]
            
    eval_df = pd.DataFrame(eval_rows)
    return eval_df, run
        
def evaluate_frozen_reranking(frozen, reranker, ks=(10, 100), *, batch_size=16):    
    def retrieve_fn(query, k, *, query_id):
        query_hits = frozen.get_hits(query_id) # 取回已经检索过的结果
        results = rerank(query, query_hits, k, reranker=reranker, batch_size=batch_size)
        return results
    
    eval_df, run = evaluate_beir_retrieval(frozen.queries_df, frozen.qrels, retrieve_fn=retrieve_fn, ks=ks, pass_query_id=True)
    return eval_df, run

def evaluate_query_rewrite_retrieval(queries_df, qrels, retrieve_fn, *, rewrite_records, ks=(10, 100)):
    rewritten_queries_df = apply_query_rewrites(queries_df, rewrite_records) # 改写问题 DataFrame
    ids = rewritten_queries_df["id"]
    mask = queries_df["id"].isin(ids)
    original_queries_df = queries_df[mask].copy() # 原始问题 DataFrame
    seleted_qrels = {query_id: qrels[query_id] for query_id in ids}
    original_eval_df, original_run = evaluate_beir_retrieval(original_queries_df, seleted_qrels, retrieve_fn, ks=ks)
    rewritten_eval_df, rewritten_run = evaluate_beir_retrieval(rewritten_queries_df, seleted_qrels, retrieve_fn, ks=ks)
    
    return {  # 将两组评价结果交给后续运行入口。
    "original": {"eval_df": original_eval_df, "run": original_run},  # 原问题组的指标表和排名。
    "rewritten": {"eval_df": rewritten_eval_df, "run": rewritten_run},  # 新表达组的指标表和排名。
    "query_inputs": rewritten_queries_df,  # 保留原问题、检索表达、来源与状态。
}  # 其中包含DataFrame，后续由保存辅助分别落盘。

def evaluate_multiple_choice(questions_df, gold_answers, answer_records):
    if questions_df.empty: raise ValueError("Questions_df is blank")
    if questions_df['id'].duplicated().any(): raise ValueError("Questions duplicated in questions_df")
    if not set(questions_df['id']) == set(gold_answers): raise ValueError("Inconsistent between questions and answers")
    
    record_map = {}
    for record in answer_records:
        query_id = record['query_id']
        if query_id in record_map: raise ValueError("Duplicated query id in records")
        record_map[query_id] = record
    
    if not set(record_map) == set(gold_answers): raise ValueError("Inconsistent between answers and records")
    eval_rows = list()
    
    for _, question in questions_df.iterrows():
        question_id = question["id"]
        answer = gold_answers[question_id]
        record = record_map[question_id]["result"]
        if not record["original_query"] == question["query"]: raise ValueError("Query is inconsitent with original")
        if record["status"] in ("error", "unanswered"):
            predited_answer = None
            correct = 0
        elif record["status"] == "ok":
            predited_answer = record["answer"]["answer_choice"]
            if predited_answer in question["options"]:
                correct = int(predited_answer == answer)
            else: raise ValueError(f"Predicted answer {predited_answer} doesn't belong to the question {question_id}")
        else: raise ValueError(f"Unpredicted status in question {question_id}")
        eval_row = {
            "query_id": question_id,
            "task": question["task"],
            "gold_answer": answer,
            "predicted_answer": predited_answer,
            "status": record["status"],
            "correct": correct
        }
        eval_rows.append(eval_row)        

    eval_df = pd.DataFrame(eval_rows)
    
    global_accurancy = eval_df["correct"].mean()
    per_task = {}
    groups = eval_df.groupby("task", sort=False)
    tasks_num = len(groups)
    
    total_accuracy = 0
    total_query_count = 0
    summary = {}
    
    for task, group in groups:
        query_count = len(group)
        total_query_count += query_count
        accuracy = group["correct"].mean()
        total_accuracy += accuracy
        per_task[task] = {
            "query_count": query_count,
            "accuracy": accuracy
        }
        if task == "pubmedqa":
            task_questions = questions_df[questions_df["task"] == task]  # 找到当前任务的原始题目表。
            label_keys = sorted({key for opts in task_questions["options"] for key in opts})  # 汇总所有合法选项键并排序。
            label_to_index = {key: index for index, key in enumerate(label_keys)}  # 将答案键映射为0、1、2等整数。
            truth = [label_to_index[key] for key in group["gold_answer"]]  # 转换标准答案。
            pred = [label_to_index.get(key, -1) for key in group["predicted_answer"]]  # 无有效答案时使用-1。
            macro_f1 = f1_score(truth, pred, labels=list(label_to_index.values()), average="macro", zero_division=0)
            per_task[task]["macro_f1"] = macro_f1
            
    macro_accuracy = total_accuracy / tasks_num  
    summary = {
        "query_count": total_query_count,
        "ok_count": int((eval_df["status"] == "ok").sum()),  # 统计状态为ok的行，转成普通整数便于保存。
        "error_count": int((eval_df["status"] == "error").sum()),  # 统计失败行，失败题仍然留在评分表中。
        "unanswered_count": int((eval_df["status"] == "unanswered").sum()),  # 单独统计未作答题数。
        "accuracy": global_accurancy,
        "macro_accuracy": macro_accuracy,
        "per_task": per_task
    }
    
    return eval_df, summary


def evaluate_label_answers(questions_df, gold_answers, answer_records):  # 汇总开放式标签回答与独立判分，技术失败仍保留在分母。
    if not isinstance(questions_df, pd.DataFrame): raise TypeError("questions_df must be a DataFrame")  # 不改变旧选择题评分接口。
    if questions_df.empty: raise ValueError("questions_df is empty")  # 不计算没有样本的准确率。
    if questions_df["id"].duplicated().any(): raise ValueError("duplicate question ID")  # 不将同题重复计算。
    if type(gold_answers) is not dict: raise TypeError("gold_answers must be a dictionary")  # 标准文本与类别仍在独立字典中。
    if set(questions_df["id"]) != set(gold_answers): raise ValueError("question IDs differ from gold IDs")  # 不按成功回答筛选标注。
    record_map = {}  # 用题号关联结果，不用问题文本或列表位置。
    for record in answer_records:  # 可接收保存器回读的完整记录序列。
        if type(record) is not dict: raise TypeError("answer record must be a dictionary")  # 逐条核对容器类型。
        query_id = record["query_id"]  # 缺少题号保留KeyError。
        if query_id in record_map: raise ValueError("duplicate answer record ID")  # 不静默覆盖失败或重复记录。
        if type(record["result"]) is not dict: raise TypeError("answer result must be a dictionary")  # 技术失败也需完整结果包。
        if record["result"]["status"] not in ("ok", "error"): raise ValueError("unknown label answer status")  # 合法拒答仍属于ok，而非接口错误。
        grading_result = record["grading_result"]  # None表示未发生判分调用，不伪造零成本响应。
        if grading_result is not None and type(grading_result) is not dict: raise TypeError("grading_result must be a dictionary or None")  # 与单次判分输出保持一致。
        if grading_result is not None:  # 实际发生的判分调用须有明确的结果状态。
            if grading_result["status"] not in ("ok", "error"): raise ValueError("unknown label grading status")  # 不将未知状态归入答错。
            if grading_result["status"] == "ok" and grading_result["grade"]["grade"] not in ("A", "B", "C"): raise ValueError("unknown label grade")  # 无效等级属于输入问题。
        record_map[query_id] = record  # 原始回答和判分都保持不变。
    if set(record_map) != set(gold_answers): raise ValueError("answer IDs differ from gold IDs")  # 所有固定参评题都必须保留。
    for query_id, record in record_map.items():  # 关联完整后校验逐题评分所需的字段。
        question_type = gold_answers[query_id]["question_type"]  # 标准类别只在离线评分使用。
        if question_type not in ("factual", "multihop", "refusal"): raise ValueError("unknown gold question_type")  # 防止错误类别进入分组指标。
        result = record["result"]  # 生成失败无需读取answer正文。
        if result["status"] == "ok":  # 仅成功生成结果具有有效回答结构。
            if type(result["answer"]) is not dict: raise TypeError("successful answer must be a dictionary")  # 不接受None或字符串替代结构化回答。
            if type(result["answer"]["answerable"]) is not bool: raise TypeError("answerable must be a boolean")  # None及整数不能充当拒答标记。
            if result["answer"]["answerable"] is True and question_type != "refusal" and record["grading_result"] is None: raise ValueError(f"missing required grading result: {query_id}")  # 流水线缺项不伪装成模型答错。
    eval_rows = list()
    for _, question in questions_df.iterrows():
        query_id = question["id"]  # 当前题号，question是遍历问题表取得的行。
        record = record_map[query_id]  # 按题号取得完整运行记录。
        question_type = gold_answers[query_id]["question_type"]  # factual、multihop或refusal。
        result = record["result"]  # 回答生成的结果包。
        grading_result = record["grading_result"]  # 判分结果包，未调用时为None。
        answer_status = result["status"]  # 回答生成是否成功。
        grading_status = grading_result["status"] if grading_result is not None else None  # 不读取None的字段。
        predicted_answerable = None  # 生成失败时保持None，不能当成合法拒答。
        correct = 0  # 默认不得分，满足正确条件时再改成1。
        status = answer_status  # 本题整体技术状态；判分失败时还需改成error。
        
        if answer_status == "ok":
            predicted_answerable = result["answer"]["answerable"]
            
            if predicted_answerable is False:
                correct = int(question_type == "refusal")     
            elif question_type == "refusal": # 模型回答了拒答的问题
                correct = 0
            elif grading_status == "error":
                status = "error"
            else:
                correct = int(grading_result["grade"]["grade"] == "A")

        eval_rows.append({
        "query_id": query_id,  # 当前题号。
        "question_type": question_type,  # 标准问题类别。
        "answer_status": answer_status,  # 生成阶段状态。
        "grading_status": grading_status,  # 判分阶段状态，未调用时为None。
        "predicted_answerable": predicted_answerable,  # 有效回答的可答判断，生成失败为None。
        "status": status,  # 本题整体技术状态。
        "correct": correct,  # 本题得分，只能是0或1。
        })
        
    eval_df = pd.DataFrame(eval_rows)
    
    accuracy = eval_df["correct"].mean()
    per_question_type = {}
    
    groups = eval_df.groupby("question_type", sort=False)  # 按标准类别分组，不能按统一为fdarxbench的task分组。
    for question_type, group in groups:
        per_question_type[question_type] = {
            "query_count": len(group),  # 当前类别的题目数。
            "accuracy": float(group["correct"].mean()),  # 当前类别的准确率。
        }
    
    macro_accuracy = sum(item["accuracy"] for item in per_question_type.values()) / len(per_question_type)  # 各类别准确率等权平均。
    gold_refusal = eval_df["question_type"].eq("refusal")  # 哪些题的标准类别是拒答。
    predicted_refusal = eval_df["predicted_answerable"].eq(False)  # 哪些题被模型合法拒答；None不会算进去。
    tp = (gold_refusal & predicted_refusal).sum()
    predicted_refusal_count = predicted_refusal.sum()
    gold_refusal_count = gold_refusal.sum()
    
    precision = tp / predicted_refusal_count if predicted_refusal_count != 0 else 0
    recall = tp / gold_refusal_count if gold_refusal_count != 0 else 0
    refusal_f1 = 2 * precision * recall / (precision + recall) if precision + recall > 0 else 0.0  # 先检查分母，再计算。
    
    summary = {
        "query_count": len(eval_df),  # 全部参评题数，包含失败题。
        "ok_count": int(eval_df["status"].eq("ok").sum()),  # 所需调用均技术成功的题数。
        "error_count": int(eval_df["status"].eq("error").sum()),  # 生成或所需判分失败的题数。
        "accuracy": float(accuracy),  # 按全部题目计算的准确率。
        "macro_accuracy": float(macro_accuracy),  # 各问题类别准确率的平均值。
        "per_question_type": per_question_type,  # 分类别题数与准确率。
        "refusal": {
            "precision": float(precision),  # 预测拒答中正确拒答的比例。
            "recall": float(recall),  # 标准拒答题中成功拒答的比例。
            "f1": float(refusal_f1),  # 拒答精确率与召回率的调和平均。
        },
    }
    return eval_df, summary  # 返回逐题评分表及汇总指标。