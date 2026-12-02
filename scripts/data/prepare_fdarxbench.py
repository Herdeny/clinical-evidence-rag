"""准备固定FDARxBench原件与项目标签划分；不生成题目、不运行检索或模型。"""

import argparse  # 支持只核验已有数据，不触发下载。
import hashlib  # 核对发布者摘要并记录本地文件指纹。
import json  # 读取作者JSONL，保存采集清单。
import random  # 使用固定种子复现按标签分组的开发／留出划分。
import zipfile  # 仅提取指定原件，不执行归档中的代码。
from collections import Counter, defaultdict  # 统计字段并合并完全相同的标签全文。
from datetime import datetime, timezone  # 记录实际下载的UTC时间。
from pathlib import Path  # 将全部文件限制在项目数据目录。

import requests  # 流式获取公开归档。
from tqdm import tqdm  # 在用户终端显示单文件字节进度。

ROOT = Path(__file__).resolve().parents[2]  # 从scripts/data定位项目根目录。
DEST = ROOT / "data/external/fdarxbench/raw/zenodo-22073747"  # 原件与清单一同保存在项目内。
URL = "https://zenodo.org/records/22073747/files/xiongbetty/FDARxBench-benchmark.zip?download=1"  # 固定版本下载地址。
EXPECTED_MD5 = "082aac4197dd8eac269aa2387c4c04a2"  # 发布页面提供的归档摘要。
ARCHIVE_NAME = "FDARxBench-benchmark.zip"  # 本地文件名，不影响原归档内容。
FILES = (  # 保存原数据、许可及原作者协议实现，后续适配时核对。
    "README.md",  # 原作者数据与运行说明。
    "LICENSE",  # 原作者许可声明。
    "data/labels/labels.jsonl",  # 全部说明书及其段落。
    "data/qa/qa.jsonl",  # 全部题目与标准答案，仍与语料分开。
    "data/qa/qa_toy.jsonl",  # 保留作者提供的小样本原件。
    "src/fdarxbench/utils/io.py",  # 核对作者的原始字段读取方式。
    "src/fdarxbench/retrieval/prepare_retrieval_corpus.py",  # 核对指定说明书内检索协议。
    "src/fdarxbench/inference/prepare_prompts.py",  # 核对各证据设置。
    "src/fdarxbench/inference/prompt_templates.py",  # 保留原始生成提示词。
    "src/fdarxbench/evaluation/grader_template.py",  # 保留作者的答案评分口径。
)  # 不安装或导入这些第三方文件。


def file_digest(path, algorithm="sha256"):  # 分块计算文件摘要，避免额外载入整个归档。
    digest = hashlib.new(algorithm)  # 根据所需算法创建摘要对象。
    with path.open("rb") as stream:  # 以字节读取原件。
        for block in iter(lambda: stream.read(1024 * 1024), b""):  # 逐块读取直到文件末尾。
            digest.update(block)  # 纳入当前块的原始字节。
    return digest.hexdigest()  # 返回可记录的十六进制指纹。


def read_jsonl(path):  # 逐物理行读取，不把字符串内Unicode分隔符当成新记录。
    with path.open(encoding="utf-8") as stream:  # 保留作者的UTF-8正文。
        return [json.loads(line) for line in stream if line.strip()]  # 只跳过空白行，不改写字段。


def identity(value):  # 使用含类型信息的JSON表示统计标识，避免把数字与字符串混为一谈。
    return json.dumps([type(value).__name__, value], ensure_ascii=False, sort_keys=True)  # 不生成新业务ID。


