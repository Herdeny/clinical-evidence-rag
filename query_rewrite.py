import json  # 将证据缺口列表序列化为提示词文本，属于Python标准库。
from time import perf_counter
from tqdm import tqdm
from openai import APIError

from unittest import result

from pydantic import BaseModel, Field
from langchain_core.prompts import ChatPromptTemplate

class RewriteResult(BaseModel):
    retrieval_query: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    
def rewrite_query(query, *, llm, missing_evidence=None):  # 生成普通改写或针对证据缺口的检索查询。
    if not type(query) == str or not query.strip(): raise ValueError(f"Non-standard query: {query}")
    original_query = query
    system_text = """
            - 你的任务是生成一条检索查询，不回答问题。
            - 可以优化措辞和关键词，或采用等义表达，但不得改变原意。
            - 保留输入提供的全部人群特征、数值、单位、否定表达和检查目的。
            - 对未知条件保持未知，不得推断或补充诊断、药物、指南名称或其他缺失信息。
            - 使用与输入相同的语言。
            - 如果无需改写，原样返回原查询。
            """
    human_text = "{query}"
    prompts_inputs = {"query": query}
            
    if missing_evidence is not None:  # 旧调用不传此参数时，原输入检查和普通改写路径保持。
        if type(missing_evidence) is not list: raise TypeError("missing_evidence must be a list or None")  # 接收评估函数提供的列表，不接收整个review包。
        if not missing_evidence: raise ValueError("missing_evidence is empty")  # 没有具体缺口时不能假装执行定向补查。
        if any(type(item) is not str for item in missing_evidence): raise TypeError("missing_evidence must contain strings")  # 类型错误不改成其他异常。
        if any(not item.strip() for item in missing_evidence): raise ValueError("missing_evidence contains a blank item")  # 拒绝无法说明检索目标的空白条目。

        system_text = """
            - 你的任务是根据原问题和证据缺口，生成一条针对缺失信息的检索查询。
            - 保留已知条件，不补未知事实；缺口是待查目标，不是已证实结论。
            - 可以优化措辞和关键词，或采用等义表达，但不得改变原意。
            - 保留输入提供的全部人群特征、数值、单位、否定表达和检查目的。
            - 对未知条件保持未知，不得推断或补充诊断、药物、指南名称或其他缺失信息。
            - 查询语言跟随原问题，例如英文问题加中文缺口，仍生成英文查询。
            - 如果无需改写，原样返回原查询。
            - reason 解释查询如何覆盖缺口，不回答原问题。
            """
        human_text = "原问题：{query}\n证据缺口：{missing_evidence_text}"  # 两个占位符分别从输入字典取值。
        missing_evidence_text = json.dumps(missing_evidence, ensure_ascii=False)
        prompts_inputs = {"query": query, "missing_evidence_text": missing_evidence_text}
        
    prompts = ChatPromptTemplate.from_messages([
        ("system", system_text),
        ("human", human_text)  
    ])
    
    structed_llm = llm.with_structured_output(
        schema=RewriteResult, # 模型输出的不是自然语言吗 scheme 的作用？ # 规定模型按什么结构返回内容，LangChain 会将这些要求传给模型，再用 Pydantic 解析、校验返回内容
        method="function_calling",
        include_raw=True,
    )
    
    messages = prompts.invoke(prompts_inputs)
    responses = structed_llm.invoke(messages)
    raw_response = responses["raw"]
    schema_response = responses["parsed"]
    
    results = {
        "original_query": original_query,
        "retrieval_query": None,
        "changed": None,
        "reason": None,
        "usage_metadata": raw_response.usage_metadata,
        "response_metadata": raw_response.response_metadata,
        "raw_response": raw_response.model_dump(mode="json") if raw_response is not None else None,  # 保存原始工具参数，供解析失败后回查。
        "error": None
    }
    

    if not schema_response or responses["parsing_error"] is not None: 
        results["status"] = "error"
        results["error"] = str(responses["parsing_error"]) if responses["parsing_error"] else "No structured parsing results were obtained"
        return results
    
    retrival_query = schema_response.retrieval_query.strip()
    reason = schema_response.reason.strip()
    if not (retrival_query and reason):
        results["status"] = "error"
        results["error"] = "Retrival_query or reason is blank"
        return results
    
    changed = retrival_query != original_query.strip()
    results["status"] = "ok"
    results["reason"] = schema_response.reason.strip()
    results["retrieval_query"] = retrival_query
    results["changed"] = changed
    
    return results


def rewrite_queries(queries_df, *, llm):
    results = list()
    
    for _, query in tqdm(queries_df.iterrows(), total=len(queries_df), desc="改写查询"):
        query_id = query['id']
        
        try:
            time_1 = perf_counter()
            result = rewrite_query(query["query"], llm=llm)

        except APIError as exc:
            result = {
                "original_query": query["query"],
                "status": "error",
                "error": f"{type(exc).__name__}: {exc}",
                "retrieval_query": None,
                "changed": None,
                "reason": None,
                "usage_metadata": None,
                "response_metadata": None,
                "raw_response": None,  # 接口未返回消息时不编造原始内容。
            }
        
        time_2 = perf_counter()
        
        rewrite_elapsed_ms = (time_2 - time_1) * 1000
        result["rewrite_elapsed_ms"] = rewrite_elapsed_ms
        result["query_id"] = query_id
        results.append(result)
    
    return results
         
    