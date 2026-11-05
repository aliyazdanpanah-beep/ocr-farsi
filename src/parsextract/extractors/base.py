from __future__ import annotations

from parsextract.core.models import FileInfo


class BaseExtractor:
    """Convenience base: subclasses set name/provider/supported_formats and implement extract()."""

    name: str = ""
    provider: str = ""
    supported_formats: frozenset[str] = frozenset()

    def can_handle(self, info: FileInfo) -> bool:
        return info.format in self.supported_formats
