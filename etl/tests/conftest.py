"""Hace importable el paquete comun/ de etl/glue_jobs (en Glue llega como --extra-py-files)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "glue_jobs"))
