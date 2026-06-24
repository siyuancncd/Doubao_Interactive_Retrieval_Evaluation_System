"""评估模块 - 商品检索性能评估"""

from .product_loader import TargetProduct, load_products
from .report import EvalRecord, compute_metrics
from .agent import RetrievalAgent

__all__ = [
    "TargetProduct",
    "load_products",
    "EvalRecord",
    "compute_metrics",
    "RetrievalAgent",
]
