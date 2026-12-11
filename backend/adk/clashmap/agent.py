"""Entry point for ``adk web backend/adk`` and ``adk run backend/adk/clashmap``.

ADK imports this folder on its own, so the repository root is put on the path
first; ``backend`` then imports exactly as it does in the service.
"""

import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parents[3])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from backend.adk.agents import build_root_agent  # noqa: E402

root_agent = build_root_agent()
