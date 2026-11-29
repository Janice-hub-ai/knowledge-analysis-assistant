"""Generate Chinese QA test PDF documents for QA_TEST_PLAN.

Creates three PDFs used by Section O (文档替换与多场景验证):
1. chinese_technical_doc.pdf  — 纯中文技术文档 (~8 页)
2. chinese_table_chart_doc.pdf — 含中文表格和流程图的文档 (~6 页, 含图片)
3. chinese_long_doc.pdf        — 30+ 页中文长文档

Usage:
    python tests/fixtures/generate_qa_test_pdfs.py
"""

from __future__ import annotations

import io
import os
from pathlib import Path

from PIL import Image as PILImage, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image,
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# ---------------------------------------------------------------------------
# Font helpers
# ---------------------------------------------------------------------------

_CHINESE_FONT: str | None = None


def _register_chinese_font() -> str:
    """Register a Chinese TrueType font and return its name."""
    global _CHINESE_FONT
    if _CHINESE_FONT is not None:
        return _CHINESE_FONT

    candidates = [
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simsun.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont("ChineseFont", path))
                _CHINESE_FONT = "ChineseFont"
                return _CHINESE_FONT
            except Exception:
                continue

    _CHINESE_FONT = "Helvetica"
    return _CHINESE_FONT


# ---------------------------------------------------------------------------
# Shared style factory
# ---------------------------------------------------------------------------


def _make_styles():
    font = _register_chinese_font()
    base = getSampleStyleSheet()

    title = ParagraphStyle(
        "ZH_Title", parent=base["Heading1"], fontName=font, fontSize=24,
        textColor=colors.HexColor("#1a1a1a"), spaceAfter=30, alignment=TA_CENTER,
    )
    h1 = ParagraphStyle(
        "ZH_H1", parent=base["Heading2"], fontName=font, fontSize=18,
        textColor=colors.HexColor("#2c3e50"), spaceAfter=14, spaceBefore=20,
    )
    h2 = ParagraphStyle(
        "ZH_H2", parent=base["Heading3"], fontName=font, fontSize=14,
        textColor=colors.HexColor("#34495e"), spaceAfter=10, spaceBefore=14,
    )
    body = ParagraphStyle(
        "ZH_Body", parent=base["BodyText"], fontName=font, fontSize=11,
        alignment=TA_JUSTIFY, spaceAfter=12, leading=18,
    )
    code = ParagraphStyle(
        "ZH_Code", parent=base["Code"], fontName="Courier", fontSize=9,
        spaceAfter=10, leading=13, leftIndent=20, backColor=colors.HexColor("#f5f5f5"),
    )
    caption = ParagraphStyle(
        "ZH_Caption", parent=base["Normal"], fontName=font, fontSize=9,
        alignment=TA_CENTER, textColor=colors.grey, spaceAfter=12,
    )
    return {"title": title, "h1": h1, "h2": h2, "body": body, "code": code,
            "caption": caption, "normal": base["Normal"]}


def _table_style(header_color: str = "#2c3e50"):
    return TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(header_color)),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
        ("FONTNAME", (0, 0), (-1, -1), _register_chinese_font()),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f0f0f0")]),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 10),
    ])


def _create_chart_image(width: int, height: int, title: str, chart_type: str = "bar") -> io.BytesIO:
    """Create a simple chart-like image for embedding in PDFs."""
    img = PILImage.new("RGB", (width, height), color="white")
    draw = ImageDraw.Draw(img)

    # border
    draw.rectangle([2, 2, width - 3, height - 3], outline="#2c3e50", width=2)

    if chart_type == "bar":
        # simple bar chart
        bar_colors = ["#3498db", "#e74c3c", "#2ecc71", "#f39c12", "#9b59b6"]
        bar_w = width // 8
        base_y = height - 40
        for i, c in enumerate(bar_colors):
            h = 30 + (i * 25 + 40) % (height - 100)
            x0 = 40 + i * (bar_w + 15)
            draw.rectangle([x0, base_y - h, x0 + bar_w, base_y], fill=c)
    elif chart_type == "flow":
        # simple flow-chart boxes
        boxes = [
            (50, 30, 180, 70, "#3498db", "文档输入"),
            (50, 100, 180, 140, "#2ecc71", "文本分块"),
            (50, 170, 180, 210, "#e74c3c", "向量编码"),
            (220, 100, 350, 140, "#f39c12", "BM25索引"),
            (220, 170, 350, 210, "#9b59b6", "混合检索"),
        ]
        for x0, y0, x1, y1, c, _label in boxes:
            draw.rectangle([x0, y0, x1, y1], fill=c, outline="#2c3e50")
        # arrows (simple lines)
        draw.line([(130, 70), (130, 100)], fill="#2c3e50", width=2)
        draw.line([(130, 140), (130, 170)], fill="#2c3e50", width=2)
        draw.line([(180, 120), (220, 120)], fill="#2c3e50", width=2)
        draw.line([(285, 140), (285, 170)], fill="#2c3e50", width=2)
    elif chart_type == "pie":
        cx, cy, r = width // 2, height // 2, min(width, height) // 3
        slices = [(0, 120, "#3498db"), (120, 200, "#e74c3c"), (200, 280, "#2ecc71"), (280, 360, "#f39c12")]
        for start, end, c in slices:
            draw.pieslice([cx - r, cy - r, cx + r, cy + r], start, end, fill=c, outline="white")

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


