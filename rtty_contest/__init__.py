"""Generator de concursuri RTTY simulate ca înregistrări IQ, cu ground truth exact."""
from .config import Config
from .generator import Result, generate

__all__ = ["Config", "Result", "generate", "__version__"]
from .version import __version__
