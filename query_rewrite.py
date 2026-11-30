from time import perf_counter
from tqdm import tqdm
from openai import APIError

from unittest import result

from pydantic import BaseModel, Field
from langchain_core.prompts import ChatPromptTemplate

class RewriteResult(BaseModel):
    retrieval_query: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    
def rewrite_query(query, *, llm):
    if not type(query) == str or not query.strip(): raise ValueError(f"Non-standard query: {query}")
    original_query = query
    
    prompts = ChatPromptTemplate.from_messages([
        ("system", """
        - 你的任务是生成一条检索查询，不回答问题。
        - 可以优化措辞和关键词，或采用等义表达，但不得改变原意。
        - 保留输入提供的全部人群特征、数值、单位、否定表达和检查目的。
        - 对未知条件保持未知，不得推断或补充诊断、药物、指南名称或其他缺失信息。
        - 使用与输入相同的语言。
        - 如果无需改写，原样返回原查询。
         """),
        ("human", "{query}")  
    ])
    
    structed_llm = llm.with_structured_output(
        schema=RewriteResult, # 模型输出的不是自然语言吗 scheme 的作用？ # 规定模型按什么结构返回内容，LangChain 会将这些要求传给模型，再用 Pydantic 解析、校验返回内容
        method="function_calling",
        include_raw=True,
    )
    
    messages = prompts.invoke({"query": query})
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
                "response_metadata": None
            }
        
        time_2 = perf_counter()
        
        rewrite_elapsed_ms = (time_2 - time_1) * 1000
        result["rewrite_elapsed_ms"] = rewrite_elapsed_ms
        result["query_id"] = query_id
        results.append(result)
    
    return results
         
    