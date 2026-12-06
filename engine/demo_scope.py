import os
import re
from contextvars import ContextVar
from pathlib import Path


PUBLIC_DATA = os.environ.get('SOIL_PUBLIC_DATA_DIR')
VISITOR_HEADER = 'X-Soil-Visitor'
current_visitor: ContextVar[str | None] = ContextVar('soil_visitor', default=None)


def valid_visitor(value: str | None) -> bool:
    return bool(value and re.fullmatch(r'[0-9a-f]{48}', value))


def visitor_directory(visitor: str | None = None) -> Path | None:
    visitor = current_visitor.get() if visitor is None else visitor
    return Path(PUBLIC_DATA) / 'visitors' / visitor if PUBLIC_DATA and valid_visitor(visitor) else None
