


import sqlite3
from pathlib import Path
from datetime import date


# --------------------------------------------------
# CONFIGURACIÓN DE LA BASE DE DATOS
# --------------------------------------------------

import os
import sys

PROJECT_DIR = Path(__file__).resolve().parent.parent


def _carpeta_datos():
    """Carpeta donde vive la base de datos.

    - Programando (python main.py): la carpeta database del proyecto.
    - Programa empaquetado (.exe): una carpeta propia del usuario de
        Windows, para que los datos no se pierdan al actualizar el programa.
    """
    if getattr(sys, "frozen", False):
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(base) / "SistemaReservas"
    return PROJECT_DIR / "database"


DATABASE_DIR = _carpeta_datos()
DATABASE_FILE = DATABASE_DIR / "reservas.db"

# Solo para demostraciones y capturas de pantalla: si existe la
# variable de entorno RESERVAS_DB_DEMO, se usa esa base de datos en
# lugar de la real. En el uso normal no existe y no cambia nada.
_base_demo = os.environ.get("RESERVAS_DB_DEMO")
if _base_demo:
    DATABASE_FILE = Path(_base_demo).resolve()
    DATABASE_DIR = DATABASE_FILE.parent


def conectar():
    """Abre una conexión con la base de datos."""

    DATABASE_DIR.mkdir(parents=True, exist_ok=True)

    conexion = sqlite3.connect(DATABASE_FILE)
    conexion.execute("PRAGMA foreign_keys = ON")

    return conexion


# --------------------------------------------------
# CREAR LAS TABLAS
# --------------------------------------------------


def _respaldar_base_antes_de_migrar(motivo):
    """
    Copia reservas.db a database\\respaldos antes de agregar una
    columna nueva. Usa la función de respaldo de SQLite, que genera
    una copia consistente. Solo se llama si la base ya tiene reservas.
    """

    from datetime import datetime as _datetime

    carpeta = DATABASE_DIR / "respaldos"
    carpeta.mkdir(parents=True, exist_ok=True)

    marca = _datetime.now().strftime("%Y%m%d_%H%M%S")
    destino = carpeta / f"reservas_{marca}_{motivo}.db"

    origen = sqlite3.connect(DATABASE_FILE)
    copia = sqlite3.connect(destino)

    try:
        origen.backup(copia)
    finally:
        copia.close()
        origen.close()

    return destino


def inicializar_base_datos():
    """Crea las tablas y agrega las columnas que falten."""

    conexion = conectar()

    try:
        # 1. Crear las tablas primero.
        conexion.executescript("""
            CREATE TABLE IF NOT EXISTS clientes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL,
                telefono TEXT,
                correo TEXT,
                creado_en TEXT DEFAULT CURRENT_TIMESTAMP,
                activo INTEGER NOT NULL DEFAULT 1
                    CHECK (activo IN (0, 1)),
                comentarios TEXT
            );

            CREATE TABLE IF NOT EXISTS espacios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL UNIQUE,
                descripcion TEXT,
                precio INTEGER NOT NULL CHECK (precio >= 0),
                capacidad_maxima INTEGER NOT NULL DEFAULT 0
                    CHECK (capacidad_maxima >= 0),
                activo INTEGER NOT NULL DEFAULT 1
                    CHECK (activo IN (0, 1)),
                fecha_evento TEXT
            );

            CREATE TABLE IF NOT EXISTS reservas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cliente_id INTEGER NOT NULL,
                espacio_id INTEGER NOT NULL,
                fecha_evento TEXT NOT NULL,
                monto_total INTEGER NOT NULL CHECK (monto_total >= 0),
                estado TEXT NOT NULL DEFAULT 'pendiente'
                    CHECK (
                        estado IN (
                            'pendiente',
                            'confirmada',
                            'cancelada'
                        )
                    ),
                codigo_reserva TEXT UNIQUE,
                creado_en TEXT DEFAULT CURRENT_TIMESTAMP,
                asistentes INTEGER NOT NULL DEFAULT 1,
                ingreso_verificado INTEGER NOT NULL DEFAULT 0,

                FOREIGN KEY (cliente_id)
                    REFERENCES clientes(id),

                FOREIGN KEY (espacio_id)
                    REFERENCES espacios(id)
            );

            CREATE TABLE IF NOT EXISTS pagos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reserva_id INTEGER NOT NULL,
                monto INTEGER NOT NULL CHECK (monto > 0),
                metodo TEXT,
                fecha_pago TEXT DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (reserva_id)
                    REFERENCES reservas(id)
            );

            CREATE TABLE IF NOT EXISTS historial_eventos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                codigo_reserva TEXT NOT NULL,
                cliente_nombre TEXT NOT NULL,
                cliente_telefono TEXT,
                cliente_correo TEXT,
                espacio_nombre TEXT NOT NULL,
                fecha_evento TEXT NOT NULL,
                asistentes INTEGER NOT NULL DEFAULT 0,
                monto_total INTEGER NOT NULL,
                total_pagado INTEGER NOT NULL DEFAULT 0,
                estado_original TEXT NOT NULL,
                motivo TEXT NOT NULL,
                eliminado_en TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS historial_pagos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                historial_evento_id INTEGER NOT NULL,
                pago_original_id INTEGER,
                monto INTEGER NOT NULL,
                metodo TEXT,
                fecha_pago TEXT,
                FOREIGN KEY (historial_evento_id)
                    REFERENCES historial_eventos(id)
            );
        """)

        # 2. Revisar las columnas de clientes.
        columnas_clientes = {
            columna[1]
            for columna in conexion.execute(
                "PRAGMA table_info(clientes)"
            ).fetchall()
        }

        if "activo" not in columnas_clientes:
            conexion.execute("""
                ALTER TABLE clientes
                ADD COLUMN activo INTEGER NOT NULL DEFAULT 1
                CHECK (activo IN (0, 1))
            """)

        if "comentarios" not in columnas_clientes:
            conexion.execute(
                "ALTER TABLE clientes ADD COLUMN comentarios TEXT"
            )

        # 3. Revisar las columnas de espacios.
        columnas_espacios = {
            columna[1]
            for columna in conexion.execute(
                "PRAGMA table_info(espacios)"
            ).fetchall()
        }

        if "capacidad_maxima" not in columnas_espacios:
            conexion.execute("""
                ALTER TABLE espacios
                ADD COLUMN capacidad_maxima INTEGER NOT NULL DEFAULT 0
                CHECK (capacidad_maxima >= 0)
            """)

        if "fecha_evento" not in columnas_espacios:
            conexion.execute(
                "ALTER TABLE espacios ADD COLUMN fecha_evento TEXT"
            )

        # 4. Revisar las columnas de reservas.
        columnas_reservas = {
            columna[1]
            for columna in conexion.execute(
                "PRAGMA table_info(reservas)"
            ).fetchall()
        }

        if "asistentes" not in columnas_reservas:
            conexion.execute("""
                ALTER TABLE reservas
                ADD COLUMN asistentes INTEGER NOT NULL DEFAULT 1
            """)

        # Las reservas antiguas que aún no tenían este dato
        # representan una persona por reserva.
        conexion.execute("""
            UPDATE reservas
            SET asistentes = 1
            WHERE asistentes IS NULL OR asistentes < 1
        """)

        if "ingreso_verificado" not in columnas_reservas:
            conexion.execute("""
                ALTER TABLE reservas
                ADD COLUMN ingreso_verificado INTEGER NOT NULL DEFAULT 0
            """)

        # 1 = la reserva se confirmó con "confirmación anticipada"
        # (confirmada aunque todavía deba saldo). 0 = normal.
        if "confirmacion_anticipada" not in columnas_reservas:
            # Guardar lo anterior y hacer un respaldo ANTES de
            # cambiar la estructura (solo si ya hay reservas).
            conexion.commit()

            hay_reservas = conexion.execute(
                "SELECT COUNT(*) FROM reservas"
            ).fetchone()[0]

            if hay_reservas:
                _respaldar_base_antes_de_migrar("antes_anticipada")

            conexion.execute("""
                ALTER TABLE reservas
                ADD COLUMN confirmacion_anticipada INTEGER NOT NULL
                DEFAULT 0
            """)

        conexion.commit()
        print("Base de datos inicializada correctamente.")

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()



