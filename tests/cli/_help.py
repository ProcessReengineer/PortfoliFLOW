# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (c) 2025-2026 Sönke Pinkernelle

"""Plain-text view of captured CLI help, for assertions that hold in any terminal mode.

Typer forces a Rich terminal under ``GITHUB_ACTIONS``/``FORCE_COLOR``, which
styles option names in fragments — so an option such as ``--data-dir`` is no
longer contiguous in the captured output. ``typer.rich_utils`` decides
``FORCE_TERMINAL`` when it is imported, so no ``env=`` on the invocation can
switch the styling off again — the assertion side has to be the robust one.

Every test that asserts an **option name** in ``--help`` output goes through
:func:`plain`.
"""

from __future__ import annotations

import re
from typing import Final

#: One CSI escape sequence: ``ESC [``, optional numeric parameters, a final letter.
ANSI: Final[re.Pattern[str]] = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def plain(text: str) -> str:
    """Strip ANSI escape sequences, so a help assertion holds in any terminal mode.

    Args:
        text: Captured command output, styled or not.

    Returns:
        The same text with every CSI escape sequence removed.
    """
    return ANSI.sub("", text)
