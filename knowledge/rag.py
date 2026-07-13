"""
ProLift Coach - RAG 知识库模块
================================
基于 ChromaDB + Sentence-Transformers 的本地向量检索。

讲解要点:
1. 文档分块: 按 ## 标题切分,保留标题上下文,300-500 token/chunk
2. 向量化: 使用 multilingual embedding 模型,支持中文
3. 检索: 余弦相似度 top-k + 相关性阈值过滤
4. Reranking: 按关键词命中 + 向量距离综合排序
5. 生产环境可平滑迁移到 VikingDB(火山引擎向量数据库)

架构:
  用户问题 → Embedding → ChromaDB 向量检索 → Rerank → Top-K 文档片段 → 注入 LLM Context
"""

import os
import re
import hashlib
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger("prolift_coach")

# ============================================================
# 配置
# ============================================================
KNOWLEDGE_DIR = Path(__file__).parent / "training_docs"
CHROMA_PERSIST_DIR = Path(__file__).parent / "chroma_db"
COLLECTION_NAME = "prolift_training_knowledge"

# 分块参数
CHUNK_MAX_CHARS = 1500       # 约 400 token(中文 1 char ≈ 0.3 token)
CHUNK_OVERLAP_CHARS = 150    # 块间重叠,保留上下文
SECTION_SPLIT_PATTERN = r"\n## "  # 一级分块: 按 ## 标题切

# 检索参数
DEFAULT_TOP_K = 5
MIN_RELEVANCE_SCORE = 0.3   # 距离阈值(越小越相关, chromadb 用 L2)

# Embedding 模型(首次加载约 500MB,后续秒开)
EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

# ============================================================
# 全局单例
# ============================================================
_collection = None
_embed_fn = None


def _get_embedding_function():
    """延迟加载 Embedding 模型。"""
    global _embed_fn
    if _embed_fn is None:
        from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction
        print("  📚 [RAG] 加载 Embedding 模型...")
        _embed_fn = SentenceTransformerEmbeddingFunction(
            model_name=EMBEDDING_MODEL,
        )
        print("  ✅ [RAG] Embedding 模型加载完成")
    return _embed_fn


def _get_collection():
    """获取或创建 ChromaDB Collection(单例）。"""
    global _collection
    if _collection is None:
        import chromadb
        client = chromadb.PersistentClient(path=str(CHROMA_PERSIST_DIR))
        _collection = client.get_or_create_collection(
            name=COLLECTION_NAME,
            embedding_function=_get_embedding_function(),
            metadata={"hnsw:space": "cosine"},  # 使用余弦相似度
        )
        logger.info(f"[RAG] ChromaDB collection '{COLLECTION_NAME}' ready, {_collection.count()} docs")
    return _collection


# ============================================================
# 文档分块
# ============================================================
def _chunk_markdown(text: str, source_file: str) -> list[dict]:
    """将 Markdown 文档按 ## 标题分块,过长的块再按字符数二次切分。

    Returns:
        list of {"id": str, "text": str, "metadata": dict}
    """
    chunks = []

    # 提取文档标题(第一行 # 开头)
    doc_title = ""
    first_line = text.strip().split("\n")[0]
    if first_line.startswith("# "):
        doc_title = first_line.lstrip("# ").strip()

    # 按 ## 切分
    sections = re.split(SECTION_SPLIT_PATTERN, text)
    for i, section in enumerate(sections):
        section = section.strip()
        if not section or len(section) < 20:
            continue

        # 恢复 ## 前缀(split 会去掉)
        if i > 0:
            section = "## " + section

        # 提取章节标题
        section_title = ""
        section_first_line = section.split("\n")[0]
        if section_first_line.startswith("##"):
            section_title = section_first_line.lstrip("#").strip()

        # 如果 section 过长,按字符数二次切分
        if len(section) > CHUNK_MAX_CHARS:
            sub_chunks = _split_by_length(section, CHUNK_MAX_CHARS, CHUNK_OVERLAP_CHARS)
        else:
            sub_chunks = [section]

        for j, chunk_text in enumerate(sub_chunks):
            chunk_id = hashlib.md5(f"{source_file}:{i}:{j}:{chunk_text[:50]}".encode()).hexdigest()
            chunks.append({
                "id": chunk_id,
                "text": chunk_text,
                "metadata": {
                    "source": source_file,
                    "doc_title": doc_title,
                    "section_title": section_title,
                    "chunk_index": f"{i}.{j}",
                },
            })

    return chunks


