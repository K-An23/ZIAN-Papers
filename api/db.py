from pathlib import Path
from sqlalchemy import create_engine

DB_DIR = Path(__file__).parent / "../db"
DB_CONFIG = {
    "iclr": DB_DIR / "iclr.db",
    "neurips": DB_DIR / "neurips.db",
    "icml": DB_DIR / "icml.db",
    "aaai": DB_DIR / "aaai.db",
    "cvpr": DB_DIR / "cvpr.db",
    "iccv": DB_DIR / "iccv.db",
    "eccv": DB_DIR / "eccv.db",
    "colm": DB_DIR / "colm.db",
    "acl": DB_DIR / "acl.db",
    "arxiv": DB_DIR / "arxiv.db",
}

engines = {name: create_engine(f"sqlite:///{path}", future=True)
           for name, path in DB_CONFIG.items()}

def get_engine(name: str):
    if name == "all":
        return None
    if name not in engines:
        raise ValueError(f"Unsupported database: {name}")
    return engines[name]