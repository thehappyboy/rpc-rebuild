"""Safe AST-whitelisted algebraic expression validator and float64 vector evaluator."""

from __future__ import annotations

import ast
import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from rpc_native.channel_map.models import ChannelMap, ComputedEvaluationResult, LogicalChannel
from rpc_native.errors import ComputedExpressionError
from rpc_native.models import Diagnostic

_ALLOWED_FUNCTIONS: frozenset[str] = frozenset({"abs", "sqrt", "sin", "cos"})
_MAX_AST_NODES = 256
_MAX_AST_DEPTH = 32


@dataclass(frozen=True, slots=True)
class ParsedExpression:
    """Validated AST expression and its ordered unique logical channel references."""

    source: str
    tree: ast.Expression
    dependencies: tuple[str, ...]


def validate_expression_ast(expression: str) -> ParsedExpression:
    """Parse and strictly whitelist-validate an algebraic computed-channel expression.

    Allowed constructs:
    - Binary arithmetic: +, -, *, /
    - Unary sign: -x, +x
    - Parentheses (handled by Python parser)
    - Finite numeric literals (int/float, explicitly excluding bool/complex/str)
    - Logical channel identifiers (ast.Name in Load context)
    - Whitelisted 1-argument math functions: abs, sqrt, sin, cos

    Rejects eval, attribute access, subscripting, arbitrary calls, power/bitwise/boolean ops, etc.
    """
    if not isinstance(expression, str) or not expression.strip():
        raise ComputedExpressionError(
            "UNSAFE_EXPRESSION",
            "Computed expression must be a non-empty string.",
            evidence={"expression": str(expression)},
        )

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ComputedExpressionError(
            "UNSAFE_EXPRESSION",
            f"Invalid expression syntax: {exc.msg}",
            evidence={"expression": expression, "offset": exc.offset},
        ) from exc

    deps: list[str] = []
    seen_deps: set[str] = set()
    node_count = 0

    def _visit(node: ast.AST, depth: int) -> None:
        nonlocal node_count
        node_count += 1
        if node_count > _MAX_AST_NODES:
            raise ComputedExpressionError(
                "UNSAFE_EXPRESSION",
                f"Expression exceeds maximum allowed AST node count ({_MAX_AST_NODES}).",
                evidence={"expression": expression, "max_nodes": _MAX_AST_NODES},
            )
        if depth > _MAX_AST_DEPTH:
            raise ComputedExpressionError(
                "UNSAFE_EXPRESSION",
                f"Expression exceeds maximum allowed nesting depth ({_MAX_AST_DEPTH}).",
                evidence={"expression": expression, "max_depth": _MAX_AST_DEPTH},
            )

        if isinstance(node, ast.Expression):
            _visit(node.body, depth + 1)
            return

        if isinstance(node, ast.BinOp):
            if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
                raise ComputedExpressionError(
                    "UNSAFE_EXPRESSION",
                    f"Disallowed binary operator: {type(node.op).__name__}",
                    evidence={"expression": expression, "operator": type(node.op).__name__},
                )
            _visit(node.left, depth + 1)
            _visit(node.right, depth + 1)
            return

        if isinstance(node, ast.UnaryOp):
            if not isinstance(node.op, (ast.USub, ast.UAdd)):
                raise ComputedExpressionError(
                    "UNSAFE_EXPRESSION",
                    f"Disallowed unary operator: {type(node.op).__name__}",
                    evidence={"expression": expression, "operator": type(node.op).__name__},
                )
            _visit(node.operand, depth + 1)
            return

        if isinstance(node, ast.Constant):
            val = node.value
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                raise ComputedExpressionError(
                    "UNSAFE_EXPRESSION",
                    f"Disallowed constant type in expression: {type(val).__name__}",
                    evidence={"expression": expression, "constant_type": type(val).__name__},
                )
            try:
                fval = float(val)
            except OverflowError as exc:
                raise ComputedExpressionError(
                    "UNSAFE_EXPRESSION",
                    "Numeric constant exceeds float64 range.",
                    evidence={"expression": expression},
                ) from exc
            if not math.isfinite(fval):
                raise ComputedExpressionError(
                    "UNSAFE_EXPRESSION",
                    "Non-finite numeric constant in expression.",
                    evidence={"expression": expression},
                )
            return

        if isinstance(node, ast.Name):
            if not isinstance(node.ctx, ast.Load):
                raise ComputedExpressionError(
                    "UNSAFE_EXPRESSION",
                    f"Disallowed identifier context for {node.id!r}",
                    evidence={"expression": expression, "identifier": node.id},
                )
            if node.id in _ALLOWED_FUNCTIONS:
                raise ComputedExpressionError(
                    "UNSAFE_EXPRESSION",
                    f"Reserved math function {node.id!r} cannot be used as a bare variable.",
                    evidence={"expression": expression, "identifier": node.id},
                )
            if node.id not in seen_deps:
                seen_deps.add(node.id)
                deps.append(node.id)
            return

        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _ALLOWED_FUNCTIONS:
                func_desc = (
                    node.func.id
                    if isinstance(node.func, ast.Name)
                    else type(node.func).__name__
                )
                raise ComputedExpressionError(
                    "UNSAFE_EXPRESSION",
                    f"Disallowed function call in expression: {func_desc!r}",
                    evidence={"expression": expression, "function": func_desc},
                )
            if len(node.args) != 1 or len(node.keywords) != 0:
                raise ComputedExpressionError(
                    "UNSAFE_EXPRESSION",
                    (
                        f"Function {node.func.id!r} requires exactly 1 positional argument "
                        "and no keywords."
                    ),
                    evidence={
                        "expression": expression,
                        "function": node.func.id,
                        "arg_count": len(node.args),
                        "keyword_count": len(node.keywords),
                    },
                )
            if isinstance(node.args[0], ast.Starred):
                raise ComputedExpressionError(
                    "UNSAFE_EXPRESSION",
                    "Starred arguments are not allowed in computed expressions.",
                    evidence={"expression": expression, "function": node.func.id},
                )
            _visit(node.args[0], depth + 1)
            return

        raise ComputedExpressionError(
            "UNSAFE_EXPRESSION",
            f"Disallowed AST node in computed expression: {type(node).__name__}",
            evidence={"expression": expression, "node_type": type(node).__name__},
        )

    _visit(tree, 0)
    return ParsedExpression(source=expression, tree=tree, dependencies=tuple(deps))