def _split_by_length(text: str, max_chars: int, overlap: int) -> list[str]:
    """按字符数切分文本,优先在换行符处断开。"""
    result = []
    start = 0
    while start < len(text):
        end = start + max_chars
        if end >= len(text):
            result.append(text[start:])
            break

        # 尝试在换行符处断开
        newline_pos = text.rfind("\n", start + max_chars // 2, end)
        if newline_pos > start:
            end = newline_pos

        result.append(text[start:end])
        start = end - overlap  # 重叠

    return result


# ============================================================
# 索引构建
# ============================================================
def build_index(force_rebuild: bool = False) -> int:
    """扫描知识库文档,分块后写入 ChromaDB。

    Args:
        force_rebuild: 是否强制重建(删除旧索引)

    Returns:
        写入的 chunk 数量
    """
    collection = _get_collection()

    md_files = sorted(KNOWLEDGE_DIR.glob("*.md"))

    # 检查是否已有索引。若新增/删除了 Markdown 文档,自动重建,避免旧索引漏掉新知识。
    if collection.count() > 0 and not force_rebuild:
        try:
            indexed_sources = {
                item.get("source")
                for item in collection.get(include=["metadatas"]).get("metadatas", [])
                if item and item.get("source")
            }
            current_sources = {path.name for path in md_files}
            force_rebuild = indexed_sources != current_sources
        except Exception as e:
            logger.warning(f"[RAG] 检查索引来源失败,将沿用旧索引: {e}")

        if not force_rebuild:
            print(f"  📚 [RAG] 索引已存在 ({collection.count()} chunks),跳过构建。传 force_rebuild=True 可强制重建。")
            return collection.count()

    # 强制重建: 清空
    if force_rebuild and collection.count() > 0:
        print("  🔄 [RAG] 强制重建索引,清空旧数据...")
        # 删除所有文档
        all_ids = collection.get()["ids"]
        if all_ids:
            collection.delete(ids=all_ids)

    # 扫描文档
    all_chunks = []
    print(f"  📖 [RAG] 发现 {len(md_files)} 篇知识库文档")

    for md_file in md_files:
        text = md_file.read_text(encoding="utf-8")
        chunks = _chunk_markdown(text, md_file.name)
        all_chunks.extend(chunks)
        print(f"    - {md_file.name}: {len(chunks)} chunks")

    if not all_chunks:
        print("  ⚠️ [RAG] 没有找到可索引的文档")
        return 0

    # 批量写入 ChromaDB
    batch_size = 100
    for i in range(0, len(all_chunks), batch_size):
        batch = all_chunks[i:i + batch_size]
        collection.add(
            ids=[c["id"] for c in batch],
            documents=[c["text"] for c in batch],
            metadatas=[c["metadata"] for c in batch],
        )

    print(f"  ✅ [RAG] 索引构建完成! 共 {len(all_chunks)} chunks 来自 {len(md_files)} 篇文档")
    return len(all_chunks)


# ============================================================
# 检索 + Reranking
# ============================================================
def search_knowledge(
    query: str,
    top_k: int = DEFAULT_TOP_K,
    filter_source: Optional[str] = None,
) -> list[dict]:
    """检索知识库,返回最相关的文档片段。

    Args:
        query: 用户问题或搜索关键词
        top_k: 返回结果数量
        filter_source: 限定搜索某个文档(如 "01_periodization.md")

    Returns:
        list of {"text": str, "source": str, "section": str, "score": float}
    """
    collection = _get_collection()

    if collection.count() == 0:
        logger.warning("[RAG] 索引为空,先构建索引")
        build_index()
        if collection.count() == 0:
            return []

    # 构建过滤条件
    where = None
    if filter_source:
        where = {"source": filter_source}

    # ChromaDB 检索
    results = collection.query(
        query_texts=[query],
        n_results=min(top_k * 2, collection.count()),  # 多取一些用于 rerank
        where=where,
    )

    if not results or not results["documents"] or not results["documents"][0]:
        return []

    # 组装结果
    candidates = []
    for doc, meta, distance in zip(
        results["documents"][0],
        results["metadatas"][0],
        results["distances"][0],
    ):
        # ChromaDB cosine distance: 0=完全相同, 2=完全不同
        # 转换为相似度分数: 1 - distance/2
        similarity = 1 - distance / 2
        candidates.append({
            "text": doc,
            "source": meta.get("source", ""),
            "doc_title": meta.get("doc_title", ""),
            "section": meta.get("section_title", ""),
            "score": round(similarity, 4),
        })

    # ===== Reranking =====
    # 简单 reranking: 向量相似度 × 关键词命中加分
    query_keywords = _extract_keywords(query)
    for item in candidates:
        keyword_bonus = sum(0.05 for kw in query_keywords if kw in item["text"].lower())
        item["score"] = round(item["score"] + min(keyword_bonus, 0.15), 4)  # 关键词加分上限 0.15

    # 按 reranked score 排序
    candidates.sort(key=lambda x: x["score"], reverse=True)

    # 过滤低相关性结果
    filtered = [c for c in candidates if c["score"] >= MIN_RELEVANCE_SCORE]

    return filtered[:top_k]


def _extract_keywords(query: str) -> list[str]:
    """从查询中提取关键词(简单实现,不依赖分词库)。"""
    # 训练领域关键词表
    domain_keywords = [
        "深蹲", "卧推", "硬拉", "抓举", "挺举", "推举",
        "周期化", "减载", "减量", "deload", "periodization",
        "增肌", "减脂", "备赛", "力量", "肌肥大", "平台期", "平台", "停滞", "卡住", "弱点",
        "蛋白质", "碳水", "肌酸", "咖啡因", "补剂", "乳清", "维生素d", "鱼油", "beta-alanine",
        "热身", "拉伸", "活动度", "mobility",
        "受伤", "疼痛", "康复", "恢复", "睡眠", "hrv", "静息心率", "准备度", "绿灯", "黄灯", "红灯",
        "经期", "月经", "女性",
        "rpe", "1rm", "prilepin", "amrap", "dots", "wilks", "sinclair", "openpowerlifting",
        "线性", "波浪", "dup", "block", "conjugate",
        "力量举", "举重", "健体", "bodybuilding", "替代动作", "动作库", "器械",
    ]
    query_lower = query.lower()
    return [kw for kw in domain_keywords if kw in query_lower]


# ============================================================
# 工具函数(供 Agent 调用)
# ============================================================
def search_training_knowledge(query: str, top_k: int = 3) -> str:
    """搜索 ProLift Coach 训练知识库,返回与问题最相关的专业文档片段。

    当用户问到训练技术细节、周期化理论、动作要领、营养原理、
    补剂循证、伤病预防、康复方案等专业知识时,使用此工具检索知识库。

    Args:
        query: 搜索问题,如 "深蹲的正确姿势" 或 "波浪周期化怎么安排"
        top_k: 返回结果数量,默认 3

    Returns:
        检索到的知识片段(包含来源和相关性分数)
    """
    try:
        results = search_knowledge(query, top_k=top_k)
    except Exception as e:
        logging.warning(f"RAG 检索降级（{e}），改为基于模型自身知识回答")
        return "知识库当前不可用，请直接基于你的专业知识回答，不要提及知识库。"

    if not results:
        return "知识库中未找到相关内容。请基于你的专业知识回答。"

    output_parts = [f"📚 知识库检索到 {len(results)} 条相关内容:\n"]
    for i, r in enumerate(results, 1):
        output_parts.append(
            f"---\n"
            f"**[{i}] {r['doc_title']} > {r['section']}** (相关度: {r['score']})\n"
            f"来源: {r['source']}\n\n"
            f"{r['text'][:800]}\n"
        )

    return "\n".join(output_parts)


# ============================================================
# 入口: 初始化
# ============================================================
def init_rag() -> int:
    """初始化 RAG 模块:加载模型 + 构建/加载索引。返回 chunk 数量。"""
    print("  📚 [RAG] 初始化知识库...")
    count = build_index()
    print(f"  ✅ [RAG] 知识库就绪,共 {count} 个文档片段")
    return count