def inventory(labels, questions):  # 只统计已发布记录，不使用答案生成新标注。
    label_ids = Counter(identity(row.get("set_id")) for row in labels)  # 统计说明书标识及重复。
    qids = Counter(identity(row.get("qid")) for row in questions)  # 观察题号是否全局唯一。
    pairs = Counter(identity([row.get("set_id"), row.get("qid")]) for row in questions)  # 同时核对说明书内题号。
    tasks = Counter(str(row.get("task")) for row in questions)  # 原样统计任务类别。
    chunks = [row.get("chunks") for row in labels]  # 保留实际类型供后续适配判断。
    field_types = {}  # 按两类文件汇总字段和实际Python类型。
    for name, rows in (("labels", labels), ("qa", questions)):  # 分别检查语料和题目，二者不合并。
        counts = {}  # 每个字段记录各类型的出现次数。
        for row in rows:  # 遍历当前文件的全部记录。
            for key, value in row.items():  # 观察全部字段，不预设只有README列出的字段。
                counts.setdefault(key, Counter())[type(value).__name__] += 1  # 保存实际类型分布。
        field_types[name] = {key: dict(value) for key, value in sorted(counts.items())}  # 转为JSON对象。
    declared = {"factual": 9888, "multihop": 3400, "refusal": 3935}  # 作者README公布的任务数量。
    return {  # 输出结构与数量，不打印问题或标准答案内容。
        "label_count": len(labels),  # 实际说明书记录数。
        "question_count": len(questions),  # 实际题目记录数。
        "task_counts": dict(sorted(tasks.items())),  # 实际三类任务分布。
        "declared_counts_match": len(labels) == 700 and len(questions) == 17223 and tasks == declared,  # 明确区分声明与实测。
        "unique_label_set_id_count": len(label_ids),  # 用于核对产品记录关联。
        "duplicate_label_set_id_count": sum(n - 1 for n in label_ids.values()),  # 不自动删除重复记录。
        "missing_label_set_id_count": sum(row.get("set_id") is None for row in labels),  # 记录缺失关联字段。
        "qa_without_matching_label_count": sum(identity(row.get("set_id")) not in label_ids for row in questions),  # 检查题目能否找到对应说明书。
        "missing_qid_count": sum(row.get("qid") is None for row in questions),  # 防止把空标识误判为有效题号。
        "duplicate_qid_count": sum(n - 1 for n in qids.values()),  # 先观察原题号的唯一性范围。
        "duplicate_set_id_qid_count": sum(n - 1 for n in pairs.values()),  # 后续根据实际结果确定统一ID。
        "chunk_field_types": dict(Counter(type(value).__name__ for value in chunks)),  # 统计段落字段实际类型。
        "chunk_count": sum(len(value) for value in chunks if isinstance(value, list)),  # 按作者现成分段统计规模。
        "non_string_chunk_count": sum(not isinstance(item, str) for value in chunks if isinstance(value, list) for item in value),  # 不擅自转换复杂段落对象。
        "field_types": field_types,  # 下一步据此明确读取函数合同。
    }  # 异常字段保留为诊断结果，不静默修复作者数据。


def download_originals():  # 仅在目标目录不存在时创建固定作者归档。
    if DEST.exists():  # 保护此前原件及失败下载，不覆盖重跑。
        raise FileExistsError(f"目标目录已存在，请保留并检查：{DEST}")  # 失败后先排查，不自动清空。
    DEST.mkdir(parents=True)  # 将本轮材料单独归档。
    part = DEST / f"{ARCHIVE_NAME}.part"  # 未通过摘要检查的文件保留临时后缀。
    with requests.get(URL, stream=True, timeout=(15, 90)) as response:  # 设置连接与单次读取超时。
        response.raise_for_status()  # HTTP失败不能当作有效ZIP保存。
        final_url = response.url  # 记录服务端重定向后的实际来源。
        total = int(response.headers.get("Content-Length", 0)) or None  # 缺少长度时仍显示已下载字节。
        with part.open("xb") as stream, tqdm(total=total, unit="B", unit_scale=True, desc=ARCHIVE_NAME) as bar:  # 显示单个归档进度。
            for block in response.iter_content(chunk_size=1024 * 1024):  # 流式下载，避免一次占满内存。
                if block:  # 忽略HTTP保活产生的空块。
                    stream.write(block)  # 原样保存收到的字节。
                    bar.update(len(block))  # 让终端进度随实际下载更新。
    actual_md5 = file_digest(part, "md5")  # 下载完成后独立计算摘要。
    if actual_md5 != EXPECTED_MD5:  # 确认内容与固定发布版本一致。
        raise ValueError(f"归档MD5不匹配，临时原件已保留：{actual_md5}")  # 不解压或继续处理未知版本。
    archive = DEST / ARCHIVE_NAME  # 仅已核验文件使用正式文件名。
    part.rename(archive)  # 原子发布完整原件。
    extracted = {}  # 记录归档成员与本地文件的对应关系。
    with zipfile.ZipFile(archive) as bundle:  # 按固定相对文件名提取，不调用extractall。
        names = bundle.namelist()  # 读取归档目录，不执行文件。
        for relative in FILES:  # 每次只选择已知的作者数据或协议文件。
            matches = [name for name in names if name.endswith("/" + relative)]  # 保留实际归档根目录身份。
            if len(matches) != 1:  # 结构变化时中止，避免误取其他版本。
                raise ValueError(f"归档成员不唯一或缺失：{relative}，数量={len(matches)}")  # 不猜测替代文件。
            target = DEST / "source" / relative  # 本地路径只使用固定白名单名称。
            target.parent.mkdir(parents=True, exist_ok=True)  # 创建作者原目录层级。
            with target.open("xb") as stream:  # 不覆盖已有提取文件。
                stream.write(bundle.read(matches[0]))  # 原样写入通过ZIP校验的成员字节。
            extracted[relative] = {"archive_member": matches[0], "sha256": file_digest(target), "bytes": target.stat().st_size}  # 记录原件身份。
    labels = read_jsonl(DEST / "source/data/labels/labels.jsonl")  # 读取全部说明书。
    questions = read_jsonl(DEST / "source/data/qa/qa.jsonl")  # 独立读取全部题目。
    report = inventory(labels, questions)  # 只检查结构，不调用模型或检索器。
    manifest = {  # 固定下载出处、实际摘要与可复查清单。
        "status": "downloaded_inventory_only",  # 不表示数据适配、模型评测已经完成。
        "downloaded_at_utc": datetime.now(timezone.utc).isoformat(),  # 记录实际采集时间。
        "source_doi": "10.5281/zenodo.22073747",  # 指向不可变版本归档。
        "release": "benchmark",  # 保留作者版本名。
        "requested_url": URL, "final_url": final_url,  # 区分请求入口与实际地址。
        "archive_md5": actual_md5, "archive_sha256": file_digest(archive),  # 同时保存发布者校验和本地指纹。
        "archive_bytes": archive.stat().st_size, "files": extracted,  # 记录实际下载规模及所有提取文件。
        "inventory": report,  # 保存完整字段类型，不展示标准答案。
        "model_calls": 0, "retrieval_calls": 0,  # 明确这一步只准备原始数据。
    }  # 标准答案与标准证据仍只存在原始QA文件中。
    output = DEST / "source_manifest.json"  # 原始清单与数据放在同一版本目录。
    with output.open("x", encoding="utf-8") as stream:  # 保护本轮已生成的记录。
        json.dump(manifest, stream, ensure_ascii=False, indent=2)  # 保存可复查的完整信息。
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)  # 终端显示实际计数和字段类型。
    print(f"原件目录：{DEST}\n来源与核对清单：{output}", flush=True)  # 明确数据下载位置。


