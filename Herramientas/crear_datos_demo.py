"""
Crea una base de datos DE EJEMPLO con datos 100 % inventados.

Sirve para hacer capturas de pantalla, probar el diseño y mostrar el
programa sin usar datos reales de clientes.

La base se crea en:  database\\demo\\reservas.db
No toca la base real ni la de desarrollo.

Uso (desde la carpeta del proyecto):
    python herramientas\\crear_datos_demo.py
    python herramientas\\crear_datos_demo.py --reemplazar   (la crea de nuevo)

Para abrir el programa con esta base, mira las instrucciones al final
del mensaje que imprime este script.

Los correos son @example.com (dominio reservado para ejemplos) y los
teléfonos son ficticios, así que no puede llegar nada a una persona real.
"""

import os
import random
import sys
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DESTINO = RAIZ / "database" / "demo" / "reservas.db"

# Se define ANTES de importar database, para que use la base de ejemplo.
os.environ["RESERVAS_DB_DEMO"] = str(DESTINO)
sys.path.insert(0, str(RAIZ))

from database import database as db  # noqa: E402


# --------------------------------------------------
# DATOS INVENTADOS
# --------------------------------------------------

# (nombre, comentario)
CLIENTES = [
    ("Camila Soto", "Prefiere que la contacten por correo."),
    ("Matías Rojas", ""),
    ("Valentina Pizarro", "Cliente frecuente."),
    ("Felipe Araya", ""),
    ("Daniela Fuentes", "Celebra su cumpleaños en el evento."),
    ("Ignacio Vera", ""),
    ("Constanza Muñoz", ""),
    ("Sebastián Díaz", "Pagará el saldo antes del evento."),
    ("Javiera Núñez", ""),
    ("Tomás Herrera", "Reserva para su empresa."),
    ("Francisca Castro", ""),
    ("Benjamín Silva", ""),
    ("Antonia Reyes", ""),
    ("Rodrigo Campos", ""),
    ("Paula Mendoza", ""),
    ("Nicolás Ortiz", "Pidió confirmar con saldo pendiente."),
    ("Carolina Vega", ""),
    ("Andrés Lagos", ""),
    ("Marcela Tapia", ""),
    ("Pablo Cárdenas", "Pidió confirmar con saldo pendiente."),
]

HOY = date.today()


def dia(dias):
    """Fecha de hoy más (o menos) esa cantidad de días, como texto."""
    return (HOY + timedelta(days=dias)).isoformat()


# (nombre, descripción, valor por persona, capacidad, fecha)
ESPACIOS = [
    ("Gala de Fin de Año", "Cena y baile en el salón principal.",
     45000, 120, dia(17)),
    ("Cena Show de Primavera", "Cena con música en vivo.",
     32000, 80, dia(6)),
    ("Taller de Cocina Italiana", "Clase práctica con degustación.",
     18000, 30, dia(11)),
    ("Aniversario Corporativo", "Evento para empresas, con cóctel.",
     38000, 80, dia(33)),
    ("Noche de Jazz", "Concierto íntimo con cena.",
     25000, 60, dia(-12)),
    ("Feria Gastronómica de Otoño", "Feria con puestos y música.",
     15000, 100, dia(-35)),
]

# Por cada espacio: lista de reservas.
#   (cliente, asistentes, [pagos], acción, ingreso_verificado)
# pagos: lista de (porcentaje_del_total, método)
# acción: None, "anticipada" o "cancelar"
TOTAL = 100
RESERVAS = {
    "Gala de Fin de Año": [
        ("Camila Soto", 4, [(TOTAL, "Transferencia")], None, False),
        ("Matías Rojas", 2, [(50, "Efectivo")], None, False),
        ("Valentina Pizarro", 6, [(40, "Transferencia")], "anticipada",
         False),
        ("Felipe Araya", 3, [], None, False),
        ("Daniela Fuentes", 8, [(TOTAL, "Tarjeta")], None, False),
        ("Ignacio Vera", 2, [], "cancelar", False),
    ],
    "Cena Show de Primavera": [
        ("Constanza Muñoz", 5, [(TOTAL, "Transferencia")], None, True),
        ("Sebastián Díaz", 2, [(50, "Efectivo")], None, False),
        ("Javiera Núñez", 4, [], None, False),
        ("Tomás Herrera", 10, [(TOTAL, "Efectivo")], None, True),
    ],
    "Taller de Cocina Italiana": [
        ("Francisca Castro", 3, [(TOTAL, "Tarjeta")], None, False),
        ("Benjamín Silva", 2, [(50, "Transferencia")], None, False),
        ("Antonia Reyes", 1, [], None, False),
    ],
    "Aniversario Corporativo": [
        ("Tomás Herrera", 20, [(30, "Transferencia")], None, False),
        ("Carolina Vega", 6, [(TOTAL, "Transferencia")], None, False),
    ],
    "Noche de Jazz": [
        ("Rodrigo Campos", 4, [(TOTAL, "Transferencia")], None, False),
        ("Paula Mendoza", 2, [(TOTAL, "Efectivo")], None, False),
        ("Nicolás Ortiz", 6, [(40, "Transferencia")], "anticipada", False),
        ("Carolina Vega", 3, [(TOTAL, "Tarjeta")], None, False),
    ],
    "Feria Gastronómica de Otoño": [
        ("Andrés Lagos", 5, [(TOTAL, "Efectivo")], None, False),
        ("Marcela Tapia", 4, [(TOTAL, "Transferencia")], None, False),
        ("Pablo Cárdenas", 8, [(40, "Transferencia")], "anticipada",
         False),
    ],
}


