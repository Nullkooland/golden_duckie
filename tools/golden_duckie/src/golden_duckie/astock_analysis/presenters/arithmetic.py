"""Markdown presenter for arithmetic evaluation."""

from golden_duckie.astock_analysis.models import ArithmeticEvaluation
from golden_duckie.core.markdown import MarkdownBuilder


def render_arithmetic_evaluation(result: ArithmeticEvaluation) -> str:
    return MarkdownBuilder().paragraph(f"`{result.expression}` = **{result.value_text}**").render()