def resolve_computed_graph(
    channel_map: ChannelMap,
) -> tuple[
    dict[str, ParsedExpression],
    tuple[str, ...],
    list[Diagnostic],
    set[str],
]:
    """Validate all computed channel ASTs, check missing static sources, and detect cycles.

    Returns:
        parsed_map: logical_id -> ParsedExpression for syntactically valid computed channels
        eval_order: topologically sorted logical_ids of computed channels without cycles
        diagnostics: blocking diagnostics for unsafe expressions, missing sources, or cycles
        blocked_ids: set of computed logical_ids that cannot be evaluated
    """
    by_id: dict[str, LogicalChannel] = {ch.logical_id: ch for ch in channel_map.channels}
    computed_ids: list[str] = [
        ch.logical_id for ch in channel_map.channels if ch.source_kind == "computed"
    ]
    parsed_map: dict[str, ParsedExpression] = {}
    diagnostics: list[Diagnostic] = []
    blocked_ids: set[str] = set()

    for cid in computed_ids:
        ch = by_id[cid]
        assert ch.expression is not None
        try:
            parsed = validate_expression_ast(ch.expression)
        except ComputedExpressionError as exc:
            blocked_ids.add(cid)
            diagnostics.append(
                Diagnostic(
                    code=exc.code,
                    severity="block",
                    message=f"Computed channel {cid!r}: {exc.message}",
                    evidence={"logical_id": cid, **exc.evidence},
                )
            )
            continue
        parsed_map[cid] = parsed

        missing = [dep for dep in parsed.dependencies if dep not in by_id]
        if missing:
            blocked_ids.add(cid)
            diagnostics.append(
                Diagnostic(
                    code="COMPUTED_MISSING_SOURCE",
                    severity="block",
                    message=(
                        f"Computed channel {cid!r} references missing source channel(s): "
                        f"{', '.join(missing)}. Zero-filling is forbidden."
                    ),
                    evidence={
                        "logical_id": cid,
                        "missing_sources": ",".join(missing),
                        "expression": ch.expression,
                    },
                )
            )

    # Cycle detection & topological ordering among parsed computed channels.
    # States: 0 = unvisited, 1 = visiting (on stack), 2 = visited.
    state: dict[str, int] = {cid: 0 for cid in parsed_map}
    stack: list[str] = []
    eval_order: list[str] = []
    reported_cycles: set[tuple[str, ...]] = set()

    def _dfs(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for dep in parsed_map[node].dependencies:
            if dep not in parsed_map:
                continue
            dep_state = state[dep]
            if dep_state == 1:
                cycle_start = stack.index(dep)
                cycle_nodes = (*stack[cycle_start:], dep)
                cycle_key = tuple(sorted(set(cycle_nodes)))
                for cnode in cycle_nodes:
                    blocked_ids.add(cnode)
                if cycle_key not in reported_cycles:
                    reported_cycles.add(cycle_key)
                    diagnostics.append(
                        Diagnostic(
                            code="COMPUTED_CYCLE_DETECTED",
                            severity="block",
                            message=(
                                "Cyclic dependency detected in computed channels: "
                                + " -> ".join(cycle_nodes)
                            ),
                            evidence={
                                "cycle": " -> ".join(cycle_nodes),
                                "logical_id": dep,
                            },
                        )
                    )
            elif dep_state == 0:
                _dfs(dep)
        stack.pop()
        state[node] = 2
        eval_order.append(node)

    for cid in computed_ids:
        if cid in parsed_map and state[cid] == 0:
            _dfs(cid)

    # Propagate static blocks transitively (if B depends on blocked A, B is also blocked).
    for cid in eval_order:
        if cid in blocked_ids:
            continue
        parsed = parsed_map[cid]
        blocked_deps = [d for d in parsed.dependencies if d in blocked_ids]
        if blocked_deps:
            blocked_ids.add(cid)
            diagnostics.append(
                Diagnostic(
                    code="COMPUTED_MISSING_SOURCE",
                    severity="block",
                    message=(
                        f"Computed channel {cid!r} blocked because upstream channel(s) "
                        f"{', '.join(blocked_deps)} are blocked."
                    ),
                    evidence={
                        "logical_id": cid,
                        "blocked_dependencies": ",".join(blocked_deps),
                    },
                )
            )

    valid_order = tuple(cid for cid in eval_order if cid not in blocked_ids)
    return parsed_map, valid_order, diagnostics, blocked_ids


def _eval_node(
    node: ast.AST,
    env: Mapping[str, NDArray[np.float64]],
    n_samples: int,
) -> NDArray[np.float64]:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, env, n_samples)

    if isinstance(node, ast.Constant):
        val = float(node.value)  # type: ignore[arg-type]
        return np.full(n_samples, val, dtype=np.float64)

    if isinstance(node, ast.Name):
        return env[node.id]

    if isinstance(node, ast.UnaryOp):
        operand = _eval_node(node.operand, env, n_samples)
        if isinstance(node.op, ast.USub):
            return np.negative(operand)
        return operand

    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, env, n_samples)
        right = _eval_node(node.right, env, n_samples)
        if isinstance(node.op, ast.Add):
            return np.add(left, right)
        if isinstance(node.op, ast.Sub):
            return np.subtract(left, right)
        if isinstance(node.op, ast.Mult):
            return np.multiply(left, right)
        if isinstance(node.op, ast.Div):
            if np.any(right == 0.0):
                raise ComputedExpressionError(
                    "COMPUTED_DOMAIN_ERROR",
                    "Division by zero encountered during computed channel evaluation.",
                )
            return np.divide(left, right)
        raise ComputedExpressionError(
            "UNSAFE_EXPRESSION",
            f"Unsupported operator: {type(node.op).__name__}",
        )

    if isinstance(node, ast.Call):
        assert isinstance(node.func, ast.Name)
        arg = _eval_node(node.args[0], env, n_samples)
        fn_name = node.func.id
        if fn_name == "abs":
            return np.abs(arg)
        if fn_name == "sqrt":
            if np.any(arg < 0.0):
                raise ComputedExpressionError(
                    "COMPUTED_DOMAIN_ERROR",
                    "Negative input to sqrt() encountered during computed channel evaluation.",
                )
            return np.sqrt(arg)
        if fn_name == "sin":
            return np.sin(arg)
        if fn_name == "cos":
            return np.cos(arg)
        raise ComputedExpressionError(
            "UNSAFE_EXPRESSION",
            f"Unsupported function: {fn_name!r}",
        )

    raise ComputedExpressionError(
        "UNSAFE_EXPRESSION",
        f"Unsupported AST node: {type(node).__name__}",
    )