# --------------------------------------------------
# CLIENTES
# --------------------------------------------------


CARACTERES_TELEFONO = frozenset("0123456789+-")


def mensaje_error_telefono(telefono):
    """
    Revisa un teléfono. Devuelve None si está bien, o un texto que
    explica qué corregir. Vacío es válido (el teléfono es opcional).
    """

    telefono = (telefono or "").strip()

    if not telefono:
        return None

    if not set(telefono) <= CARACTERES_TELEFONO:
        return (
            "El teléfono solo puede tener números, guion (-) y el "
            "signo +.\n"
            "No se permiten espacios, paréntesis, puntos ni letras.\n\n"
            "Ejemplos: +56912345678  o  9-1234-5678"
        )

    if "+" in telefono[1:]:
        return (
            "El signo + solo puede ir al comienzo del teléfono.\n\n"
            "Ejemplo: +56912345678"
        )

    if not any(caracter.isdigit() for caracter in telefono):
        return "El teléfono debe tener al menos un número."

    return None


def guardar_cliente(nombre, telefono, correo, comentarios=""):
    """Guarda un cliente nuevo con comentarios opcionales."""

    conexion = conectar()

    try:
        cursor = conexion.execute(
            """
            INSERT INTO clientes (nombre, telefono, correo, comentarios)
            VALUES (?, ?, ?, ?)
            """,
            (nombre, telefono, correo, comentarios)
        )

        conexion.commit()
        return cursor.lastrowid

    finally:
        conexion.close()




def listar_clientes():
    """Devuelve los clientes registrados y sus comentarios."""

    conexion = conectar()

    try:
        cursor = conexion.execute(
            """
            SELECT id, nombre, telefono, correo, comentarios
            FROM clientes
            ORDER BY nombre
            """
        )

        return cursor.fetchall()

    finally:
        conexion.close()

def actualizar_comentarios_cliente(cliente_id, comentarios):
    """Actualiza los comentarios de un cliente existente."""

    conexion = conectar()

    try:
        resultado = conexion.execute(
            """
            UPDATE clientes
            SET comentarios = ?
            WHERE id = ?
            """,
            (comentarios, cliente_id),
        )

        if resultado.rowcount == 0:
            raise ValueError("No se encontró el cliente seleccionado.")

        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()



def actualizar_cliente(cliente_id, nombre, telefono, correo, comentarios):
    """Actualiza TODOS los datos de un cliente existente."""

    nombre = (nombre or "").strip()
    telefono = (telefono or "").strip()
    correo = (correo or "").strip()
    comentarios = (comentarios or "").strip()

    if not nombre:
        raise ValueError("El nombre del cliente es obligatorio.")

    conexion = conectar()

    try:
        resultado = conexion.execute(
            """
            UPDATE clientes
            SET nombre = ?,
                telefono = ?,
                correo = ?,
                comentarios = ?
            WHERE id = ?
            """,
            (nombre, telefono, correo, comentarios, cliente_id),
        )

        if resultado.rowcount == 0:
            raise ValueError("No se encontró el cliente seleccionado.")

        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()


# --------------------------------------------------
# ESPACIOS
# --------------------------------------------------

