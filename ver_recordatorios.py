"""
Muestra a quién le tocaría cada recordatorio.

NO ENVÍA NINGÚN CORREO y no modifica la base de datos: solo la lee.

Uso (desde la carpeta del proyecto, con el entorno .venv activado):
    python ver_recordatorios.py              -> eventos de mañana
    python ver_recordatorios.py 2026-12-31   -> eventos de esa fecha
"""

import sys
from datetime import datetime

from database.correos import (
    calcular_recordatorios,
    formatear_fecha,
    formatear_pesos,
)


def mostrar_grupo(titulo, entradas):
    print()
    print(titulo)

    if not entradas:
        print("   (nadie)")
        return

    for e in entradas:
        marca = "ENVIAR" if e["accion"] == "enviar" else "OMITIR"
        correo = e["correo"] or "sin correo"

        print(
            f"   [{marca}] {e['codigo']} | {e['cliente']} | {correo}"
        )
        print(
            f"            pagado {formatear_pesos(e['total_pagado'])} "
            f"de {formatear_pesos(e['monto_total'])} | "
            f"saldo {formatear_pesos(e['saldo'])} | "
            f"anticipada: {'sí' if e['anticipada'] else 'no'}"
        )

        if e["motivo"]:
            print(f"            motivo: {e['motivo']}")


def main():
    fecha = None

    if len(sys.argv) > 1:
        fecha = sys.argv[1].strip()

        try:
            datetime.strptime(fecha, "%Y-%m-%d")
        except ValueError:
            print("La fecha debe tener el formato AAAA-MM-DD, por ejemplo 2026-12-31.")
            return 1

    resultado = calcular_recordatorios(fecha)

    print("=" * 60)
    print(
        "Eventos del "
        f"{formatear_fecha(resultado['fecha_evento'])} "
        "(solo mirar: NO se envía ningún correo)"
    )
    print("=" * 60)

    mostrar_grupo(
        "Recordatorio \"tu evento es mañana\" (pagaron completo o "
        "confirmación anticipada):",
        resultado["evento"],
    )
    mostrar_grupo(
        "Recordatorio de saldo pendiente (les falta pagar):",
        resultado["pago"],
    )
    mostrar_grupo(
        "Sin recordatorio:",
        resultado["sin_recordatorio"],
    )

    print()
    print("No se envió ningún correo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
