"""Three-column ChannelMap, user-defined sign conventions, and safe AST computed engine."""

from __future__ import annotations

from rpc_native.channel_map.ast_eval import (
    ParsedExpression,
    evaluate_computed_channels,
    resolve_computed_graph,
    validate_expression_ast,
)
from rpc_native.channel_map.models import (
    CHANNEL_MAP_SCHEMA_VERSION,
    ChannelConfirmation,
    ChannelMap,
    ChannelMapSummary,
    ChannelMapValidationReport,
    ChannelSourceKind,
    ChannelSourceRef,
    ChannelTransform,
    ComputedEvaluationResult,
    ConfirmationStatus,
    FullScaleSource,
    IdentificationAxes,
    IdentificationRole,
    LogicalChannel,
    OperatingLimits,
    PhysicalQuantity,
    SideChannelSpec,
    TransformKind,
    UnitAnalysis,
)
from rpc_native.channel_map.units import (
    analyze_unit_text,
    infer_engineering_dimension_from_desc,
    normalize_dimension_name,
)
from rpc_native.channel_map.validator import (
    extract_identification_axes,
    validate_channel_map,
)

__all__ = [
    "CHANNEL_MAP_SCHEMA_VERSION",
    "ChannelConfirmation",
    "ChannelMap",
    "ChannelMapSummary",
    "ChannelMapValidationReport",
    "ChannelSourceKind",
    "ChannelSourceRef",
    "ChannelTransform",
    "ComputedEvaluationResult",
    "ConfirmationStatus",
    "FullScaleSource",
    "IdentificationAxes",
    "IdentificationRole",
    "LogicalChannel",
    "OperatingLimits",
    "ParsedExpression",
    "PhysicalQuantity",
    "SideChannelSpec",
    "TransformKind",
    "UnitAnalysis",
    "analyze_unit_text",
    "evaluate_computed_channels",
    "extract_identification_axes",
    "infer_engineering_dimension_from_desc",
    "normalize_dimension_name",
    "resolve_computed_graph",
    "validate_channel_map",
    "validate_expression_ast",
]
