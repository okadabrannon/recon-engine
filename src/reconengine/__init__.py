"""recon-engine: fast, explainable inventory reconciliation."""
__version__ = "0.1.0"

from .config import ReconConfig
from .engine import ReconResult, reconcile
from .report_excel import render_excel
from .report_html import render_html

__all__ = ["ReconConfig", "ReconResult", "reconcile", "render_excel", "render_html", "__version__"]