# ===================================================================
# 1. 纯中文技术文档 (~8 页)
# ===================================================================

def generate_chinese_technical_doc(output: Path) -> None:
    doc = SimpleDocTemplate(str(output), pagesize=A4,
                            rightMargin=50, leftMargin=50,
                            topMargin=50, bottomMargin=30)
    s = _make_styles()
    elems: list = []

    # 封面
    elems.append(Spacer(1, 2 * inch))
    elems.append(Paragraph("大语言模型应用开发技术指南", s["title"]))
    elems.append(Spacer(1, 0.3 * inch))
    elems.append(Paragraph("——从 RAG 到 Agent 的实战手册", s["h2"]))
    elems.append(Spacer(1, 0.5 * inch))
    cover = [
        ["作者", "Modular RAG 项目组"],
        ["版本", "v1.0 — 2026 年 2 月"],
        ["分类", "内部技术文档 / QA 测试用"],
    ]
    t = Table(cover, colWidths=[1.5 * inch, 4 * inch])
    t.setStyle(_table_style())
    elems.append(t)
    elems.append(PageBreak())

    # 目录
    elems.append(Paragraph("目录", s["h1"]))
    toc = [
        "第一章  大语言模型基础概念",
        "第二章  检索增强生成（RAG）架构设计",
        "第三章  文档分块策略详解",
        "第四章  向量检索与混合搜索",
        "第五章  重排序机制与评估方法",
        "第六章  Agent 与工具调用",
        "第七章  生产部署与性能优化",
    ]
    for item in toc:
        elems.append(Paragraph(item, s["body"]))
    elems.append(PageBreak())

    # ---- 第一章 ----
    elems.append(Paragraph("第一章  大语言模型基础概念", s["h1"]))
    elems.append(Paragraph(
        "大语言模型（Large Language Model, LLM）是基于 Transformer 架构，"
        "通过海量文本数据进行预训练而得到的深度神经网络。代表性模型包括 GPT-4、Claude、"
        "DeepSeek 等。LLM 的核心思想是将自然语言建模为 Token 序列的概率分布，通过"
        "自回归方式逐个 Token 生成文本。", s["body"]))
    elems.append(Paragraph(
        "与传统 NLP 方法相比，LLM 具有以下关键优势：", s["body"]))
    advantages = [
        "强大的上下文理解能力，能够处理长文档和复杂指令",
        "Few-shot 和 Zero-shot 学习能力，无需大量标注数据",
        "跨任务泛化能力，同一模型可完成翻译、摘要、QA 等多种任务",
        "支持多轮对话和思维链（Chain-of-Thought）推理",
    ]
    for a in advantages:
        elems.append(Paragraph(f"• {a}", s["body"]))

    elems.append(Paragraph("1.1 Transformer 架构要点", s["h2"]))
    elems.append(Paragraph(
        "Transformer 架构最初由 Vaswani 等人在 2017 年提出（Attention Is All You Need），"
        "其核心组件包括多头自注意力机制（Multi-Head Self-Attention）、前馈神经网络（FFN）、"
        "层归一化（Layer Normalization）和残差连接（Residual Connection）。在 LLM 中，"
        "通常只使用 Decoder 部分，通过因果注意力掩码实现自回归生成。", s["body"]))
    elems.append(Paragraph(
        "注意力计算的核心公式为 Attention(Q,K,V) = softmax(QK^T / √d_k) V，其中 Q、K、V "
        "分别代表查询、键和值矩阵，d_k 为键向量维度。多头注意力将输入投影到 h 个不同的子空间，"
        "并行计算注意力后拼接输出。", s["body"]))

    elems.append(Paragraph("1.2 Tokenization 与词表", s["h2"]))
    elems.append(Paragraph(
        "分词（Tokenization）是将原始文本转化为模型可处理的整数序列的关键步骤。"
        "常见的子词分词算法包括 BPE（Byte Pair Encoding）、WordPiece 和 SentencePiece。"
        "中文场景下，BPE 通常将每个汉字作为一个或多个 Token，因此中文文本的 Token 数量"
        "往往多于等长的英文文本。这对 RAG 系统的 Chunk 大小设计有直接影响。", s["body"]))
    elems.append(PageBreak())

    # ---- 第二章 ----
    elems.append(Paragraph("第二章  检索增强生成（RAG）架构设计", s["h1"]))
    elems.append(Paragraph(
        "RAG（Retrieval-Augmented Generation）将信息检索与文本生成相结合，通过"
        "在生成时引入外部知识库的相关文档片段，显著减少 LLM 的幻觉问题，同时使模型"
        "能够回答超出训练数据范围的实时性问题。", s["body"]))

    elems.append(Paragraph("2.1 Naive RAG vs Advanced RAG", s["h2"]))
    elems.append(Paragraph(
        "Naive RAG 采用最简单的「检索-拼接-生成」流程：将用户查询编码为向量，"
        "在向量数据库中检索 Top-K 相似文档，拼接到 Prompt 中交由 LLM 生成回答。"
        "其缺点包括：检索质量受限于单一向量相似度、缺乏重排序机制、"
        "无法处理多跳推理等。", s["body"]))
    elems.append(Paragraph(
        "Advanced RAG 在 Naive RAG 基础上引入多项优化：查询改写（Query Rewriting）、"
        "混合检索（Hybrid Search combining Dense + Sparse）、重排序（Reranking via "
        "Cross-Encoder 或 LLM）、以及文档分块优化（Smart Chunking + Metadata Enrichment）。"
        "本项目实现了完整的 Advanced RAG 链路。", s["body"]))

    elems.append(Paragraph("2.2 Modular RAG 设计理念", s["h2"]))
    elems.append(Paragraph(
        "Modular RAG 将 RAG 流程分解为可独立替换的模块：Loader → Splitter → Transformer → "
        "Embedder → Vector Store → Retriever → Reranker → Generator。每个模块定义抽象接口，"
        "通过工厂模式和配置文件驱动实例化，实现「乐高积木式」的灵活组合。", s["body"]))
    elems.append(Paragraph(
        "这种设计的核心优势在于：可以在不修改代码的情况下，通过 settings.yaml 一键切换"
        " LLM Provider（Azure / DeepSeek / Ollama）、Embedding 模型、Reranker 策略等，"
        "极大地方便了 A/B 测试和技术选型。", s["body"]))
    elems.append(PageBreak())

    # ---- 第三章 ----
    elems.append(Paragraph("第三章  文档分块策略详解", s["h1"]))
    elems.append(Paragraph(
        "文档分块（Chunking）是 RAG 系统中决定检索质量的关键环节。分块过大会导致检索"
        "噪声增加、LLM 上下文利用率下降；分块过小则会丢失语义上下文，影响回答连贯性。", s["body"]))

    elems.append(Paragraph("3.1 常见分块方法", s["h2"]))
    methods = [
        ["方法", "原理", "适用场景"],
        ["固定长度切分", "按字符数或 Token 数等分", "结构简单的纯文本"],
        ["递归字符切分", "按分隔符优先级递归切分", "通用文档（推荐）"],
        ["语义分块", "基于 Embedding 相似度判断边界", "长文档、主题多变"],
        ["Markdown 切分", "按标题层级切分", "Markdown / 技术文档"],
    ]
    mt = Table(methods, colWidths=[1.8 * inch, 2.5 * inch, 2 * inch])
    mt.setStyle(_table_style("#27ae60"))
    elems.append(mt)
    elems.append(Spacer(1, 0.2 * inch))

    elems.append(Paragraph("3.2 Chunk 增强：Refiner 与 Metadata Enrichment", s["h2"]))
    elems.append(Paragraph(
        "原始切分后的 Chunk 可能存在截断不自然、缺乏上下文等问题。Chunk Refiner 利用 LLM "
        "对 Chunk 文本进行改写润色，使其更加自包含、语义完整。Metadata Enricher 则为每个 "
        "Chunk 生成 title、summary 和 tags 元信息，在检索阶段可用于辅助过滤和排序。", s["body"]))
    elems.append(Paragraph(
        "图片处理方面，系统会提取 PDF 中的嵌入图片，调用 Vision LLM（如 GPT-4o）生成中文"
        "图片描述（Image Caption），并将描述文本注入对应 Chunk 的 metadata 中，从而实现"
        "跨模态检索——用户可以通过文字查询来找到相关的图表和图片内容。", s["body"]))
    elems.append(PageBreak())

    # ---- 第四章 ----
    elems.append(Paragraph("第四章  向量检索与混合搜索", s["h1"]))
    elems.append(Paragraph(
        "向量检索（Dense Retrieval）通过将文本编码为高维稠密向量，利用余弦相似度或内积"
        "计算语义相似性，是现代信息检索的核心技术。常用的 Embedding 模型包括 OpenAI "
        "text-embedding-ada-002（1536 维）、BGE 系列（768/1024 维）等。", s["body"]))

    elems.append(Paragraph("4.1 BM25 稀疏检索", s["h2"]))
    elems.append(Paragraph(
        "BM25（Best Matching 25）是经典的概率检索模型，基于词频（TF）和逆文档频率（IDF）"
        "计算文档与查询的相关性。其优势在于对精确关键词匹配的处理非常有效，特别是专有名词、"
        "错别字等场景下表现优于纯语义检索。本项目使用 jieba 分词 + rank_bm25 库实现中文 "
        "BM25 检索。", s["body"]))

    elems.append(Paragraph("4.2 RRF 融合算法", s["h2"]))
    elems.append(Paragraph(
        "Reciprocal Rank Fusion (RRF) 是一种简单高效的排名融合算法，公式为："
        "score(d) = Σ 1/(k + rank_i(d))，其中 k 为平滑常数（默认 60），rank_i(d) 为"
        "文档 d 在第 i 个排名列表中的位置。RRF 的优势在于不依赖原始分数的量纲，"
        "可以直接融合不同检索方法的排名结果。", s["body"]))

    elems.append(Paragraph("4.3 ChromaDB 向量存储", s["h2"]))
    elems.append(Paragraph(
        "ChromaDB 是一个轻量级的开源向量数据库，支持 Embedding 存储、元数据过滤和近似最近邻"
        "（ANN）搜索。本项目使用 ChromaDB 持久化存储模式，数据保存在本地 SQLite 文件中，"
        "适合个人项目和中小规模应用场景。", s["body"]))
    elems.append(PageBreak())

    # ---- 第五章 ----
    elems.append(Paragraph("第五章  重排序机制与评估方法", s["h1"]))
    elems.append(Paragraph(
        "重排序（Reranking）是 RAG 的精排阶段，在粗排召回的候选集基础上进行更精细的相关性"
        "评估。常见方案包括 Cross-Encoder Reranker 和 LLM Reranker 两种。", s["body"]))

    elems.append(Paragraph("5.1 Cross-Encoder vs Bi-Encoder", s["h2"]))
    elems.append(Paragraph(
        "Bi-Encoder（双塔模型）将查询和文档分别编码为独立向量，通过余弦相似度计算匹配度，"
        "速度快但精度有限。Cross-Encoder 将查询和文档拼接后同时输入模型，通过注意力机制"
        "捕捉细粒度交互，精度更高但速度较慢。RAG 中通常使用 Bi-Encoder 做粗排，"
        "Cross-Encoder 做精排。", s["body"]))

    elems.append(Paragraph("5.2 评估指标", s["h2"]))
    metrics_data = [
        ["指标名称", "类型", "说明"],
        ["Hit Rate", "检索指标", "Top-K 结果中是否包含正确文档"],
        ["MRR", "检索指标", "正确文档首次出现位置的倒数"],
        ["Faithfulness", "生成指标 (Ragas)", "生成答案是否忠实于检索上下文"],
        ["Answer Relevancy", "生成指标 (Ragas)", "生成答案与用户问题的相关度"],
        ["Context Precision", "生成指标 (Ragas)", "检索上下文中相关信息的占比"],
    ]
    et = Table(metrics_data, colWidths=[1.8 * inch, 1.5 * inch, 3 * inch])
    et.setStyle(_table_style("#8e44ad"))
    elems.append(et)
    elems.append(PageBreak())

    # ---- 第六章 ----
    elems.append(Paragraph("第六章  Agent 与工具调用", s["h1"]))
    elems.append(Paragraph(
        "Agent 是指能够自主规划任务、调用外部工具来完成复杂目标的 AI 系统。"
        "与简单的 RAG 查询不同，Agent 可以根据用户指令自动分解任务、选择合适的工具"
        "（如搜索引擎、计算器、代码执行器），迭代执行直到获得满意结果。", s["body"]))

    elems.append(Paragraph("6.1 MCP 协议", s["h2"]))
    elems.append(Paragraph(
        "Model Context Protocol（MCP）是 Anthropic 提出的标准化 AI 模型与外部工具交互的协议。"
        "它定义了工具发现（tools/list）、工具调用（tools/call）等 JSON-RPC 2.0 接口标准。"
        "本项目实现了一个 MCP Server，暴露了 query_knowledge_hub、list_collections 和 "
        "get_document_summary 三个工具，可被 VS Code Copilot 或 Claude Desktop 直接调用。", s["body"]))

    elems.append(Paragraph("6.2 ReAct 推理模式", s["h2"]))
    elems.append(Paragraph(
        "ReAct（Reasoning + Acting）是一种将推理与行动交替进行的 Agent 模式。"
        "LLM 先进行推理思考（Thought），然后选择一个行动（Action），观察行动结果"
        "（Observation），再继续推理，循环往复直到得出最终答案。这种模式使 Agent 的"
        "决策过程更加透明、可调试。", s["body"]))
    elems.append(PageBreak())

    # ---- 第七章 ----
    elems.append(Paragraph("第七章  生产部署与性能优化", s["h1"]))
    elems.append(Paragraph(
        "将 RAG 系统从开发环境部署到生产环境需要考虑多个维度：服务可用性、响应延迟、"
        "数据安全和成本控制。以下是关键优化策略。", s["body"]))

    elems.append(Paragraph("7.1 缓存策略", s["h2"]))
    elems.append(Paragraph(
        "对于重复或相似的查询，可以引入语义缓存（Semantic Cache）：将查询向量与缓存库中的"
        "历史查询进行相似度匹配，若超过阈值则直接返回缓存结果，避免重复的 Embedding 计算"
        "和 LLM 调用，显著降低延迟和成本。", s["body"]))

    elems.append(Paragraph("7.2 批处理与异步", s["h2"]))
    elems.append(Paragraph(
        "Embedding 计算和 LLM 调用是 RAG 链路中最耗时的环节。通过批量 Embedding "
        "（将多个 Chunk 合并为一次 API 调用）和异步并发（asyncio / ThreadPool），"
        "可以大幅提升数据摄取和查询的吞吐量。本项目的 BatchProcessor 组件实现了"
        "可配置的批量大小和并发度。", s["body"]))

    elems.append(Paragraph("7.3 可观测性", s["h2"]))
    elems.append(Paragraph(
        "生产系统必须具备完善的可观测性能力。本项目通过结构化日志（JSON Lines 格式）、"
        "全链路 Trace（记录每个阶段的输入/输出/耗时）和 Streamlit Dashboard 三位一体"
        "实现可视化监控。每次摄取和查询操作都会自动生成 Trace 记录，便于问题排查和性能分析。", s["body"]))

    # Build
    doc.build(elems)
    print(f"✅ Generated: {output}")


