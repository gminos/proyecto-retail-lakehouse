"""
Empaqueta la Lambda de la API (api/) en infra/build/api_lambda.zip para que Terraform la suba.

  - Instala api/requirements.txt con las ruedas de Linux x86_64 y Python 3.12 (las del runtime de
    Lambda), aunque se empaquete desde otra máquina: psycopg[binary] trae binarios nativos.
  - Copia handler.py, conexion_dw.py y consultas.py (sin pruebas ni SQL).
  - El .zip es reproducible (fechas y orden fijos): si el código no cambia, el hash tampoco, y
    terraform apply no vuelve a subir la función.

Se corre antes de terraform plan/apply:
  uv run --no-project python scripts/empaquetar_api.py
"""
import logging
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stdout)
logger = logging.getLogger("ceiba.empaquetar_api")

RAIZ = Path(__file__).resolve().parent.parent
CARPETA_API = RAIZ / "api"
CARPETA_PAQUETE = RAIZ / "infra/build/api"
ARCHIVO_ZIP = RAIZ / "infra/build/api_lambda.zip"
MODULOS_DE_LA_LAMBDA = ["handler.py", "conexion_dw.py", "consultas.py"]
FECHA_FIJA = (2026, 1, 1, 0, 0, 0)


def instalar_dependencias():
    subprocess.run(
        ["uv", "pip", "install", "--quiet", "--target", str(CARPETA_PAQUETE),
         "--python-platform", "x86_64-manylinux2014", "--python-version", "3.12", "--only-binary=:all:",
         "--requirement", str(CARPETA_API / "requirements.txt")],
        check=True,
    )


def comprimir(carpeta_origen: Path, archivo_destino: Path):
    archivos = sorted(ruta for ruta in carpeta_origen.rglob("*")
                      if ruta.is_file() and "__pycache__" not in ruta.parts)
    with zipfile.ZipFile(archivo_destino, "w", zipfile.ZIP_DEFLATED) as archivo_zip:
        for ruta in archivos:
            entrada = zipfile.ZipInfo(ruta.relative_to(carpeta_origen).as_posix(), FECHA_FIJA)
            entrada.external_attr = 0o644 << 16
            entrada.compress_type = zipfile.ZIP_DEFLATED
            archivo_zip.writestr(entrada, ruta.read_bytes())
    return len(archivos)


def main():
    shutil.rmtree(CARPETA_PAQUETE, ignore_errors=True)
    CARPETA_PAQUETE.mkdir(parents=True)
    instalar_dependencias()
    for nombre_modulo in MODULOS_DE_LA_LAMBDA:
        shutil.copy2(CARPETA_API / nombre_modulo, CARPETA_PAQUETE / nombre_modulo)
    cantidad_archivos = comprimir(CARPETA_PAQUETE, ARCHIVO_ZIP)
    logger.info("%s: %d archivos, %.1f MB", ARCHIVO_ZIP.relative_to(RAIZ), cantidad_archivos,
                ARCHIVO_ZIP.stat().st_size / 1024 / 1024)


if __name__ == "__main__":
    main()