def evaluate_computed_channels(
    channel_map: ChannelMap,
    direct_series: Mapping[str, NDArray[np.float64]],
) -> ComputedEvaluationResult:
    """Evaluate all computed channels in topological order without silent zero-fill.

    `direct_series` maps `logical_id -> 1-D float64 array`.
    Missing source channels, cycles, length mismatches, or domain errors block the affected
    computed channel(s) and never substitute zeros or NaN/Inf.
    """
    parsed_map, eval_order, diagnostics, blocked_ids = resolve_computed_graph(channel_map)
    env: dict[str, NDArray[np.float64]] = {}
    for key, arr in direct_series.items():
        vec = np.asarray(arr, dtype=np.float64)
        if vec.ndim != 1:
            raise ComputedExpressionError(
                "INVALID_SERIES_SHAPE",
                f"Input series for {key!r} must be 1-D, got shape {vec.shape}",
                evidence={"logical_id": key, "ndim": vec.ndim},
            )
        env[key] = vec

    values: dict[str, NDArray[np.float64]] = {}

    for cid in eval_order:
        parsed = parsed_map[cid]
        missing_runtime = [dep for dep in parsed.dependencies if dep not in env]
        if missing_runtime:
            blocked_ids.add(cid)
            diagnostics.append(
                Diagnostic(
                    code="COMPUTED_MISSING_SOURCE",
                    severity="block",
                    message=(
                        f"Computed channel {cid!r} missing runtime input series: "
                        f"{', '.join(missing_runtime)}. Zero-filling is forbidden."
                    ),
                    evidence={
                        "logical_id": cid,
                        "missing_sources": ",".join(missing_runtime),
                    },
                )
            )
            continue

        dep_lengths = {dep: int(env[dep].shape[0]) for dep in parsed.dependencies}
        unique_lengths = set(dep_lengths.values())
        if len(unique_lengths) > 1:
            blocked_ids.add(cid)
            diagnostics.append(
                Diagnostic(
                    code="COMPUTED_LENGTH_MISMATCH",
                    severity="block",
                    message=(
                        f"Computed channel {cid!r} has mismatched input lengths: {dep_lengths}"
                    ),
                    evidence={"logical_id": cid, "lengths": str(dep_lengths)},
                )
            )
            continue

        if unique_lengths:
            n_samples = next(iter(unique_lengths))
        elif env:
            n_samples = int(next(iter(env.values())).shape[0])
        else:
            n_samples = 0

        try:
            with np.errstate(divide="raise", over="raise", invalid="raise"):
                out = _eval_node(parsed.tree, env, n_samples)
        except (ComputedExpressionError, FloatingPointError) as exc:
            blocked_ids.add(cid)
            code = exc.code if isinstance(exc, ComputedExpressionError) else "COMPUTED_DOMAIN_ERROR"
            msg = exc.message if isinstance(exc, ComputedExpressionError) else str(exc)
            diagnostics.append(
                Diagnostic(
                    code=code,
                    severity="block",
                    message=f"Computed channel {cid!r}: {msg}",
                    evidence={"logical_id": cid, "expression": parsed.source},
                )
            )
            continue

        if not np.all(np.isfinite(out)):
            blocked_ids.add(cid)
            diagnostics.append(
                Diagnostic(
                    code="COMPUTED_DOMAIN_ERROR",
                    severity="block",
                    message=f"Computed channel {cid!r} produced non-finite values.",
                    evidence={"logical_id": cid, "expression": parsed.source},
                )
            )
            continue

        out = np.array(out, dtype=np.float64, copy=True)
        out.setflags(write=False)
        env[cid] = out
        values[cid] = out

    ordered_blocked = tuple(
        ch.logical_id
        for ch in channel_map.channels
        if ch.source_kind == "computed" and ch.logical_id in blocked_ids
    )
    return ComputedEvaluationResult(
        values=values,
        blocked_channels=ordered_blocked,
        diagnostics=tuple(diagnostics),
    )


__all__ = [
    "ParsedExpression",
    "evaluate_computed_channels",
    "resolve_computed_graph",
    "validate_expression_ast",
]
