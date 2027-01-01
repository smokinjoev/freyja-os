#!/usr/bin/env python3
"""Simple calculator for the Freyja family portal.

Usage:
  python3 calculator.py "2 + 3 * 4"   one-shot: print the result
  python3 calculator.py                interactive REPL (quit / Ctrl-D exits)

Safe evaluator built on ast (no eval): numeric literals, + - * / // % **,
parentheses, unary +/-, functions sqrt abs round min max floor ceil sin cos
tan log log10 exp factorial, constants pi e tau inf.
"""
import ast
import math
import operator
import sys

BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
FUNCTIONS = {
    "sqrt": math.sqrt, "abs": abs, "round": round,
    "min": min, "max": max, "floor": math.floor, "ceil": math.ceil,
    "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "log": math.log, "log10": math.log10, "exp": math.exp,
    "factorial": math.factorial,
}
CONSTANTS = {"pi": math.pi, "e": math.e, "tau": math.tau, "inf": math.inf}
MAX_EXPONENT = 10000


def evaluate(node):
    if isinstance(node, ast.Expression):
        return evaluate(node.body)
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("only numeric literals are allowed")
        return value
    if isinstance(node, ast.BinOp):
        op = BINARY_OPS.get(type(node.op))
        if op is None:
            raise ValueError("unsupported operator")
        left = evaluate(node.left)
        right = evaluate(node.right)
        if op is operator.pow and abs(right) > MAX_EXPONENT:
            raise ValueError("exponent too large (max %d)" % MAX_EXPONENT)
        return op(left, right)
    if isinstance(node, ast.UnaryOp):
        op = UNARY_OPS.get(type(node.op))
        if op is None:
            raise ValueError("unsupported unary operator")
        return op(evaluate(node.operand))
    if isinstance(node, ast.Name):
        if node.id in CONSTANTS:
            return CONSTANTS[node.id]
        raise ValueError("unknown name: %r" % node.id)
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
            raise ValueError("unsupported function call")
        return FUNCTIONS[node.func.id](*[evaluate(arg) for arg in node.args])
    raise ValueError("unsupported expression")


def compute(expression):
    return evaluate(ast.parse(expression, mode="eval"))


def report_error(exc):
    print("error: %s" % exc, file=sys.stderr)


def main(argv):
    if len(argv) > 1:
        try:
            print(compute(" ".join(argv[1:])))
        except (ZeroDivisionError, ValueError, SyntaxError, OverflowError, TypeError, MemoryError, RecursionError) as exc:
            report_error(exc)
            return 1
        return 0
    print("Simple calculator - try: 2+3*4   sqrt(16)   2**10   pi   sin(pi/2)")
    print("Functions: sqrt abs round min max floor ceil sin cos tan log log10 exp factorial")
    print("Constants: pi e tau inf - type 'quit' (or Ctrl-D) to exit")
    while True:
        try:
            line = input("calc> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        if line.lower() in ("quit", "exit", "q"):
            break
        try:
            print(compute(line))
        except (ZeroDivisionError, ValueError, SyntaxError, OverflowError, TypeError, MemoryError, RecursionError) as exc:
            report_error(exc)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