# ===================================================================
# 2. 含中文表格和流程图的文档 (~6 页, 含图片)
# ===================================================================

def generate_chinese_table_chart_doc(output: Path) -> None:
    doc = SimpleDocTemplate(str(output), pagesize=A4,
                            rightMargin=50, leftMargin=50,
                            topMargin=50, bottomMargin=30)
    s = _make_styles()
    elems: list = []

    # 封面
    elems.append(Spacer(1, 2 * inch))
    elems.append(Paragraph("RAG 系统性能评测报告", s["title"]))
    elems.append(Spacer(1, 0.3 * inch))
    elems.append(Paragraph("含表格与流程图 · QA 测试用", s["h2"]))
    elems.append(Spacer(1, 0.5 * inch))
    cover = [
        ["文档类型", "性能评测报告"],
        ["版本", "v1.0 — 2026 年 2 月"],
        ["用途", "QA 测试 / Section O"],
    ]
    ct = Table(cover, colWidths=[1.5 * inch, 4 * inch])
    ct.setStyle(_table_style())
    elems.append(ct)
    elems.append(PageBreak())

    # ---- 第一章：系统架构流程图 ----
    elems.append(Paragraph("第一章  RAG 系统整体架构", s["h1"]))
    elems.append(Paragraph(
        "下图展示了 Modular RAG 系统的核心处理流程。文档从输入到最终检索结果，"
        "依次经过加载、分块、增强、编码、存储五个阶段。", s["body"]))

    # 流程图
    flow_buf = _create_chart_image(400, 250, "RAG Pipeline", "flow")
    elems.append(Image(flow_buf, width=5 * inch, height=3 * inch))
    elems.append(Paragraph("图 1：RAG 数据摄取流程图", s["caption"]))
    elems.append(Spacer(1, 0.2 * inch))

    elems.append(Paragraph(
        "如图 1 所示，文档首先通过 Loader 模块进行解析（支持 PDF、Markdown、Word 等格式），"
        "提取纯文本和嵌入图片。随后进入 Splitter 模块进行智能分块，再通过 Transformer 模块"
        "进行 LLM 增强（Chunk 精炼 + 元数据生成 + 图片描述）。最后经 Embedder 编码为向量，"
        "存入 ChromaDB 和 BM25 索引。", s["body"]))
    elems.append(PageBreak())

    # ---- 第二章：Embedding 模型对比 ----
    elems.append(Paragraph("第二章  Embedding 模型性能对比", s["h1"]))
    elems.append(Paragraph(
        "不同 Embedding 模型在维度、速度、成本和质量上各有差异。下表对比了常用模型的关键参数。", s["body"]))

    embed_data = [
        ["模型名称", "维度", "延迟(ms)", "成本", "中文质量"],
        ["text-embedding-ada-002", "1536", "25", "$0.0001/1K tokens", "良好"],
        ["text-embedding-3-small", "1536", "20", "$0.00002/1K tokens", "良好"],
        ["text-embedding-3-large", "3072", "35", "$0.00013/1K tokens", "优秀"],
        ["BGE-large-zh", "1024", "15", "免费（本地）", "优秀"],
        ["GTE-large-zh", "1024", "18", "免费（本地）", "优秀"],
        ["M3E-base", "768", "12", "免费（本地）", "良好"],
    ]
    et = Table(embed_data, colWidths=[2 * inch, 0.8 * inch, 0.9 * inch, 1.8 * inch, 0.9 * inch])
    et.setStyle(_table_style("#2980b9"))
    elems.append(et)
    elems.append(Paragraph("表 1：主流 Embedding 模型参数对比", s["caption"]))
    elems.append(Spacer(1, 0.2 * inch))

    # 柱状图
    bar_buf = _create_chart_image(450, 250, "Embedding 延迟对比", "bar")
    elems.append(Image(bar_buf, width=5 * inch, height=2.8 * inch))
    elems.append(Paragraph("图 2：各 Embedding 模型延迟对比（ms）", s["caption"]))
    elems.append(PageBreak())

    # ---- 第三章：检索策略对比 ----
    elems.append(Paragraph("第三章  检索策略性能对比", s["h1"]))
    elems.append(Paragraph(
        "混合检索（Hybrid Search）结合了稠密向量和稀疏关键词两种检索方式的优势。"
        "下表展示了不同检索策略在标准测试集上的表现。", s["body"]))

    retrieval_data = [
        ["检索策略", "Precision@5", "Recall@10", "NDCG@10", "平均延迟(ms)"],
        ["纯稠密检索", "0.72", "0.65", "0.78", "45"],
        ["纯稀疏检索 (BM25)", "0.68", "0.71", "0.73", "28"],
        ["混合检索 (RRF)", "0.80", "0.78", "0.84", "65"],
        ["混合检索 + Cross-Encoder", "0.85", "0.82", "0.88", "89"],
        ["混合检索 + LLM Rerank", "0.83", "0.80", "0.87", "320"],
    ]
    rt = Table(retrieval_data, colWidths=[2.2 * inch, 1.1 * inch, 1.1 * inch, 1.1 * inch, 1.2 * inch])
    rt.setStyle(_table_style("#27ae60"))
    elems.append(rt)
    elems.append(Paragraph("表 2：检索策略性能对比", s["caption"]))
    elems.append(Spacer(1, 0.3 * inch))

    elems.append(Paragraph(
        "从表 2 可以看出，混合检索 + Cross-Encoder 重排的方案在精度指标上表现最佳，"
        "但延迟也相对较高。纯 BM25 检索延迟最低，但精度不够理想。实际部署中需要根据"
        "业务场景在精度和延迟之间做权衡。", s["body"]))
    elems.append(PageBreak())

    # ---- 第四章：分块参数实验 ----
    elems.append(Paragraph("第四章  分块参数调优实验", s["h1"]))
    elems.append(Paragraph(
        "Chunk Size 和 Chunk Overlap 是分块策略中最重要的两个超参数。下表展示了"
        "不同参数组合对检索质量的影响。", s["body"]))

    chunk_exp = [
        ["Chunk Size", "Overlap", "Chunk 数量", "Hit Rate", "MRR", "备注"],
        ["256", "50", "48", "0.65", "0.58", "分块过小，上下文丢失"],
        ["512", "100", "26", "0.78", "0.72", "较好平衡"],
        ["1000", "200", "14", "0.82", "0.76", "推荐配置"],
        ["1500", "300", "10", "0.75", "0.70", "分块偏大，噪声增加"],
        ["2000", "400", "8", "0.68", "0.62", "分块过大，检索不精确"],
    ]
    cet = Table(chunk_exp, colWidths=[0.9*inch, 0.8*inch, 0.9*inch, 0.9*inch, 0.8*inch, 2*inch])
    cet.setStyle(_table_style("#e67e22"))
    elems.append(cet)
    elems.append(Paragraph("表 3：分块参数对检索质量的影响", s["caption"]))
    elems.append(Spacer(1, 0.2 * inch))

    # 饼图
    pie_buf = _create_chart_image(350, 250, "耗时分布", "pie")
    elems.append(Image(pie_buf, width=4 * inch, height=2.8 * inch))
    elems.append(Paragraph("图 3：摄取各阶段耗时占比分布", s["caption"]))
    elems.append(Spacer(1, 0.2 * inch))

    elems.append(Paragraph(
        "根据实验结果，推荐使用 chunk_size=1000, chunk_overlap=200 的配置，在保留足够"
        "上下文的同时获得较高的检索精度。同时建议开启 LLM Chunk Refiner，进一步提升"
        "Chunk 的语义完整性。", s["body"]))
    elems.append(PageBreak())

    # ---- 第五章：配置示例 ----
    elems.append(Paragraph("第五章  配置参考", s["h1"]))
    elems.append(Paragraph(
        "以下是推荐的 settings.yaml 关键配置项汇总表：", s["body"]))

    config_data = [
        ["配置路径", "推荐值", "说明"],
        ["llm.provider", "azure", "LLM 服务商"],
        ["llm.model", "gpt-4o", "LLM 模型名"],
        ["embedding.provider", "azure", "Embedding 服务商"],
        ["embedding.model", "text-embedding-ada-002", "Embedding 模型"],
        ["ingestion.chunk_size", "1000", "分块大小（字符）"],
        ["ingestion.chunk_overlap", "200", "分块重叠（字符）"],
        ["retrieval.dense_top_k", "10", "稠密检索 Top-K"],
        ["retrieval.sparse_top_k", "10", "稀疏检索 Top-K"],
        ["retrieval.rrf_k", "60", "RRF 平滑常数"],
        ["rerank.provider", "none", "重排序方式"],
        ["rerank.top_k", "3", "最终返回条数"],
    ]
    cft = Table(config_data, colWidths=[2.2 * inch, 2 * inch, 2.5 * inch])
    cft.setStyle(_table_style("#16a085"))
    elems.append(cft)
    elems.append(Paragraph("表 4：推荐配置项汇总", s["caption"]))

    # Build
    doc.build(elems)
    print(f"✅ Generated: {output}")


