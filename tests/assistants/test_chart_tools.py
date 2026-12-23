# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Unit tests for :mod:`services.tools.chart_tools`.

Tests call the generate_chart function directly (not through ToolRegistry).
The tool plots the data it is handed and reads no store (ADR-0149).
"""

from __future__ import annotations

import base64
import json

import matplotlib

matplotlib.use("Agg")

import pytest

from services.tools.chart_tools import generate_chart


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_artefact(result: str) -> dict:
    """Parse and validate a chart artefact JSON string.

    Args:
        result: The string returned by :func:`generate_chart`.

    Returns:
        The parsed artefact dict.

    Raises:
        AssertionError: If the result is not a valid artefact.
    """
    parsed = json.loads(result)
    assert isinstance(parsed, dict), f"Expected dict, got {type(parsed)}"
    assert parsed.get("__artifact__") == "chart", f"No __artifact__ key: {parsed.keys()}"
    assert "image_base64" in parsed, "Missing image_base64"
    assert "llm_response" in parsed, "Missing llm_response"
    assert isinstance(parsed["image_base64"], str) and len(parsed["image_base64"]) > 0
    return parsed


# ---------------------------------------------------------------------------
# Tests: inline charts
# ---------------------------------------------------------------------------


class TestGenerateChartInline:
    """Tests for inline-data charts."""

    def test_generate_chart_line_inline(self) -> None:
        """Line chart with one inline series returns valid artefact JSON."""
        result = generate_chart(
            chart_type="line",
            title="Test Line Chart",
            inline_data={"x": ["2020", "2021", "2022"], "y": [1.0, 1.5, 1.2]},
        )
        artefact = _parse_artefact(result)
        assert "generated" in artefact["llm_response"].lower()

    def test_generate_chart_line_inline_multi_series(self) -> None:
        """Line chart with several inline series returns a valid chart artefact."""
        result = generate_chart(
            chart_type="line",
            title="Two Funds",
            inline_data={
                "x": ["2020", "2021", "2022"],
                "series": {"Fund A": [1.0, 1.5, 1.2], "Fund B": [0.9, 1.1, 1.4]},
            },
        )
        _parse_artefact(result)

    def test_generate_chart_bar_inline(self) -> None:
        """Bar chart with inline data returns valid artefact JSON."""
        result = generate_chart(
            chart_type="bar",
            title="Bar Chart",
            inline_data={"x": ["A", "B", "C"], "y": [10, 20, 30]},
        )
        _parse_artefact(result)

    def test_generate_chart_pie_inline(self) -> None:
        """Pie chart with inline data returns valid artefact JSON."""
        result = generate_chart(
            chart_type="pie",
            title="Allocation",
            inline_data={"labels": ["PE", "RE", "Infra"], "values": [40, 35, 25]},
        )
        _parse_artefact(result)

    def test_generate_chart_donut_inline(self) -> None:
        """Donut chart with inline data returns valid artefact JSON."""
        result = generate_chart(
            chart_type="donut",
            title="Donut",
            inline_data={"labels": ["PE", "RE", "Infra"], "values": [40, 35, 25]},
        )
        _parse_artefact(result)

    def test_generate_chart_scatter_inline(self) -> None:
        """Scatter chart with inline data returns valid artefact JSON."""
        result = generate_chart(
            chart_type="scatter",
            title="Scatter",
            inline_data={"x": [1, 2, 3, 4, 5], "y": [2, 4, 1, 3, 5]},
        )
        _parse_artefact(result)

    def test_generate_chart_grouped_bar_inline(self) -> None:
        """Grouped bar chart with multi-series inline data returns valid artefact."""
        result = generate_chart(
            chart_type="grouped_bar",
            title="Grouped Bars",
            inline_data={"x": ["Q1", "Q2"], "series": {"Fund A": [10, 20], "Fund B": [15, 25]}},
        )
        _parse_artefact(result)


# ---------------------------------------------------------------------------
# Tests: error cases
# ---------------------------------------------------------------------------


class TestGenerateChartErrors:
    """Tests for validation and error handling in generate_chart."""

    def test_generate_chart_invalid_type(self) -> None:
        """Unsupported chart_type returns a plain error string."""
        result = generate_chart(
            chart_type="histogram",
            title="Bad Type",
            inline_data={"x": [1, 2], "y": [3, 4]},
        )
        # Must NOT be a JSON artefact
        try:
            parsed = json.loads(result)
            assert parsed.get("__artifact__") != "chart", "Should not be a chart artefact"
        except json.JSONDecodeError:
            pass  # plain string error — acceptable
        assert "histogram" in result.lower() or "invalid" in result.lower()

    def test_generate_chart_missing_inline_data(self) -> None:
        """A call without inline_data returns an error string the model can act on."""
        result = generate_chart(chart_type="line", title="Missing Data")
        assert "inline_data" in result
        assert "not provided" in result.lower()

    def test_generate_chart_takes_no_store_arguments(self) -> None:
        """The DataStore source is gone: its arguments are refused (ADR-0149)."""
        for argument in ("data_source", "datastore_key", "columns", "date_range"):
            with pytest.raises(TypeError):
                generate_chart(
                    chart_type="line",
                    title="No Store",
                    inline_data={"x": [1, 2], "y": [3, 4]},
                    **{argument: "datastore"},
                )


# ---------------------------------------------------------------------------
# Tests: image validity
# ---------------------------------------------------------------------------


class TestChartImageValidity:
    """Tests verifying the PNG image payload."""

    def test_base64_is_valid_png(self) -> None:
        """The Base64 string decodes to valid PNG data (correct magic bytes)."""
        result = generate_chart(
            chart_type="line",
            title="PNG Check",
            inline_data={"x": [1, 2, 3], "y": [2.0, 4.0, 3.0]},
        )
        artefact = _parse_artefact(result)
        raw = base64.b64decode(artefact["image_base64"])
        png_magic = b"\x89PNG\r\n\x1a\n"
        assert raw[:8] == png_magic, f"Not a PNG: first 8 bytes are {raw[:8]!r}"


# ---------------------------------------------------------------------------
# Tests: tool registration
# ---------------------------------------------------------------------------


class TestChartToolRegistration:
    """Verify the generate_chart tool is registered in the ToolRegistry."""

    def test_generate_chart_registered_on_import(self) -> None:
        """generate_chart tool is present in the ToolRegistry after import."""
        import services.tools.chart_tools  # noqa: F401 — triggers registration

        from services.tool_registry import get_tool_registry

        reg = get_tool_registry()
        assert reg.has_tool("generate_chart")