def guardar_espacio(nombre, descripcion, precio, capacidad_maxima, fecha_evento):
    nombre = nombre.strip()
    descripcion = descripcion.strip()
    precio = int(precio)
    capacidad_maxima = int(capacidad_maxima)
    fecha_evento = (fecha_evento or "").strip()

    if not fecha_evento:
        raise ValueError("Debes seleccionar la fecha del evento.")

    if not nombre:
        raise ValueError("El nombre del espacio es obligatorio.")

    if precio <= 0:
        raise ValueError("El valor por persona debe ser mayor que cero.")

    if capacidad_maxima <= 0:
        raise ValueError("La capacidad máxima debe ser mayor que cero.")

    conexion = conectar()

    try:
        cursor = conexion.execute(
            """
            INSERT INTO espacios (
                nombre,
                descripcion,
                precio,
                capacidad_maxima,
                fecha_evento
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (nombre, descripcion, precio, capacidad_maxima, fecha_evento),
        )

        conexion.commit()
        return cursor.lastrowid

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()


def listar_espacios():
    conexion = conectar()

    try:
        cursor = conexion.execute(
            """
            SELECT
                id,
                nombre,
                descripcion,
                precio,
                activo,
                capacidad_maxima,
                fecha_evento
            FROM espacios
            ORDER BY nombre
            """
        )

        return cursor.fetchall()

    finally:
        conexion.close()



def actualizar_espacio(
    espacio_id,
    nombre,
    descripcion,
    precio,
    capacidad_maxima,
    fecha_evento,
):
    nombre = nombre.strip()
    descripcion = descripcion.strip()
    precio = int(precio)
    capacidad_maxima = int(capacidad_maxima)
    fecha_evento = (fecha_evento or "").strip()

    if not fecha_evento:
        raise ValueError("Debes seleccionar la fecha del evento.")

    if not nombre:
        raise ValueError("El nombre del espacio es obligatorio.")

    if precio <= 0:
        raise ValueError("El valor por persona debe ser mayor que cero.")

    if capacidad_maxima <= 0:
        raise ValueError("La capacidad máxima debe ser mayor que cero.")

    conexion = conectar()

    try:
        # Obtener los datos actuales del evento.
        espacio = conexion.execute(
            """
            SELECT fecha_evento
            FROM espacios
            WHERE id = ?
            """,
            (espacio_id,),
        ).fetchone()

        if espacio is None:
            raise ValueError("No se encontró el espacio seleccionado.")

        fecha_actual = espacio[0]

        # Contar todas las reservas para proteger la fecha original.
        total_reservas = conexion.execute(
            """
            SELECT COUNT(*)
            FROM reservas
            WHERE espacio_id = ?
            """,
            (espacio_id,),
        ).fetchone()[0]

        if fecha_evento != (fecha_actual or "") and total_reservas > 0:
            raise ValueError(
                "No puedes cambiar la fecha de un evento que ya tiene "
                "reservas. Crea un espacio nuevo para el nuevo evento."
            )

        # Contar los asistentes de las reservas que ocupan cupos.
        asistentes_reservados = conexion.execute(
            """
            SELECT COALESCE(SUM(asistentes), 0)
            FROM reservas
            WHERE espacio_id = ?
              AND estado != 'cancelada'
            """,
            (espacio_id,),
        ).fetchone()[0]

        if capacidad_maxima < asistentes_reservados:
            raise ValueError(
                f"No puedes establecer una capacidad de "
                f"{capacidad_maxima} personas: ya hay "
                f"{asistentes_reservados} asistentes reservados."
            )

        # Actualizar solo después de superar las validaciones.
        conexion.execute(
            """
            UPDATE espacios
            SET nombre = ?,
                descripcion = ?,
                precio = ?,
                capacidad_maxima = ?,
                fecha_evento = ?
            WHERE id = ?
            """,
            (
                nombre,
                descripcion,
                precio,
                capacidad_maxima,
                fecha_evento,
                espacio_id,
            ),
        )

        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()



# --------------------------------------------------
# EJECUCIÓN DIRECTA DE ESTE ARCHIVO
# --------------------------------------------------

# --------------------------------------------------
# RESERVAS
# --------------------------------------------------

from datetime import date
from uuid import uuid4




def guardar_reserva(
    cliente_id,
    espacio_id,
    fecha_evento,
    monto_total,
    asistentes=0,
):
    """Guarda una reserva validando los cupos disponibles."""

    conexion = conectar()

    try:
        cliente = conexion.execute(
            """
            SELECT id
            FROM clientes
            WHERE id = ? AND activo = 1
            """,
            (cliente_id,),
        ).fetchone()

        if cliente is None:
            raise ValueError(
                "El cliente no existe o está archivado."
            )

        espacio = conexion.execute(
            """
            SELECT id, capacidad_maxima, fecha_evento
            FROM espacios
            WHERE id = ? AND activo = 1
            """,
            (espacio_id,),
        ).fetchone()

        if espacio is None:
            raise ValueError(
                "El espacio no existe o está desactivado."
            )

        capacidad_maxima = espacio[1]
        fecha_fija_espacio = espacio[2]

        if not fecha_fija_espacio:
            raise ValueError(
                "Debes configurar la fecha del evento en la sección Espacios "
                "antes de crear reservas."
            )

        if fecha_evento != fecha_fija_espacio:
            raise ValueError(
                "La fecha de la reserva debe coincidir con la fecha fija "
                "configurada para este espacio."
            )

        if capacidad_maxima <= 0:
            raise ValueError(
                "Debes configurar la capacidad máxima del espacio "
                "antes de crear reservas."
            )

        if not isinstance(monto_total, int) or isinstance(
            monto_total, bool
        ):
            raise ValueError(
                "El monto total debe ser un número entero."
            )

        if monto_total <= 0:
            raise ValueError(
                "El monto total debe ser mayor que cero."
            )

        if not isinstance(asistentes, int) or isinstance(
            asistentes, bool
        ):
            raise ValueError(
                "Los asistentes deben ser un número entero."
            )

        if asistentes < 1:
            raise ValueError(
                "La reserva debe tener al menos un asistente."
            )

        ocupacion = conexion.execute(
            """
            SELECT COALESCE(SUM(asistentes), 0)
            FROM reservas
            WHERE espacio_id = ?
              AND fecha_evento = ?
              AND estado != 'cancelada'
            """,
            (espacio_id, fecha_evento),
        ).fetchone()

        asistentes_reservados = ocupacion[0]
        cupos_disponibles = (
            capacidad_maxima - asistentes_reservados
        )

        if asistentes > cupos_disponibles:
            raise ValueError(
                f"No hay suficientes cupos para esta reserva. "
                f"Capacidad máxima: {capacidad_maxima}. "
                f"Personas ya reservadas: {asistentes_reservados}. "
                f"Cupos disponibles: {max(0, cupos_disponibles)}. "
                f"Personas solicitadas: {asistentes}."
            )

        codigo = (
            f"RES-{date.today():%Y%m%d}-"
            f"{uuid4().hex[:6].upper()}"
        )

        conexion.execute(
            """
            INSERT INTO reservas (
                cliente_id,
                espacio_id,
                fecha_evento,
                monto_total,
                estado,
                codigo_reserva,
                asistentes
            )
            VALUES (?, ?, ?, ?, 'pendiente', ?, ?)
            """,
            (
                cliente_id,
                espacio_id,
                fecha_evento,
                monto_total,
                codigo,
                asistentes,
            ),
        )

        conexion.commit()

        return codigo

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()



def listar_reservas():
    """
    Lista las reservas con sus clientes, espacios y saldos.
    El ultimo valor de cada fila es el ID real del cliente.
    """

    conexion = conectar()

    try:
        cursor = conexion.execute(
            """
            SELECT
                r.id,
                r.codigo_reserva,
                c.nombre,
                e.nombre,
                r.fecha_evento,
                r.asistentes,
                r.monto_total,
                COALESCE(SUM(p.monto), 0) AS total_pagado,
                r.estado,
                c.id
            FROM reservas r
            INNER JOIN clientes c ON c.id = r.cliente_id
            INNER JOIN espacios e ON e.id = r.espacio_id
            LEFT JOIN pagos p ON p.reserva_id = r.id
            GROUP BY r.id
            ORDER BY r.fecha_evento, r.id
            """
        )

        return cursor.fetchall()

    finally:
        conexion.close()



def listar_espacios_activos():
    """Devuelve los espacios activos con precio y capacidad."""

    conexion = conectar()

    try:
        cursor = conexion.execute(
            """
            SELECT id, nombre, precio, capacidad_maxima, fecha_evento
            FROM espacios
            WHERE activo = 1
            ORDER BY nombre
            """
        )

        return cursor.fetchall()

    finally:
        conexion.close()


def contar_asistentes_reservados(espacio_id, fecha_evento):
    """Cuenta asistentes de reservas no canceladas para un espacio y fecha."""

    conexion = conectar()

    try:
        resultado = conexion.execute(
            """
            SELECT COALESCE(SUM(asistentes), 0)
            FROM reservas
            WHERE espacio_id = ?
              AND fecha_evento = ?
              AND estado != 'cancelada'
            """,
            (espacio_id, fecha_evento),
        ).fetchone()

        return resultado[0] or 0

    finally:
        conexion.close()


# --------------------------------------------------
# PAGOS
# --------------------------------------------------


def guardar_pago(reserva_id, monto, metodo):
    """
    Registra un pago y confirma la reserva cuando queda pagada.

    Devuelve True solo si ESTE pago hizo pasar la reserva de
    'pendiente' a 'confirmada'. En cualquier otro caso devuelve False.
    """

    conexion = conectar()

    try:
        reserva = conexion.execute(
            """
            SELECT monto_total, estado
            FROM reservas
            WHERE id = ?
            """,
            (reserva_id,)
        ).fetchone()

        if reserva is None:
            raise ValueError("La reserva seleccionada no existe.")

        monto_total, estado = reserva

        if estado == "cancelada":
            raise ValueError(
                "No se pueden registrar pagos en una reserva cancelada."
            )

        if not isinstance(monto, int) or isinstance(monto, bool) or monto <= 0:
            raise ValueError(
                "El monto debe ser un número entero mayor que cero."
            )

        if not metodo or not metodo.strip():
            raise ValueError("Debes seleccionar un método de pago.")

        total_pagado = conexion.execute(
            """
            SELECT COALESCE(SUM(monto), 0)
            FROM pagos
            WHERE reserva_id = ?
            """,
            (reserva_id,)
        ).fetchone()[0]

        saldo = monto_total - total_pagado

        if monto > saldo:
            raise ValueError(
                f"El pago supera el saldo pendiente de ${saldo:,}."
                .replace(",", ".")
            )

        # Registrar el nuevo pago.
        conexion.execute(
            """
            INSERT INTO pagos (reserva_id, monto, metodo)
            VALUES (?, ?, ?)
            """,
            (reserva_id, monto, metodo.strip())
        )

        # Calcular cuánto se ha pagado en total, incluido el nuevo pago.
        nuevo_total_pagado = conexion.execute(
            """
            SELECT COALESCE(SUM(monto), 0)
            FROM pagos
            WHERE reserva_id = ?
            """,
            (reserva_id,)
        ).fetchone()[0]

        confirmada_ahora = False

        # Si se pagó el total, confirmar automáticamente la reserva.
        if nuevo_total_pagado >= monto_total:
            resultado = conexion.execute(
                """
                UPDATE reservas
                SET estado = 'confirmada'
                WHERE id = ?
                  AND estado = 'pendiente'
                """,
                (reserva_id,)
            )

            # rowcount es mayor que 0 solo si la reserva estaba
            # pendiente y este pago la confirmó.
            confirmada_ahora = resultado.rowcount > 0

        conexion.commit()

        return confirmada_ahora

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()



def listar_reservas_para_pagos():
    """Devuelve las reservas con el total pagado y el saldo pendiente."""

    conexion = conectar()

    try:
        cursor = conexion.execute(
            """
            SELECT
                r.id,
                r.codigo_reserva,
                c.nombre,
                e.nombre,
                r.fecha_evento,
                r.monto_total,
                COALESCE(SUM(p.monto), 0) AS total_pagado,
                r.monto_total - COALESCE(SUM(p.monto), 0) AS saldo,
                r.estado
            FROM reservas r
            INNER JOIN clientes c ON c.id = r.cliente_id
            INNER JOIN espacios e ON e.id = r.espacio_id
            LEFT JOIN pagos p ON p.reserva_id = r.id
            GROUP BY r.id
            ORDER BY r.fecha_evento, r.id
            """
        )

        return cursor.fetchall()

    finally:
        conexion.close()




def listar_pagos():
    """
    Devuelve los pagos de reservas actuales y archivadas,
    incluyendo el nombre del evento o espacio.

    Al final de cada fila agrega: ID del cliente (solo en pagos
    actuales; None en los archivados), y telefono y correo historicos
    (solo en pagos archivados; None en los actuales).
    """

    conexion = conectar()

    try:
        cursor = conexion.execute(
            """
            SELECT
                p.id,
                r.codigo_reserva,
                c.nombre,
                e.nombre,
                p.monto,
                p.metodo,
                p.fecha_pago,
                c.id,
                NULL,
                NULL
            FROM pagos p
            INNER JOIN reservas r
                ON r.id = p.reserva_id
            INNER JOIN clientes c
                ON c.id = r.cliente_id
            INNER JOIN espacios e
                ON e.id = r.espacio_id

            UNION ALL

            SELECT
                -hp.id,
                he.codigo_reserva,
                he.cliente_nombre,
                he.espacio_nombre,
                hp.monto,
                hp.metodo,
                hp.fecha_pago,
                NULL,
                he.cliente_telefono,
                he.cliente_correo
            FROM historial_pagos hp
            INNER JOIN historial_eventos he
                ON he.id = hp.historial_evento_id

            ORDER BY 7 DESC, 1 DESC
            """
        )

        return cursor.fetchall()

    finally:
        conexion.close()



def obtener_resumen_general():
    """Obtiene los totales generales de las reservas y sus pagos."""

    conexion = conectar()

    try:
        resumen = conexion.execute(
            """
            SELECT
                COALESCE(SUM(r.monto_total), 0),
                COALESCE(SUM(
                    (
                        SELECT COALESCE(SUM(p.monto), 0)
                        FROM pagos p
                        WHERE p.reserva_id = r.id
                    )
                ), 0),
                COUNT(r.id)
            FROM reservas r
            WHERE r.estado != 'cancelada'
            """
        ).fetchone()

        total_reservado, total_pagado, cantidad_reservas = resumen
        saldo_pendiente = total_reservado - total_pagado

        return (
            total_reservado,
            total_pagado,
            saldo_pendiente,
            cantidad_reservas,
        )

    finally:
        conexion.close()


def obtener_resumen_inicio():
    """
    Totales de la página Inicio: reservas activas + eventos archivados.

    Lo que ya se pagó no desaparece al archivar un evento, así que el
    Historial también suma. Las reservas canceladas no cuentan, igual
    que en las activas. El saldo pendiente sale solo de las reservas
    activas (las deudas de eventos cerrados siguen siendo reservas
    activas hasta que se pagan).

    Devuelve: total reservado, total recibido, saldo pendiente,
    cantidad de reservas activas y cantidad de reservas archivadas.
    """

    (
        total_reservado,
        total_pagado,
        saldo_pendiente,
        cantidad_activas,
    ) = obtener_resumen_general()

    conexion = conectar()

    try:
        (
            archivado_reservado,
            archivado_pagado,
            cantidad_archivadas,
        ) = conexion.execute(
            """
            SELECT
                COALESCE(SUM(monto_total), 0),
                COALESCE(SUM(total_pagado), 0),
                COUNT(id)
            FROM historial_eventos
            WHERE COALESCE(estado_original, '') != 'cancelada'
            """
        ).fetchone()

    finally:
        conexion.close()

    return (
        total_reservado + archivado_reservado,
        total_pagado + archivado_pagado,
        saldo_pendiente,
        cantidad_activas,
        cantidad_archivadas,
    )


def actualizar_estado_reserva(reserva_id, nuevo_estado):
    """Cambia manualmente el estado de una reserva existente."""

    estados_validos = {"pendiente", "confirmada", "cancelada"}

    if nuevo_estado not in estados_validos:
        raise ValueError("El estado seleccionado no es válido.")

    conexion = conectar()

    try:
        # La marca de confirmación anticipada solo tiene sentido
        # mientras la reserva sigue confirmada.
        resultado = conexion.execute(
            """
            UPDATE reservas
            SET estado = ?,
                confirmacion_anticipada = CASE
                    WHEN ? = 'confirmada' THEN confirmacion_anticipada
                    ELSE 0
                END
            WHERE id = ?
            """,
            (nuevo_estado, nuevo_estado, reserva_id),
        )

        if resultado.rowcount == 0:
            raise ValueError("No se encontró la reserva seleccionada.")

        conexion.commit()

    finally:
        conexion.close()
        
# --------------------------------------------------
# CONFIRMACIÓN ANTICIPADA
# --------------------------------------------------


def confirmar_reserva_anticipada(reserva_id):
    """
    Confirma una reserva PENDIENTE aunque todavía tenga saldo por
    pagar ("confirmación anticipada") y deja la marca en la base.

    - Solo funciona con reservas pendientes.
    - Si la reserva ya no debe nada, se confirma normal (sin marca).
    - Devuelve el saldo que queda por pagar (0 si no debe nada).
    """

    conexion = conectar()

    try:
        fila = conexion.execute(
            """
            SELECT monto_total, estado
            FROM reservas
            WHERE id = ?
            """,
            (reserva_id,),
        ).fetchone()

        if fila is None:
            raise ValueError("La reserva seleccionada no existe.")

        monto_total, estado = fila

        if estado == "cancelada":
            raise ValueError(
                "No se puede confirmar una reserva cancelada."
            )

        if estado == "confirmada":
            raise ValueError("Esta reserva ya está confirmada.")

        total_pagado = conexion.execute(
            """
            SELECT COALESCE(SUM(monto), 0)
            FROM pagos
            WHERE reserva_id = ?
            """,
            (reserva_id,),
        ).fetchone()[0]

        saldo = max(monto_total - total_pagado, 0)
        anticipada = 1 if saldo > 0 else 0

        resultado = conexion.execute(
            """
            UPDATE reservas
            SET estado = 'confirmada',
                confirmacion_anticipada = ?
            WHERE id = ?
              AND estado = 'pendiente'
            """,
            (anticipada, reserva_id),
        )

        if resultado.rowcount == 0:
            raise ValueError(
                "La reserva cambió de estado. Actualiza la lista e "
                "inténtalo de nuevo."
            )

        conexion.commit()

        return saldo

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()


def listar_ids_reservas_anticipadas():
    """Devuelve el conjunto de IDs de reservas con la marca anticipada."""

    conexion = conectar()

    try:
        filas = conexion.execute(
            """
            SELECT id
            FROM reservas
            WHERE confirmacion_anticipada = 1
              AND estado = 'confirmada'
            """
        ).fetchall()

        return {fila[0] for fila in filas}

    finally:
        conexion.close()


# --------------------------------------------------
# MEJORAS: RESUMEN POR ESPACIO
# --------------------------------------------------

def obtener_resumen_por_espacio():
    """Devuelve los montos y reservas vigentes de cada espacio."""

    conexion = conectar()

    try:
        cursor = conexion.execute(
            """
            SELECT
                e.id,
                e.nombre,
                COALESCE(SUM(
                    CASE
                        WHEN r.estado != 'cancelada'
                        THEN r.monto_total
                        ELSE 0
                    END
                ), 0) AS total_reservado,
                COALESCE(SUM(
                    CASE
                        WHEN r.estado != 'cancelada' THEN (
                            SELECT COALESCE(SUM(p.monto), 0)
                            FROM pagos p
                            WHERE p.reserva_id = r.id
                        )
                        ELSE 0
                    END
                ), 0) AS total_pagado,
                COUNT(
                    CASE
                        WHEN r.estado != 'cancelada' THEN r.id
                    END
                ) AS cantidad_reservas
            FROM espacios e
            LEFT JOIN reservas r ON r.espacio_id = e.id
            GROUP BY e.id, e.nombre
            ORDER BY e.nombre
            """
        )

        resultados = []

        for fila in cursor.fetchall():
            espacio_id, nombre, reservado, pagado, cantidad = fila
            resultados.append(
                (
                    espacio_id,
                    nombre,
                    reservado,
                    pagado,
                    reservado - pagado,
                    cantidad,
                )
            )

        return resultados

    finally:
        conexion.close()


# --------------------------------------------------
# MEJORAS: CONSULTA PARA EL CALENDARIO
# --------------------------------------------------

def listar_reservas_por_fecha(fecha_evento, espacio_id=None):
    """Busca reservas vigentes para una fecha y espacio opcional."""

    conexion = conectar()

    try:
        consulta = """
            SELECT
                r.id,
                r.codigo_reserva,
                c.nombre,
                e.nombre,
                r.fecha_evento,
                r.monto_total,
                COALESCE((
                    SELECT SUM(p.monto)
                    FROM pagos p
                    WHERE p.reserva_id = r.id
                ), 0) AS total_pagado,
                r.estado
            FROM reservas r
            INNER JOIN clientes c ON c.id = r.cliente_id
            INNER JOIN espacios e ON e.id = r.espacio_id
            WHERE r.fecha_evento = ?
              AND r.estado != 'cancelada'
        """

        parametros = [fecha_evento]

        if espacio_id is not None:
            consulta += " AND r.espacio_id = ?"
            parametros.append(espacio_id)

        consulta += " ORDER BY e.nombre, r.id"

        cursor = conexion.execute(consulta, parametros)
        return cursor.fetchall()

    finally:
        conexion.close()


# --------------------------------------------------
# MEJORAS: HISTORIAL DE PAGOS POR RESERVA
# --------------------------------------------------

def listar_pagos_por_reserva(reserva_id):
    """Devuelve los abonos de una reserva específica."""

    conexion = conectar()

    try:
        cursor = conexion.execute(
            """
            SELECT
                p.id,
                r.codigo_reserva,
                c.nombre,
                p.monto,
                p.metodo,
                p.fecha_pago
            FROM pagos p
            INNER JOIN reservas r ON r.id = p.reserva_id
            INNER JOIN clientes c ON c.id = r.cliente_id
            WHERE p.reserva_id = ?
            ORDER BY p.fecha_pago DESC, p.id DESC
            """,
            (reserva_id,),
        )

        return cursor.fetchall()

    finally:
        conexion.close()


# --------------------------------------------------
# MEJORAS: ELIMINACIÓN PROTEGIDA
# --------------------------------------------------



def eliminar_reserva_sin_pagos(reserva_id):
    """
    Archiva una reserva cancelada y sus pagos antes de eliminarla.
    Los pagos quedan conservados en el historial independiente.
    """

    conexion = conectar()

    try:
        reserva = conexion.execute(
            """
            SELECT
                r.id,
                r.codigo_reserva,
                c.nombre,
                c.telefono,
                c.correo,
                e.nombre,
                r.fecha_evento,
                r.asistentes,
                r.monto_total,
                r.estado
            FROM reservas r
            INNER JOIN clientes c ON c.id = r.cliente_id
            INNER JOIN espacios e ON e.id = r.espacio_id
            WHERE r.id = ?
            """,
            (reserva_id,),
        ).fetchone()

        if reserva is None:
            raise ValueError(
                "La reserva seleccionada no existe."
            )

        (
            reserva_id,
            codigo,
            cliente_nombre,
            cliente_telefono,
            cliente_correo,
            espacio_nombre,
            fecha_evento,
            asistentes,
            monto_total,
            estado,
        ) = reserva

        if estado != "cancelada":
            raise ValueError(
                "Solo se pueden eliminar reservas canceladas."
            )

        pagos = conexion.execute(
            """
            SELECT id, monto, metodo, fecha_pago
            FROM pagos
            WHERE reserva_id = ?
            ORDER BY fecha_pago, id
            """,
            (reserva_id,),
        ).fetchall()

        total_pagado = sum(pago[1] for pago in pagos)

        # 1. Guardar los datos del evento en el historial.
        cursor = conexion.execute(
            """
            INSERT INTO historial_eventos (
                codigo_reserva,
                cliente_nombre,
                cliente_telefono,
                cliente_correo,
                espacio_nombre,
                fecha_evento,
                asistentes,
                monto_total,
                total_pagado,
                estado_original,
                motivo
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                codigo,
                cliente_nombre,
                cliente_telefono,
                cliente_correo,
                espacio_nombre,
                fecha_evento,
                asistentes or 0,
                monto_total,
                total_pagado,
                estado,
                "Reserva cancelada eliminada manualmente",
            ),
        )

        historial_evento_id = cursor.lastrowid

        # 2. Copiar cada pago al historial permanente.
        for pago in pagos:
            pago_id, monto, metodo, fecha_pago = pago

            conexion.execute(
                """
                INSERT INTO historial_pagos (
                    historial_evento_id,
                    pago_original_id,
                    monto,
                    metodo,
                    fecha_pago
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    historial_evento_id,
                    pago_id,
                    monto,
                    metodo,
                    fecha_pago,
                ),
            )

        # 3. Eliminar los pagos originales después de copiarlos.
        conexion.execute(
            "DELETE FROM pagos WHERE reserva_id = ?",
            (reserva_id,),
        )

        # 4. Eliminar la reserva original.
        conexion.execute(
            "DELETE FROM reservas WHERE id = ?",
            (reserva_id,),
        )

        # Confirmar todos los cambios juntos.
        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()



# --------------------------------------------------
# CLIENTES: ARCHIVAR, REACTIVAR Y ELIMINAR
# --------------------------------------------------

def listar_clientes_activos():
    """Lista clientes disponibles para crear nuevas reservas."""

    conexion = conectar()

    try:
        return conexion.execute(
            """
            SELECT id, nombre, telefono, correo
            FROM clientes
            WHERE activo = 1
            ORDER BY nombre
            """
        ).fetchall()

    finally:
        conexion.close()


def archivar_cliente(cliente_id):
    """Oculta un cliente de las nuevas operaciones sin borrar su historial."""

    conexion = conectar()

    try:
        resultado = conexion.execute(
            """
            UPDATE clientes
            SET activo = 0
            WHERE id = ?
            """,
            (cliente_id,),
        )

        if resultado.rowcount == 0:
            raise ValueError("No se encontró el cliente seleccionado.")

        conexion.commit()

    finally:
        conexion.close()


def reactivar_cliente(cliente_id):
    """Vuelve a habilitar un cliente archivado."""

    conexion = conectar()

    try:
        resultado = conexion.execute(
            """
            UPDATE clientes
            SET activo = 1
            WHERE id = ?
            """,
            (cliente_id,),
        )

        if resultado.rowcount == 0:
            raise ValueError("No se encontró el cliente seleccionado.")

        conexion.commit()

    finally:
        conexion.close()


def eliminar_cliente_sin_reservas(cliente_id):
    """Elimina definitivamente un cliente si no tiene reservas."""

    conexion = conectar()

    try:
        cliente = conexion.execute(
            "SELECT id FROM clientes WHERE id = ?",
            (cliente_id,),
        ).fetchone()

        if cliente is None:
            raise ValueError("No se encontró el cliente seleccionado.")

        cantidad = conexion.execute(
            """
            SELECT COUNT(*)
            FROM reservas
            WHERE cliente_id = ?
            """,
            (cliente_id,),
        ).fetchone()[0]

        if cantidad > 0:
            raise ValueError(
                "Este cliente tiene reservas asociadas. "
                "No se puede eliminar definitivamente; "
                "archívalo para conservar su historial."
            )

        conexion.execute(
            "DELETE FROM clientes WHERE id = ?",
            (cliente_id,),
        )

        conexion.commit()

    finally:
        conexion.close()

# --------------------------------------------------
# ESPACIOS: DESACTIVAR, REACTIVAR Y ELIMINAR
# --------------------------------------------------

def desactivar_espacio(espacio_id):
    """Desactiva un espacio sin borrar su historial."""

    conexion = conectar()

    try:
        resultado = conexion.execute(
            """
            UPDATE espacios
            SET activo = 0
            WHERE id = ?
            """,
            (espacio_id,),
        )

        if resultado.rowcount == 0:
            raise ValueError("No se encontró el espacio seleccionado.")

        conexion.commit()

    finally:
        conexion.close()


def reactivar_espacio(espacio_id):
    """Vuelve a habilitar un espacio desactivado."""

    conexion = conectar()

    try:
        resultado = conexion.execute(
            """
            UPDATE espacios
            SET activo = 1
            WHERE id = ?
            """,
            (espacio_id,),
        )

        if resultado.rowcount == 0:
            raise ValueError("No se encontró el espacio seleccionado.")

        conexion.commit()

    finally:
        conexion.close()


def eliminar_espacio_sin_reservas(espacio_id):
    """Elimina un espacio únicamente si no tiene reservas asociadas."""

    conexion = conectar()

    try:
        espacio = conexion.execute(
            "SELECT id FROM espacios WHERE id = ?",
            (espacio_id,),
        ).fetchone()

        if espacio is None:
            raise ValueError("No se encontró el espacio seleccionado.")

        cantidad = conexion.execute(
            """
            SELECT COUNT(*)
            FROM reservas
            WHERE espacio_id = ?
            """,
            (espacio_id,),
        ).fetchone()[0]

        if cantidad > 0:
            raise ValueError(
                "Este espacio tiene reservas asociadas. "
                "No se puede eliminar definitivamente; "
                "desactívalo para conservar el historial."
            )

        conexion.execute(
            "DELETE FROM espacios WHERE id = ?",
            (espacio_id,),
        )

        conexion.commit()

    finally:
        conexion.close()

def listar_historial_eventos(espacio_nombre=None):
    """
    Consulta los eventos archivados.
    Si se indica un espacio, filtra el historial por ese espacio.

    Devuelve:
    ID, código, cliente, teléfono, correo, espacio, fecha,
    asistentes, total, pagado, saldo, estado original,
    motivo y fecha de archivo.
    """

    conexion = conectar()

    try:
        consulta = """
            SELECT
                id,
                codigo_reserva,
                cliente_nombre,
                cliente_telefono,
                cliente_correo,
                espacio_nombre,
                fecha_evento,
                asistentes,
                monto_total,
                total_pagado,
                monto_total - total_pagado AS saldo_pendiente,
                estado_original,
                motivo,
                eliminado_en
            FROM historial_eventos
        """

        parametros = ()

        if espacio_nombre:
            consulta += " WHERE espacio_nombre = ?"
            parametros = (espacio_nombre,)

        consulta += """
            ORDER BY fecha_evento DESC, id DESC
        """

        cursor = conexion.execute(
            consulta,
            parametros,
        )

        return cursor.fetchall()

    finally:
        conexion.close()


def listar_deudas_eventos_cerrados(espacio_nombre=None):
    """
    Devuelve las reservas que siguen activas en eventos ya cerrados
    (espacio inactivo) y todavia tienen saldo por pagar.

    Devuelve:
    ID, codigo, cliente, telefono, correo, espacio, fecha, total,
    pagado, saldo, estado, confirmacion anticipada e ID del cliente.
    """

    conexion = conectar()

    try:
        consulta = """
            SELECT
                r.id,
                r.codigo_reserva,
                c.nombre,
                c.telefono,
                c.correo,
                e.nombre,
                r.fecha_evento,
                r.monto_total,
                COALESCE(SUM(p.monto), 0) AS total_pagado,
                r.monto_total - COALESCE(SUM(p.monto), 0) AS saldo,
                r.estado,
                r.confirmacion_anticipada,
                c.id
            FROM reservas r
            INNER JOIN clientes c ON c.id = r.cliente_id
            INNER JOIN espacios e ON e.id = r.espacio_id
            LEFT JOIN pagos p ON p.reserva_id = r.id
            WHERE e.activo = 0
              AND COALESCE(r.estado, '') != 'cancelada'
        """

        parametros = ()

        if espacio_nombre:
            consulta += " AND e.nombre = ?"
            parametros = (espacio_nombre,)

        consulta += """
            GROUP BY r.id
            HAVING r.monto_total - COALESCE(SUM(p.monto), 0) > 0
            ORDER BY r.fecha_evento, r.id
        """

        cursor = conexion.execute(consulta, parametros)

        return cursor.fetchall()

    finally:
        conexion.close()


def listar_espacios_historial():
    """Devuelve los nombres de espacios presentes en el historial."""

    conexion = conectar()

    try:
        cursor = conexion.execute(
            """
            SELECT DISTINCT espacio_nombre
            FROM historial_eventos
            ORDER BY espacio_nombre
            """
        )

        return [fila[0] for fila in cursor.fetchall()]

    finally:
        conexion.close()


def listar_pagos_historial(historial_evento_id):
    """Consulta los pagos asociados a un evento archivado."""

    conexion = conectar()

    try:
        cursor = conexion.execute(
            """
            SELECT
                pago_original_id,
                monto,
                metodo,
                fecha_pago
            FROM historial_pagos
            WHERE historial_evento_id = ?
            ORDER BY fecha_pago DESC, id DESC
            """,
            (historial_evento_id,),
        )

        return cursor.fetchall()

    finally:
        conexion.close()
        
def buscar_cliente_por_datos_historicos(nombre, telefono, correo):
    """
    Busca la ficha de cliente que corresponde a un registro archivado.

    Los registros archivados no guardan el ID del cliente, solo el
    nombre, telefono y correo que tenia en ese momento. Para no abrir
    una ficha equivocada, solo se devuelve un ID si:
      - el nombre coincide (sin importar mayusculas ni espacios extra),
      - el registro tiene telefono y/o correo, y todos los que tiene
        coinciden con la ficha, y
      - exactamente una ficha cumple lo anterior.
    En cualquier otro caso devuelve None. Nunca crea clientes.
    """

    def normalizar_texto(valor):
        return " ".join((valor or "").split()).casefold()

    def normalizar_telefono(valor):
        return "".join(c for c in (valor or "") if c.isdigit())

    nombre_buscado = normalizar_texto(nombre)
    telefono_buscado = normalizar_telefono(telefono)
    correo_buscado = normalizar_texto(correo)

    if not nombre_buscado:
        return None

    if not telefono_buscado and not correo_buscado:
        return None

    conexion = conectar()

    try:
        clientes = conexion.execute(
            "SELECT id, nombre, telefono, correo FROM clientes"
        ).fetchall()

    finally:
        conexion.close()

    coincidencias = []

    for cliente_id, nombre_c, telefono_c, correo_c in clientes:
        if normalizar_texto(nombre_c) != nombre_buscado:
            continue

        if (
            telefono_buscado
            and normalizar_telefono(telefono_c) != telefono_buscado
        ):
            continue

        if correo_buscado and normalizar_texto(correo_c) != correo_buscado:
            continue

        coincidencias.append(cliente_id)

    if len(coincidencias) == 1:
        return coincidencias[0]

    return None


# Reserva "con deuda anticipada": tiene confirmación anticipada, está
# confirmada y todavía le falta pagar. Estas reservas NO se archivan al
# cerrar un evento: se quedan hasta que paguen todo.
# (Se usa dentro de consultas donde reservas tiene el alias "r".)
FILTRO_NO_DEUDA_ANTICIPADA = """
    AND NOT (
        (
            (r.confirmacion_anticipada = 1 AND r.estado = 'confirmada')
            OR COALESCE((
                SELECT SUM(p2.monto)
                FROM pagos p2
                WHERE p2.reserva_id = r.id
            ), 0) > 0
        )
        AND COALESCE(r.estado, '') != 'cancelada'
        AND r.monto_total > COALESCE((
            SELECT SUM(p.monto)
            FROM pagos p
            WHERE p.reserva_id = r.id
        ), 0)
    )
"""


def contar_deudores_evento(espacio_id):
    """
    Cuenta las reservas con confirmación anticipada de este evento
    que todavía deben saldo.
    """

    conexion = conectar()

    try:
        return conexion.execute(
            """
            SELECT COUNT(*)
            FROM reservas r
            WHERE r.espacio_id = ?
              AND r.confirmacion_anticipada = 1
              AND r.estado = 'confirmada'
              AND r.monto_total > COALESCE((
                    SELECT SUM(p.monto)
                    FROM pagos p
                    WHERE p.reserva_id = r.id
              ), 0)
            """,
            (espacio_id,),
        ).fetchone()[0]

    finally:
        conexion.close()


def archivar_eventos_vencidos():
    """
    Archiva automáticamente las reservas de eventos cuya fecha
    ya pasó. Copia los datos y pagos antes de eliminar los
    registros operativos y desactiva el espacio vencido.
    """

    conexion = conectar()
    hoy = date.today().isoformat()

    try:
        espacios_vencidos = conexion.execute(
            """
            SELECT id, nombre, fecha_evento
            FROM espacios
            WHERE activo = 1
              AND fecha_evento IS NOT NULL
              AND TRIM(fecha_evento) != ''
              AND fecha_evento < ?
            """,
            (hoy,),
        ).fetchall()

        cantidad_archivada = 0

        for espacio_id, espacio_nombre, fecha_espacio in espacios_vencidos:
            reservas = conexion.execute(
                """
                SELECT
                    r.id,
                    r.codigo_reserva,
                    c.nombre,
                    c.telefono,
                    c.correo,
                    r.fecha_evento,
                    r.asistentes,
                    r.monto_total,
                    r.estado
                FROM reservas r
                INNER JOIN clientes c ON c.id = r.cliente_id
                WHERE r.espacio_id = ?
                """ + FILTRO_NO_DEUDA_ANTICIPADA + """
                ORDER BY r.id
                """,
                (espacio_id,),
            ).fetchall()

            for reserva in reservas:
                (
                    reserva_id,
                    codigo,
                    cliente_nombre,
                    cliente_telefono,
                    cliente_correo,
                    fecha_evento,
                    asistentes,
                    monto_total,
                    estado,
                ) = reserva

                pagos = conexion.execute(
                    """
                    SELECT id, monto, metodo, fecha_pago
                    FROM pagos
                    WHERE reserva_id = ?
                    ORDER BY fecha_pago, id
                    """,
                    (reserva_id,),
                ).fetchall()

                total_pagado = sum(pago[1] for pago in pagos)

                cursor = conexion.execute(
                    """
                    INSERT INTO historial_eventos (
                        codigo_reserva,
                        cliente_nombre,
                        cliente_telefono,
                        cliente_correo,
                        espacio_nombre,
                        fecha_evento,
                        asistentes,
                        monto_total,
                        total_pagado,
                        estado_original,
                        motivo
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        codigo,
                        cliente_nombre,
                        cliente_telefono,
                        cliente_correo,
                        espacio_nombre,
                        fecha_evento,
                        asistentes or 0,
                        monto_total,
                        total_pagado,
                        estado,
                        "Evento vencido archivado automáticamente",
                    ),
                )

                historial_evento_id = cursor.lastrowid

                for pago_id, monto, metodo, fecha_pago in pagos:
                    conexion.execute(
                        """
                        INSERT INTO historial_pagos (
                            historial_evento_id,
                            pago_original_id,
                            monto,
                            metodo,
                            fecha_pago
                        )
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            historial_evento_id,
                            pago_id,
                            monto,
                            metodo,
                            fecha_pago,
                        ),
                    )

                conexion.execute(
                    "DELETE FROM pagos WHERE reserva_id = ?",
                    (reserva_id,),
                )

                conexion.execute(
                    "DELETE FROM reservas WHERE id = ?",
                    (reserva_id,),
                )

                cantidad_archivada += 1

            # El espacio se conserva, pero deja de estar disponible.
            conexion.execute(
                "UPDATE espacios SET activo = 0 WHERE id = ?",
                (espacio_id,),
            )

        conexion.commit()
        return cantidad_archivada

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()


def limpiar_evento_manualmente(espacio_id):
    """
    Archiva todas las reservas y pagos de un evento,
    elimina los registros operativos y desactiva el espacio.
    Toda la operación se ejecuta en una sola transacción.
    """

    conexion = conectar()

    try:
        espacio = conexion.execute(
            """
            SELECT id, nombre, fecha_evento
            FROM espacios
            WHERE id = ?
            """,
            (espacio_id,),
        ).fetchone()

        if espacio is None:
            raise ValueError("No se encontró el evento seleccionado.")

        espacio_id, espacio_nombre, fecha_espacio = espacio

        reservas = conexion.execute(
            """
            SELECT
                r.id,
                r.codigo_reserva,
                c.nombre,
                c.telefono,
                c.correo,
                r.fecha_evento,
                r.asistentes,
                r.monto_total,
                r.estado
            FROM reservas r
            INNER JOIN clientes c ON c.id = r.cliente_id
            WHERE r.espacio_id = ?
            """ + FILTRO_NO_DEUDA_ANTICIPADA + """
            ORDER BY r.id
            """,
            (espacio_id,),
        ).fetchall()

        # Validar todos los códigos antes de modificar datos.
        for reserva in reservas:
            codigo = reserva[1]

            existente = conexion.execute(
                """
                SELECT id
                FROM historial_eventos
                WHERE codigo_reserva = ?
                LIMIT 1
                """,
                (codigo,),
            ).fetchone()

            if existente is not None:
                raise ValueError(
                    f"La reserva {codigo} ya aparece en el historial. "
                    "No se realizó ningún cambio para evitar duplicados."
                )

        
        cantidad_archivada = 0

        # Reservas con deuda anticipada: no se archivan.
        total_reservas = conexion.execute(
            "SELECT COUNT(*) FROM reservas WHERE espacio_id = ?",
            (espacio_id,),
        ).fetchone()[0]

        quedan_con_deuda = total_reservas - len(reservas)

        # Sin reservas de ningún tipo: eliminar el espacio por completo.
        if total_reservas == 0:
            conexion.execute(
                "DELETE FROM espacios WHERE id = ?",
                (espacio_id,),
            )
            conexion.commit()
            return 0

        # Solo hay reservas con deuda: no hay nada que archivar. El
        # evento se cierra (queda inactivo) pero no se elimina.
        if not reservas:
            conexion.execute(
                "UPDATE espacios SET activo = 0 WHERE id = ?",
                (espacio_id,),
            )
            conexion.commit()
            return 0

        # Archivar todas las reservas y sus pagos.
        for reserva in reservas:
            (
                reserva_id,
                codigo,
                cliente_nombre,
                cliente_telefono,
                cliente_correo,
                fecha_evento,
                asistentes,
                monto_total,
                estado,
            ) = reserva

            pagos = conexion.execute(
                """
                SELECT id, monto, metodo, fecha_pago
                FROM pagos
                WHERE reserva_id = ?
                ORDER BY fecha_pago, id
                """,
                (reserva_id,),
            ).fetchall()

            total_pagado = sum(pago[1] for pago in pagos)

            cursor = conexion.execute(
                """
                INSERT INTO historial_eventos (
                    codigo_reserva,
                    cliente_nombre,
                    cliente_telefono,
                    cliente_correo,
                    espacio_nombre,
                    fecha_evento,
                    asistentes,
                    monto_total,
                    total_pagado,
                    estado_original,
                    motivo
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    codigo,
                    cliente_nombre,
                    cliente_telefono,
                    cliente_correo,
                    espacio_nombre,
                    fecha_evento,
                    asistentes or 0,
                    monto_total,
                    total_pagado,
                    estado,
                    "Evento cerrado mediante limpieza manual",
                ),
            )

            historial_evento_id = cursor.lastrowid

            for pago_id, monto, metodo, fecha_pago in pagos:
                conexion.execute(
                    """
                    INSERT INTO historial_pagos (
                        historial_evento_id,
                        pago_original_id,
                        monto,
                        metodo,
                        fecha_pago
                    )
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        historial_evento_id,
                        pago_id,
                        monto,
                        metodo,
                        fecha_pago,
                    ),
                )

            conexion.execute(
                "DELETE FROM pagos WHERE reserva_id = ?",
                (reserva_id,),
            )

            conexion.execute(
                "DELETE FROM reservas WHERE id = ?",
                (reserva_id,),
            )

            cantidad_archivada += 1

        # Las reservas y pagos ya están en el historial.
        if quedan_con_deuda:
            # Quedan reservas con deuda: el evento se cierra pero no
            # se elimina, porque esas reservas lo necesitan.
            conexion.execute(
                "UPDATE espacios SET activo = 0 WHERE id = ?",
                (espacio_id,),
            )
        else:
            # Ahora se elimina el espacio operativo.
            conexion.execute(
                "DELETE FROM espacios WHERE id = ?",
                (espacio_id,),
            )

        conexion.commit()
        return cantidad_archivada


    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()




def archivar_anticipadas_saldadas():
    """
    Archiva las reservas con confirmación anticipada que quedaron en
    un evento ya cerrado (espacio inactivo) y que ya pagaron todo.

    Copia los datos y pagos al historial antes de eliminar los
    registros operativos. Es seguro ejecutarla cada vez que se abre la
    aplicación. Devuelve la cantidad de reservas archivadas.
    """

    conexion = conectar()

    try:
        reservas = conexion.execute(
            """
            SELECT
                r.id,
                r.codigo_reserva,
                c.nombre,
                c.telefono,
                c.correo,
                r.fecha_evento,
                r.asistentes,
                r.monto_total,
                r.estado,
                e.nombre
            FROM reservas r
            INNER JOIN clientes c ON c.id = r.cliente_id
            INNER JOIN espacios e ON e.id = r.espacio_id
            WHERE e.activo = 0
              AND r.estado = 'confirmada'
              AND r.monto_total <= COALESCE((
                    SELECT SUM(p.monto)
                    FROM pagos p
                    WHERE p.reserva_id = r.id
              ), 0)
            ORDER BY r.id
            """
        ).fetchall()

        cantidad_archivada = 0

        for reserva in reservas:
            (
                reserva_id,
                codigo,
                cliente_nombre,
                cliente_telefono,
                cliente_correo,
                fecha_evento,
                asistentes,
                monto_total,
                estado,
                espacio_nombre,
            ) = reserva

            # Nunca duplicar una reserva que ya está en el historial.
            existente = conexion.execute(
                """
                SELECT id
                FROM historial_eventos
                WHERE codigo_reserva = ?
                LIMIT 1
                """,
                (codigo,),
            ).fetchone()

            if existente is not None:
                continue

            pagos = conexion.execute(
                """
                SELECT id, monto, metodo, fecha_pago
                FROM pagos
                WHERE reserva_id = ?
                ORDER BY fecha_pago, id
                """,
                (reserva_id,),
            ).fetchall()

            total_pagado = sum(pago[1] for pago in pagos)

            cursor = conexion.execute(
                """
                INSERT INTO historial_eventos (
                    codigo_reserva,
                    cliente_nombre,
                    cliente_telefono,
                    cliente_correo,
                    espacio_nombre,
                    fecha_evento,
                    asistentes,
                    monto_total,
                    total_pagado,
                    estado_original,
                    motivo
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    codigo,
                    cliente_nombre,
                    cliente_telefono,
                    cliente_correo,
                    espacio_nombre,
                    fecha_evento,
                    asistentes or 0,
                    monto_total,
                    total_pagado,
                    estado,
                    "Confirmación anticipada pagada después del cierre "
                    "del evento",
                ),
            )

            historial_evento_id = cursor.lastrowid

            for pago_id, monto, metodo, fecha_pago in pagos:
                conexion.execute(
                    """
                    INSERT INTO historial_pagos (
                        historial_evento_id,
                        pago_original_id,
                        monto,
                        metodo,
                        fecha_pago
                    )
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        historial_evento_id,
                        pago_id,
                        monto,
                        metodo,
                        fecha_pago,
                    ),
                )

            conexion.execute(
                "DELETE FROM pagos WHERE reserva_id = ?",
                (reserva_id,),
            )

            conexion.execute(
                "DELETE FROM reservas WHERE id = ?",
                (reserva_id,),
            )

            cantidad_archivada += 1

        conexion.commit()
        return cantidad_archivada

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()


# --------------------------------------------------
# VERIFICAR RESERVAS EL DÍA DEL EVENTO
# --------------------------------------------------

def listar_reservas_para_verificar(espacio_id=None):
    """
    Lista las reservas con el código completo y los datos del titular,
    para verificarlas el día del evento. Si se indica espacio_id, solo
    trae las de ese espacio. Ordenadas por nombre del cliente.

    Cada fila: id, código, cliente, correo, espacio, asistentes,
    total, pagado, estado, ingreso_verificado (0 o 1).
    """

    conexion = conectar()

    try:
        consulta = """
            SELECT
                r.id,
                r.codigo_reserva,
                c.nombre,
                c.correo,
                e.nombre,
                r.asistentes,
                r.monto_total,
                COALESCE((
                    SELECT SUM(p.monto)
                    FROM pagos p
                    WHERE p.reserva_id = r.id
                ), 0) AS total_pagado,
                r.estado,
                r.ingreso_verificado
            FROM reservas r
            INNER JOIN clientes c ON c.id = r.cliente_id
            INNER JOIN espacios e ON e.id = r.espacio_id
        """

        parametros = []

        if espacio_id is not None:
            consulta += " WHERE r.espacio_id = ?"
            parametros.append(espacio_id)

        consulta += " ORDER BY c.nombre COLLATE NOCASE, r.id"

        return conexion.execute(consulta, parametros).fetchall()

    finally:
        conexion.close()


def marcar_ingreso_reserva(reserva_id, ingreso):
    """
    Marca (True) o desmarca (False) que la reserva ya fue comprobada
    y sus personas están dentro del evento.
    """

    conexion = conectar()

    try:
        conexion.execute(
            """
            UPDATE reservas
            SET ingreso_verificado = ?
            WHERE id = ?
            """,
            (1 if ingreso else 0, reserva_id),
        )
        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()


if __name__ == "__main__":
    inicializar_base_datos()