# ===================================================================
# 3. 30+ 页中文长文档
# ===================================================================

def generate_chinese_long_doc(output: Path) -> None:
    """Create a synthetic operations document for long-PDF ingestion tests."""
    doc = SimpleDocTemplate(str(output), pagesize=A4,
                            rightMargin=50, leftMargin=50,
                            topMargin=50, bottomMargin=40)
    styles = _make_styles()
    elements = [Spacer(1, inch), Paragraph("电商运营业务规则样例", styles["title"]),
                Paragraph("合成测试资料 / 版本 1.0", styles["h2"]),
                Paragraph("本文仅用于验证中文长文档的解析、切分和检索。所有商户、商品、事件和数值均为虚构，不能作为真实经营结果或项目评测成绩。", styles["body"]),
                Paragraph("文档编号：OPS-SAMPLE-001。业务时间统一使用北京时间；月度区间采用月初至下月月初的左闭右开范围。", styles["body"]),
                PageBreak()]
    topics = ["指标口径", "订单状态", "支付时间", "商品明细", "销售金额", "优惠分摊",
              "退款归属", "退款状态", "部分退款", "品类管理", "商品标识", "客户去重",
              "渠道归属", "地区口径", "履约状态", "取消订单", "测试订单", "异常金额",
              "跨月支付", "跨月退款", "币种单位", "时间边界", "缺失字段", "重复明细",
              "数据关联", "汇总核对", "报表版本", "数据更新", "差异检查", "审批记录",
              "资料归档", "口径变更"]
    for number, topic in enumerate(topics, 1):
        elements.append(Paragraph(f"第 {number:02d} 节  {topic}", styles["h1"]))
        elements.append(Paragraph(f"规则编号：OPS-{number:03d}。适用范围：演示商城的月度经营统计。", styles["body"]))
        elements.append(Paragraph("业务约定", styles["h2"]))
        elements.append(Paragraph(
            f"{topic}采用已确认的业务记录，统计结果必须保留所属月份、数据更新时间和规则版本。"
            "订单按唯一订单编号关联，商品明细按唯一明细编号关联，不能把同一条支付记录重复累计。"
            "出现一对多退款记录时，先按明细汇总成功退款，再与商品明细连接。", styles["body"]))
        elements.append(Paragraph("统计边界", styles["h2"]))
        elements.append(Paragraph(
            "月度销售以支付时间归属月份。退款是否计入，由退款成功状态和报表截止时间共同决定。"
            "未完成支付、取消和测试记录不计入正式销售统计；缺失字段不能自动填成零并当作真实业务事实。"
            "金额使用元，内部计算保留原始精度，展示时统一保留两位小数。", styles["body"]))
        elements.append(Paragraph("合成核对记录", styles["h2"]))
        elements.append(Paragraph(
            f"核对批次 SAMPLE-{number:03d}：支付金额 1200.00 元、成功退款 200.00 元，净销售额为 1000.00 元。"
            "这组数值仅验证字段抽取与跨段检索，不表示实际业绩。若退款尚未成功，不从该批次销售额中扣减。", styles["body"]))
        elements.append(Paragraph("追溯与归档", styles["h2"]))
        elements.append(Paragraph(
            "发生口径差异时，保留原记录、规则版本和差异说明，核对后再更新报表。"
            f"本节检索标识为 OPS-{number:03d}；归档目录按所属月份与规则编号组织。"
            "任何结论应能定位到对应数据或业务条款，不能依据缺失信息推断具体原因。", styles["body"]))
        if number < len(topics):
            elements.append(PageBreak())

    def footer(canvas, document):
        canvas.saveState()
        canvas.setFont(_register_chinese_font(), 9)
        canvas.setFillColor(colors.HexColor("#687184"))
        canvas.drawString(50, 22, "OPS-SAMPLE-001 / 合成测试资料")
        canvas.drawRightString(A4[0] - 50, 22, str(document.page))
        canvas.restoreState()

    doc.build(elements, onFirstPage=footer, onLaterPages=footer)
    print(f"Generated: {output}")


# ===================================================================
# Main
# ===================================================================

def main() -> None:
    output_dir = Path(__file__).parent / "sample_documents"
    output_dir.mkdir(parents=True, exist_ok=True)

    generate_chinese_technical_doc(output_dir / "chinese_technical_doc.pdf")
    generate_chinese_table_chart_doc(output_dir / "chinese_table_chart_doc.pdf")
    generate_chinese_long_doc(output_dir / "chinese_long_doc.pdf")

    print("\n🎉 All QA test PDFs generated successfully!")


if __name__ == "__main__":
    main()
