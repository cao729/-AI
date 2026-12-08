import io
from xml.sax.saxutils import escape

from docx import Document
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

STATUS = {"accepted": "采纳", "modified": "修改后采纳", "rejected": "驳回", "pending": "待确认"}
RISK = {"high":"高", "medium":"中", "low":"低", "info":"提示"}


def report_lines(item):
    yield True, "合同审查报告"
    yield False, "乾衍智法 AI 辅助审查。最终判断由执业律师作出。"
    if item["analysis"].get("demo"):
        yield False, "演示报告：本报告包含模拟建议。"
    yield False, f"任务编号 {item['id']}"
    yield False, f"合同 {item['title']} · 审查范围 {item['scope']}"
    yield False, f"目标 {item['goal']} · 复核完成 {item['completed_at']}"
    if not item["findings"]:
        yield False, "AI 未提出风险建议，律师已完成复核确认。"
    for index, finding in enumerate(item["findings"], 1):
        decision = finding["decisions"][-1]
        yield True, f"{index}. [{RISK[finding['severity']]}] {finding['category']} · {STATUS[decision['status']]}"
        yield False, f"片段 {finding['section']} 原文：{finding['quote']}"
        yield False, f"风险说明：{finding['finding']}"
        yield False, f"AI 建议：{finding['recommendation']}"
        yield False, f"理由：{finding['rationale']}"
        if finding["uncertainty"]:
            yield False, f"需核实：{finding['uncertainty']}"
        yield False, f"人工意见：{decision['note'] or '—'} · {decision['by']}"
        for citation in finding["citations"]:
            yield False, f"依据：{citation['name']} {citation['version']} {citation.get('url') or citation['id']}"
        if not finding["citations"]:
            yield False, "未找到可引用依据"


def render(item, format_):
    out = io.BytesIO()
    if format_ == "docx":
        document = Document()
        for heading, line in report_lines(item):
            if heading:
                document.add_heading(line, level=1)
            else:
                document.add_paragraph(line)
        document.save(out)
    else:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        body = ParagraphStyle("Body", fontName="STSong-Light", fontSize=10, leading=16, wordWrap="CJK")
        heading_style = ParagraphStyle("Heading", parent=body, fontSize=15, leading=21, textColor=colors.HexColor("#172c24"))
        parts = []
        for heading, line in report_lines(item):
            parts.append(Paragraph(escape(line).replace("\n", "<br/>"), heading_style if heading else body))
            parts.append(Spacer(1, 6))
        SimpleDocTemplate(out, title="Contract review").build(parts)
    return out.getvalue()

