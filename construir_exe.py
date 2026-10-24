"""
construir_exe.py

Arma el ejecutable del sistema de reservas con PyInstaller, en formato
CARPETA (mas confiable que un solo archivo con PySide6).

Resultado:

    dist\\SistemaReservas\\SistemaReservas.exe

Uso (desde la carpeta del proyecto, donde esta main.py):

    python construir_exe.py                 -> version de PRUEBA, con
                                               ventana negra de consola
                                               (muestra los errores)
    python construir_exe.py --sin-consola   -> version FINAL, sin consola

Nunca toca tu codigo ni tus bases de datos: solo crea las carpetas
build\\ y dist\\ y el archivo SistemaReservas.spec (los tres estan en
.gitignore y no se suben a GitHub).
"""

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
NOMBRE = "SistemaReservas"


def main():
    sin_consola = "--sin-consola" in sys.argv

    if not (RAIZ / "main.py").exists():
        print("No encuentro main.py aqui. Ejecuta el script desde la")
        print("carpeta del proyecto. No se hizo nada.")
        sys.exit(1)

    if not (RAIZ / "Styles" / "main.qss").exists():
        print("No encuentro Styles\\main.qss. No se hizo nada.")
        sys.exit(1)

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller no esta instalado en este entorno.")
        print("Instalalo con:   pip install pyinstaller")
        print("y vuelve a ejecutar este script. No se hizo nada.")
        sys.exit(1)

    comando = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--name", NOMBRE,
        # Hoja de estilos de la aplicacion
        "--add-data", "Styles;Styles",
        # Contrasena del correo (almacen de credenciales de Windows)
        "--collect-submodules", "keyring",
        "--copy-metadata", "keyring",
        "--hidden-import", "keyring.backends.Windows",
        # Revision de dominios de correo
        "--collect-submodules", "dns",
    ]

    if sin_consola:
        comando.append("--windowed")

    comando.append("main.py")

    tipo = "FINAL (sin consola)" if sin_consola else "PRUEBA (con consola)"
    print(f"Armando version {tipo}. Puede tardar unos minutos...")
    print()

    resultado = subprocess.run(comando, cwd=RAIZ)

    if resultado.returncode != 0:
        print()
        print("ERROR: PyInstaller termino con errores.")
        print("Pegame las ultimas 30 lineas de arriba.")
        sys.exit(1)

    exe = RAIZ / "dist" / NOMBRE / f"{NOMBRE}.exe"

    if not exe.exists():
        print()
        print(f"ERROR: no se creo {exe}")
        sys.exit(1)

    print()
    print("Listo. Ejecutable creado en:")
    print(f"  {exe}")
    print()
    print("Para llevarlo a otro computador copia la carpeta COMPLETA:")
    print(f"  {exe.parent}")


if __name__ == "__main__":
    main()