def build_label_split(labels, questions):  # 按标签及相同全文分组，不使用模型成绩或重写标准答案。
    by_id = {row["set_id"]: row for row in labels if row["set_id"].strip()}  # 无内容空记录不作为产品范围。
    source_ids = {row["set_id"] for row in questions}  # 只划分实际关联题目的标签。
    text_groups = defaultdict(list)  # 相同全文不能分到开发与留出两侧。
    for set_id in sorted(source_ids):  # 从稳定的输入顺序构建分组。
        digest = hashlib.sha256(by_id[set_id]["label_raw"].encode()).hexdigest()  # 精确全文相同才合并，不宣称语义去重。
        text_groups[digest].append(set_id)  # 不删除任何标签或题目。
    groups = sorted((sorted(group) for group in text_groups.values()), key=lambda group: group[0])  # 按组内最小set_id固定初始顺序。
    random.Random(42).shuffle(groups)  # 局部随机实例不改变程序其他位置的随机状态。
    dev_sources = {set_id for group in groups[:len(groups) // 5] for set_id in group}  # 前20%的完整组用于开发。
    splits = {}  # 两个划分使用同一字段布局。
    for name, sources in (("dev", dev_sources), ("heldout", source_ids - dev_sources)):  # 其他完整组保留作留出。
        selected = [row for row in questions if row["set_id"] in sources]  # 保留作者QA物理顺序。
        splits[name] = {  # 记录身份和任务分布，后续评测不重新抽样。
            "set_ids": sorted(sources),  # 允许核对标签隔离。
            "query_ids": [f"fdarxbench:{row['qid']}" for row in selected],  # 使用项目读取器相同命名空间。
            "label_count": len(sources), "question_count": len(selected),  # 同时记录产品数和题目分母。
            "task_counts": dict(sorted(Counter(row["task"] for row in selected).items())),  # 仅统计，不提供给生成模型。
        }  # 标准答案没有被重新生成或修改。
    return {  # 这是一份项目自划协议，不冒称作者官方划分。
        "dataset": "FDARxBench", "source_doi": "10.5281/zenodo.22073747",  # 绑定固定外部来源。
        "protocol": "project_label_group_split_v1_not_official_author_split",  # 明确报告协议归属。
        "group_key": "set_id_with_identical_full_label_texts_merged",  # 按产品身份与完全相同全文隔离。
        "algorithm": "Group question-associated set_ids by SHA256 of exact label_raw; sort groups by smallest set_id; shuffle groups with random.Random(42); first floor(group_count/5) groups are dev; rest heldout; retain original QA order within each split.",  # 保存可复现顺序。
        "seed": 42,  # 与初次冻结记录相同。
        "scope": "Disjoint set_ids and exact full-label texts; not a claim of unseen active ingredients, near-duplicate-free labels, or unseen question templates.",  # 不扩大分组保证。
        "source_sha256": {relative: file_digest(DEST / "source" / relative) for relative in ("data/labels/labels.jsonl", "data/qa/qa.jsonl")},  # 划分绑定原件。
        "usable_label_count": len(by_id), "question_associated_label_count": len(source_ids),  # 区分标签库与有题标签。
        "unused_label_count": len(by_id) - len(source_ids), "group_count": len(groups),  # 不丢弃无题标签语料。
        "exact_label_text_duplicate_groups": [group for group in sorted(groups) if len(group) > 1],  # 保留合并依据。
        "splits": splits, "model_calls": 0, "retrieval_calls": 0,  # 只做离线数据准备。
    }  # 不包含重新标注的医学结论。


def main(*, verify_only=False):  # 核验已有材料时不覆盖原件或划分。
    if not DEST.exists():  # 新克隆可以显式运行本工具获取作者原件。
        if verify_only: raise FileNotFoundError(DEST)  # 只核验模式不能隐式联网。
        download_originals()  # 首次采集保留字节进度、摘要与许可。
    manifest_path = DEST / "source_manifest.json"  # 失败留下的半包没有清单时应停止排查。
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))  # 不重写实际采集时间。
    archive = DEST / ARCHIVE_NAME  # 原ZIP持续保留，便于回查完整作者发布。
    if file_digest(archive, "md5") != EXPECTED_MD5: raise ValueError("archive MD5 differs from fixed release")  # 已有目录也不能跳过发布者校验。
    if file_digest(archive) != manifest["archive_sha256"]: raise ValueError("archive SHA256 differs from download manifest")  # 核对本地采集身份。
    for relative, item in manifest["files"].items():  # 原件与许可、协议文件一起核对。
        if relative not in FILES: raise ValueError("unexpected file in source manifest")  # 只访问固定白名单路径。
        if file_digest(DEST / "source" / relative) != item["sha256"]: raise ValueError(f"source file changed: {relative}")  # 不静默接受手工修改后的数据。
    if set(manifest["files"]) != set(FILES): raise ValueError("source manifest is incomplete")  # 不把残缺提取当作完整准备。
    labels = read_jsonl(DEST / "source/data/labels/labels.jsonl")  # 按物理行保留原字段。
    questions = read_jsonl(DEST / "source/data/qa/qa.jsonl")  # 标准答案只在本地原件中。
    observed = inventory(labels, questions)  # 复核实际数量，不强制网页声明数量。
    if observed != manifest["inventory"]: raise ValueError("inventory differs from download manifest")  # 发生差异时不覆盖历史记录。
    expected = build_label_split(labels, questions)  # 以固定原件独立重建分组结果。
    split_path = ROOT / "data/external/fdarxbench/prepared/label_split_v1.json"  # 与评测入口使用相同清单。
    if split_path.exists():  # 已冻结的原件只能核对。
        if json.loads(split_path.read_text(encoding="utf-8")) != expected: raise ValueError("existing split differs from fixed grouping protocol")  # 不因不匹配而重写划分。
    else:  # 首次准备时一次性生成清单。
        if verify_only: raise FileNotFoundError(split_path)  # 核验模式不创建数据。
        split_path.parent.mkdir(parents=True, exist_ok=True)  # 在项目data目录保存派生身份。
        with split_path.open("x", encoding="utf-8") as stream:  # 不覆盖并发创建或历史材料。
            json.dump(expected, stream, ensure_ascii=False, indent=2)  # 写入与初次冻结一致的格式。
    print(json.dumps({"status": "verified", "raw_label_record_count": observed["label_count"], "usable_label_count": expected["usable_label_count"], "question_count": observed["question_count"], "task_counts": observed["task_counts"], "publisher_declared_counts_match": observed["declared_counts_match"], "split_manifest_sha256": file_digest(split_path), "splits": {name: {key: value for key, value in split.items() if key not in ("query_ids", "set_ids")} for name, split in expected["splits"].items()}, "model_calls": 0, "retrieval_calls": 0}, ensure_ascii=False, indent=2), flush=True)  # 只输出数量和身份，不展示医学gold。


if __name__ == "__main__":  # 导入辅助函数用于本地软件检查时不下载。
    parser = argparse.ArgumentParser(description=__doc__)  # 沿用数据维护工具的独立CLI。
    parser.add_argument("--verify-only", action="store_true", help="只核对已有原件和固定划分，不下载或写入数据")  # 无需模型或密钥。
    args = parser.parse_args()  # 获取本次明确的准备方式。
    main(verify_only=args.verify_only)  # 模型与真实检索不属于此工具。
