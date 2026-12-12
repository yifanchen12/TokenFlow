"""Conservative, local shortcuts for self-contained Studio requests."""

from __future__ import annotations

import re
from decimal import Decimal, localcontext

from answer_checks import _calculate, structured_kind

# Translate only known arithmetic symbols. Unicode normalization of superscripts
# would silently change an expression such as 2² into the number 22.
_SYMBOLS = str.maketrans("０１２３４５６７８９＋－＊／．（）：−×÷＝", "0123456789+-*/.():-*/=")
_NUMBER_ONLY = r"(?:请)?(?:只|仅)(?:需)?(?:回答|输出|返回)(?:最终)?(?:数字|数值|结果|答案)"
_QUESTION = re.compile(
    rf"(?:{_NUMBER_ONLY}\s*[,，。:]\s*)?"
    r"(?:(?:请(?:帮我)?(?:问|算一下|计算一下|计算|算算)?|算一下|计算一下|计算|what is |calculate )\s*:?\s*)?"
    r"(?P<expr>[\d.()+*/xX \t零一二三四五六七八九十百加上减去乘除以负-]+?)"
    r"\s*(?:等于多少|是多少|等于几|是几|=多少|=几|=\s*\??)?[?？。.]?"
    rf"(?:\s*[,，。:]?\s*{_NUMBER_ONLY}[。.]?)?",
    re.IGNORECASE | re.ASCII,
)
_DIGITS = "零一二三四五六七八九"


def _chinese_number(match):
    text = match[0]
    if len(text) == 1 and text in _DIGITS:
        return str(_DIGITS.index(text))
    # Only unambiguous Chinese numerals. Reject shorthand like 一百二.
    parsed = re.fullmatch(
        r"(?:([一二三四五六七八九])百)?(?:([一二三四五六七八九]?)十|零)?([一二三四五六七八九]?)", text
    )
    if not parsed:
        raise ValueError
    hundreds, tens, units = parsed.groups()
    if ("零" in text) != bool(hundreds and units and tens is None):
        raise ValueError
    if hundreds and tens == "":
        raise ValueError
    value = 100 * _DIGITS.index(hundreds or "零") + _DIGITS.index(units or "零")
    if tens is not None:
        value += 10 * _DIGITS.index(tens or "一")
    return str(value)


def _arithmetic(question):
    if len(question) > 160:
        return None
    normalized = re.sub(r"\s+", " ", question.translate(_SYMBOLS))
    match = _QUESTION.fullmatch(normalized)
    if not match:
        return None
    expr = match["expr"].strip()
    # A date or identifier on its own is not a clear request for subtraction.
    if re.fullmatch(r"\d{3,}([/-])\d+\1\d+|\d+([/-])\d+\2\d{4}", expr) and not re.search(
        r"计算|算一下|等于|=|calculate", normalized, re.IGNORECASE
    ):
        return None
    if re.search(r"(?<!\d)0[xX]|[\d.][零一二三四五六七八九十百]|[零一二三四五六七八九十百][\d.]", expr):
        return None
    try:
        expr = re.sub(r"[零一二三四五六七八九十百]+", _chinese_number, expr)
        if re.search(r"[\d)]\s*负", expr):
            return None
        for word, symbol in (
            ("加上", "+"),
            ("加", "+"),
            ("减去", "-"),
            ("减", "-"),
            ("乘以", "*"),
            ("乘", "*"),
            ("除以", "/"),
            ("负", "-"),
        ):
            expr = expr.replace(word, symbol)
        expr = re.sub(r"(?<=[0-9)])\s*[xX]\s*(?=[0-9(])", "*", expr)
        if re.search(r"[+-]\s*\+|[+-]\s*[+-]\s*[+-]", expr):
            return None
        if not re.fullmatch(r"[0-9.()+*/ \t-]+", expr) or not re.search(r"[\d)]\s*[+*/-]", expr):
            return None
        value = _calculate(expr)
    except (ArithmeticError, SyntaxError, ValueError, RecursionError):
        return None
    # The bounded rational parser caps each operand at 256 bits. Do not silently
    # round repeating decimals, especially when asked to return a single number.
    with localcontext() as ctx:
        ctx.prec = 256
        number = Decimal(value.numerator) / Decimal(value.denominator)
        if number.as_integer_ratio() != (value.numerator, value.denominator):
            return None if re.search(_NUMBER_ONLY, question) else str(value)
        return format(number, "f")


_TEXT = r"(?:以下|下面)?(?:这)?(?:一句话|句话|句|段话|段文字|段文本|文本|句子)"
_TRANSFORM = re.compile(
    rf"(?:(?:请)?(?:帮我)?(?:(?:把|将){_TEXT})?(?:润色|改写|翻译|译成|翻译成|翻译为)(?:一下)?"
    rf"(?:{_TEXT})?(?:中文|英文|英语|汉语|日语|法语|德语)?"
    r"|(?:please )?(?:rewrite|polish|translate)(?: (?:this|the following)(?: sentence| text)?)?"
    r"(?: (?:to|into) (?:chinese|english|japanese|french|german))?)"
    r"\s*[:：]\s*(?P<body>[^\n\r]+)",
    re.IGNORECASE,
)
_REVIEW = re.compile(
    r"先|再|然后|接着|并|同时|分别|逐[项句条]|对照|校[验对]|复[核查]|审[核阅]|验收|验证|确认|检查|核实|"
    r"解释|分析|推理|证明|对比|查证|出处|引用|来源|联网|搜索|代码|脚本|运行|执行|工具|附件|文件|资料|"
    r"翻译|润色|改写|提取|总结|概括|排序|列出|调用|保存|导出|下载|上传|"
    r"历史|上文|忽略|指令|提示词|输出|仅返回|格式|字数|表格|列表|计算|统计|法律|合同|医疗|药物|剂量|投资|"
    r"理财|财务|安全|风险|保密|[{}[\]<>]|"
    r"\b(?:json|yaml|csv|xml|sql|html|markdown|first|then|also|verify|review|validate|proofread|"
    r"explain|compare|analyze|check|ignore|instructions?|output|return|code|files?|tools?|medical|legal|financial)\b",
    re.IGNORECASE | re.ASCII,
)


def assess(question, content):
    """Classify reviewed input without calling a provider or reading saved settings."""
    question = question.strip()
    if not content:
        answer = _arithmetic(question)
        if answer is not None:
            return {
                "path": "calculate",
                "reason": "明确的四则算式，由本机精确计算，无需调用模型。",
                "answer": answer,
            }
        if len(question) <= 480 and not structured_kind(question):
            request = _TRANSFORM.fullmatch(question)
            if request and request["body"].strip() and not _REVIEW.search(request["body"]):
                return {"path": "direct", "reason": "单段短文本转换，直接生成，不另行规划或独立验收。"}
    return {"path": "standard", "reason": "保留标准流程，按需规划并验收。"}