# --------------------------------------------------
# AYUDAS
# --------------------------------------------------

def _correo_demo(nombre):
    """juan.perez@example.com a partir de 'Juan Pérez' (sin tildes)."""
    tabla = str.maketrans("áéíóúñÁÉÍÓÚÑ", "aeiounAEIOUN")
    limpio = nombre.translate(tabla).lower().replace(" ", ".")
    return f"{limpio}@example.com"


def _id_de_reserva(codigo):
    conexion = db.conectar()
    try:
        return conexion.execute(
            "SELECT id FROM reservas WHERE codigo_reserva = ?",
            (codigo,),
        ).fetchone()[0]
    finally:
        conexion.close()


def _poner_fecha_a_pagos(reserva_id, rng):
    """Reparte las fechas de los pagos en los últimos días."""
    conexion = db.conectar()
    try:
        pagos = conexion.execute(
            "SELECT id FROM pagos WHERE reserva_id = ? ORDER BY id",
            (reserva_id,),
        ).fetchall()

        for (pago_id,) in pagos:
            fecha = HOY - timedelta(days=rng.randint(1, 25))
            conexion.execute(
                "UPDATE pagos SET fecha_pago = ? WHERE id = ?",
                (f"{fecha.isoformat()} 12:00:00", pago_id),
            )
        conexion.commit()
    finally:
        conexion.close()


def _contar(tabla):
    conexion = db.conectar()
    try:
        return conexion.execute(
            f"SELECT COUNT(*) FROM {tabla}"
        ).fetchone()[0]
    finally:
        conexion.close()


# --------------------------------------------------
# PROGRAMA PRINCIPAL
# --------------------------------------------------

def main():
    # Seguridad: si el parche no está aplicado, database.py usaría la
    # base REAL. En ese caso se aborta antes de escribir nada.
    if Path(db.DATABASE_FILE).resolve() != DESTINO.resolve():
        print("ERROR: database.py no está usando la base de ejemplo.")
        print("Primero ejecuta:  python aplicar_base_demo.py")
        print("No se creó ni se cambió ninguna base de datos.")
        return 1

    if DESTINO.exists():
        if "--reemplazar" not in sys.argv:
            print(f"Ya existe una base de ejemplo en:\n  {DESTINO}")
            print("Para crearla de nuevo, ejecuta con --reemplazar")
            return 1
        DESTINO.unlink()

    rng = random.Random(42)  # mismos resultados cada vez

    db.inicializar_base_datos()

    # Clientes
    ids_clientes = {}
    for nombre, comentario in CLIENTES:
        indice = len(ids_clientes) + 1
        ids_clientes[nombre] = db.guardar_cliente(
            nombre,
            f"+5691111{indice:04d}",
            _correo_demo(nombre),
            comentario,
        )

    # Espacios
    ids_espacios = {}
    precios = {}
    fechas = {}
    for nombre, descripcion, precio, capacidad, fecha in ESPACIOS:
        ids_espacios[nombre] = db.guardar_espacio(
            nombre, descripcion, precio, capacidad, fecha
        )
        precios[nombre] = precio
        fechas[nombre] = fecha

    # Reservas, pagos y acciones
    for espacio, reservas in RESERVAS.items():
        for cliente, personas, pagos, accion, ingreso in reservas:
            total = precios[espacio] * personas

            codigo = db.guardar_reserva(
                ids_clientes[cliente],
                ids_espacios[espacio],
                fechas[espacio],
                total,
                personas,
            )
            reserva_id = _id_de_reserva(codigo)

            for porcentaje, metodo in pagos:
                monto = total * porcentaje // 100
                db.guardar_pago(reserva_id, monto, metodo)

            _poner_fecha_a_pagos(reserva_id, rng)

            if accion == "anticipada":
                db.confirmar_reserva_anticipada(reserva_id)
            elif accion == "cancelar":
                db.actualizar_estado_reserva(reserva_id, "cancelada")

            if ingreso:
                db.marcar_ingreso_reserva(reserva_id, True)

    print("Base de ejemplo creada correctamente.")
    print(f"  Archivo:   {DESTINO}")
    print(f"  Clientes:  {_contar('clientes')}")
    print(f"  Espacios:  {_contar('espacios')}")
    print(f"  Reservas:  {_contar('reservas')}")
    print(f"  Pagos:     {_contar('pagos')}")
    print()
    print("Para abrir el programa con esta base (en esta ventana):")
    print(f'  set RESERVAS_DB_DEMO={DESTINO}')
    print("  python main.py")
    print()
    print("Al abrirse, el programa archiva solo los eventos con fecha")
    print("pasada: así se llenan las pantallas Historial y Deudores.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
