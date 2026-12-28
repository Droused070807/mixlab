"""Read-only catalog access with predictable availability failures."""
from contextlib import contextmanager
import logging
from pathlib import Path

import duckdb
from fastapi import HTTPException

logger = logging.getLogger(__name__)


@contextmanager
def catalog_connection(path, label="Catalog"):
    db = None
    try:
        if not Path(path).is_file():
            raise HTTPException(503, f"{label} unavailable")
        db = duckdb.connect(str(path), read_only=True)
        yield db
    except (duckdb.IOException, duckdb.CatalogException, duckdb.BinderException) as exc:
        logger.exception("%s access failed", label)
        raise HTTPException(503, f"{label} unavailable") from exc
    finally:
        if db is not None:
            db.close()
