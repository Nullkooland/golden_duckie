"""Safe arithmetic expression evaluation for deterministic calculator calls."""

import ast
import math

from golden_duckie.astock_analysis.models import ArithmeticEvaluation
from golden_duckie.core.errors import InvalidInputError
from golden_duckie.core.format import format_calc_value


def eval_arithmetic_expr(expression: str) -> ArithmeticEvaluation:
    """Evaluate a four-operation arithmetic expression with float arithmetic."""
    text = expression.strip()
    if not text or len(text) > 200:
        raise InvalidInputError("expression must be non-empty and <= 200 characters")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise InvalidInputError(f"invalid expression: {expression!r}") from exc

    def eval_node(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return eval_node(node.body)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, (int, float))
            and not isinstance(node.value, bool)
        ):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = eval_node(node.operand)
            return value if isinstance(node.op, ast.UAdd) else -value
        if isinstance(node, ast.BinOp) and isinstance(
            node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)
        ):
            left = eval_node(node.left)
            right = eval_node(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if right == 0:
                raise InvalidInputError("division by zero")
            return left / right
        raise InvalidInputError("only numbers, parentheses, + - * / are allowed")

    value = eval_node(tree)
    if not math.isfinite(value):
        raise InvalidInputError(f"invalid arithmetic expression: {expression!r}")
    value_text = format_calc_value(value)
    return ArithmeticEvaluation(
        ok=True,
        expression=text,
        value=float(value),
        value_text=value_text,
    )
