"""Read-only video inventory and exact duplicate detection."""

from .organize import organize

# Keep this equal to the version in pyproject.toml. A checkout has no installed package data.
__version__ = "0.1.0"
__all__ = ["organize"]
