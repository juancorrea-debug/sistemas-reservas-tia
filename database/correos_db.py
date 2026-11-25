"""
Etapa 1 del envío de correos: tablas nuevas en la base de datos.

Este archivo SOLO agrega tablas nuevas. No modifica ni borra
clientes, espacios, reservas, pagos ni el historial existente.
"""

import sqlite3
from datetime import datetime

from database.database import conectar, DATABASE_DIR, DATABASE_FILE


# Carpeta donde se guardan los respaldos de la base de datos.
CARPETA_RESPALDOS = DATABASE_DIR / "respaldos"

# Tablas que crea esta etapa.
TABLAS_CORREO = (
    "configuracion_correo",
    "plantillas_correo",
    "envios_correo",
)


def _tablas_existentes(conexion):
    """Devuelve los nombres de las tablas que ya existen."""

    filas = conexion.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()

    return {fila[0] for fila in filas}


def crear_respaldo(motivo):
    """
    Copia reservas.db a la carpeta database\\respaldos.

    Usa la función de respaldo propia de SQLite, que genera una
    copia consistente aunque la base esté abierta.
    Devuelve la ruta del respaldo creado.
    """

    CARPETA_RESPALDOS.mkdir(parents=True, exist_ok=True)

    marca = datetime.now().strftime("%Y%m%d_%H%M%S")
    destino = CARPETA_RESPALDOS / f"reservas_{marca}_{motivo}.db"

    origen = sqlite3.connect(DATABASE_FILE)
    copia = sqlite3.connect(destino)

    try:
        origen.backup(copia)
    finally:
        copia.close()
        origen.close()

    return destino


def inicializar_tablas_correos():
    """
    Crea las tablas de correo si todavía no existen.

    - Si ya existen todas, no hace nada (no crea respaldos extra).
    - Si falta alguna, primero hace un respaldo y después las crea.
    - Es seguro ejecutarla cada vez que se abre la aplicación.
    """

    conexion = conectar()

    try:
        existentes = _tablas_existentes(conexion)
    finally:
        conexion.close()

    if all(tabla in existentes for tabla in TABLAS_CORREO):
        return None

    # Respaldo ANTES de cambiar la estructura.
    ruta_respaldo = crear_respaldo("antes_correos")

    conexion = conectar()

    try:
        conexion.executescript("""
            -- Datos del remitente. Solo puede existir UNA fila (id = 1).
            -- La contraseña NO se guarda aquí: irá en el almacén
            -- de credenciales de Windows (etapa 2).
            CREATE TABLE IF NOT EXISTS configuracion_correo (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                correo_remitente TEXT NOT NULL DEFAULT '',
                nombre_remitente TEXT NOT NULL DEFAULT '',
                servidor_smtp TEXT NOT NULL DEFAULT 'smtp.gmail.com',
                puerto INTEGER NOT NULL DEFAULT 587,
                seguridad TEXT NOT NULL DEFAULT 'STARTTLS'
                    CHECK (seguridad IN ('STARTTLS', 'SSL')),
                actualizado_en TEXT DEFAULT CURRENT_TIMESTAMP
            );

            -- Textos editables de cada tipo de mensaje.
            CREATE TABLE IF NOT EXISTS plantillas_correo (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tipo TEXT NOT NULL UNIQUE,
                asunto TEXT NOT NULL,
                mensaje TEXT NOT NULL,
                despedida TEXT NOT NULL DEFAULT '',
                firma TEXT NOT NULL DEFAULT '',
                actualizado_en TEXT DEFAULT CURRENT_TIMESTAMP
            );

            -- Registro de cada intento de envío.
            -- Sin clave foránea a reservas a propósito: la aplicación
            -- borra reservas al archivar eventos, y el historial de
            -- correos debe conservarse igualmente.
            CREATE TABLE IF NOT EXISTS envios_correo (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reserva_id INTEGER,
                codigo_reserva TEXT NOT NULL,
                cliente_nombre TEXT NOT NULL DEFAULT '',
                destinatario TEXT NOT NULL DEFAULT '',
                tipo TEXT NOT NULL,
                automatico INTEGER NOT NULL DEFAULT 0
                    CHECK (automatico IN (0, 1)),
                estado TEXT NOT NULL DEFAULT 'pendiente'
                    CHECK (estado IN ('pendiente', 'enviado', 'fallido')),
                error TEXT,
                creado_en TEXT DEFAULT CURRENT_TIMESTAMP,
                actualizado_en TEXT DEFAULT CURRENT_TIMESTAMP
            );

            -- Candado contra duplicados: solo puede existir UN envío
            -- automático por reserva y tipo de mensaje.
            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_envio_automatico_unico
            ON envios_correo (codigo_reserva, tipo)
            WHERE automatico = 1;
        """)

        # Fila inicial de configuración (vacía, para completar luego).
        conexion.execute(
            "INSERT OR IGNORE INTO configuracion_correo (id) VALUES (1)"
        )

        # Plantilla inicial de la confirmación de pago total.
        conexion.execute(
            """
            INSERT OR IGNORE INTO plantillas_correo
                (tipo, asunto, mensaje, despedida, firma)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                "confirmacion_pago_total",
                "Reserva confirmada {codigo_reserva}",
                "Hola {nombre_cliente},\n\n"
                "Recibimos el pago total de tu reserva y quedó "
                "confirmada.\n\n"
                "Código de reserva: {codigo_reserva}\n"
                "Espacio: {espacio}\n"
                "Fecha del evento: {fecha_evento}\n"
                "Monto total: {monto_total}\n"
                "Total pagado: {total_pagado}\n"
                "Saldo pendiente: {saldo}",
                "¡Gracias por confiar en nosotros!",
                "Equipo de reservas",
            ),
        )

        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()

    return ruta_respaldo


# --------------------------------------------------
# PLANTILLA DE LA CONFIRMACIÓN ANTICIPADA
# --------------------------------------------------

TIPO_ANTICIPADA = "confirmacion_anticipada"

PLANTILLA_ANTICIPADA_INICIAL = {
    "asunto": "Reserva confirmada {codigo_reserva}",
    "mensaje": (
        "Hola {nombre_cliente},\n\n"
        "Tu reserva quedó confirmada con confirmación anticipada. "
        "Todavía queda un saldo pendiente por pagar.\n\n"
        "Código de reserva: {codigo_reserva}\n"
        "Espacio: {espacio}\n"
        "Fecha del evento: {fecha_evento}\n"
        "Monto total: {monto_total}\n"
        "Total pagado: {total_pagado}\n"
        "Saldo pendiente: {saldo}"
    ),
    "despedida": (
        "Si tienes dudas sobre el pago del saldo pendiente, "
        "escríbenos. ¡Gracias por confiar en nosotros!"
    ),
    "firma": "Equipo de reservas",
}


def asegurar_plantilla_anticipada():
    """
    Crea la plantilla del correo de confirmación anticipada si
    todavía no existe.

    - Si ya existe, no hace nada.
    - Si falta y la base ya tiene reservas, primero hace un respaldo.
    - Es seguro ejecutarla cada vez que se abre la aplicación.
    - Nunca modifica una plantilla existente.
    """

    conexion = conectar()

    try:
        existe = conexion.execute(
            "SELECT 1 FROM plantillas_correo WHERE tipo = ?",
            (TIPO_ANTICIPADA,),
        ).fetchone()

        hay_reservas = conexion.execute(
            "SELECT COUNT(*) FROM reservas"
        ).fetchone()[0]

    finally:
        conexion.close()

    if existe:
        return None

    ruta_respaldo = None

    if hay_reservas:
        ruta_respaldo = crear_respaldo("antes_plantilla_anticipada")

    conexion = conectar()

    try:
        conexion.execute(
            """
            INSERT OR IGNORE INTO plantillas_correo
                (tipo, asunto, mensaje, despedida, firma)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                TIPO_ANTICIPADA,
                PLANTILLA_ANTICIPADA_INICIAL["asunto"],
                PLANTILLA_ANTICIPADA_INICIAL["mensaje"],
                PLANTILLA_ANTICIPADA_INICIAL["despedida"],
                PLANTILLA_ANTICIPADA_INICIAL["firma"],
            ),
        )
        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()

    return ruta_respaldo


# --------------------------------------------------
# PLANTILLA DEL CORREO DE ABONO (50 %)
# --------------------------------------------------

TIPO_ABONO = "abono_reserva"

PLANTILLA_ABONO_INICIAL = {
    "asunto": "Recibimos tu abono: tu reserva está tomada",
    "mensaje": (
        "Hola {nombre_cliente},\n\n"
        "Recibimos tu abono y tu reserva ya está tomada. Todavía no "
        "te enviamos el código de reserva: lo recibirás cuando "
        "completes el pago total.\n\n"
        "Espacio: {espacio}\n"
        "Fecha del evento: {fecha_evento}\n"
        "Monto total: {monto_total}\n"
        "Total pagado: {total_pagado}\n"
        "Saldo pendiente: {saldo}"
    ),
    "despedida": (
        "Si tienes dudas sobre el pago del saldo, escríbenos. "
        "¡Gracias por confiar en nosotros!"
    ),
    "firma": "Equipo de reservas",
}


def asegurar_plantilla_abono():
    """
    Crea la plantilla del correo de abono si todavía no existe.

    - Si ya existe, no hace nada.
    - Si falta y la base ya tiene reservas, primero hace un respaldo.
    - Es seguro ejecutarla cada vez que se abre la aplicación.
    - Nunca modifica una plantilla existente.
    """

    conexion = conectar()

    try:
        existe = conexion.execute(
            "SELECT 1 FROM plantillas_correo WHERE tipo = ?",
            (TIPO_ABONO,),
        ).fetchone()

        hay_reservas = conexion.execute(
            "SELECT COUNT(*) FROM reservas"
        ).fetchone()[0]

    finally:
        conexion.close()

    if existe:
        return None

    ruta_respaldo = None

    if hay_reservas:
        ruta_respaldo = crear_respaldo("antes_plantilla_abono")

    conexion = conectar()

    try:
        conexion.execute(
            """
            INSERT OR IGNORE INTO plantillas_correo
                (tipo, asunto, mensaje, despedida, firma)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                TIPO_ABONO,
                PLANTILLA_ABONO_INICIAL["asunto"],
                PLANTILLA_ABONO_INICIAL["mensaje"],
                PLANTILLA_ABONO_INICIAL["despedida"],
                PLANTILLA_ABONO_INICIAL["firma"],
            ),
        )
        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()

    return ruta_respaldo


# --------------------------------------------------
# PLANTILLAS DE LOS RECORDATORIOS (1 día antes del evento)
# --------------------------------------------------

TIPO_RECORDATORIO_EVENTO = "recordatorio_evento"

PLANTILLA_RECORDATORIO_EVENTO_INICIAL = {
    "asunto": "Recordatorio de tu evento ({codigo_reserva})",
    "mensaje": (
        "Hola {nombre_cliente},\n\n"
        "Te recordamos los datos de tu próximo evento.\n\n"
        "Código de reserva: {codigo_reserva}\n"
        "Espacio: {espacio}\n"
        "Fecha del evento: {fecha_evento}"
    ),
    "despedida": "¡Te esperamos!",
    "firma": "Equipo de reservas",
}

TIPO_RECORDATORIO_PAGO = "recordatorio_pago"

PLANTILLA_RECORDATORIO_PAGO_INICIAL = {
    "asunto": "Recordatorio: tienes un saldo pendiente por pagar",
    "mensaje": (
        "Hola {nombre_cliente},\n\n"
        "Te recordamos que todavía tienes un saldo pendiente por "
        "pagar para tu evento. Cuando completes el pago, te "
        "enviaremos tu código de reserva.\n\n"
        "Espacio: {espacio}\n"
        "Fecha del evento: {fecha_evento}\n"
        "Monto total: {monto_total}\n"
        "Total pagado: {total_pagado}\n"
        "Saldo pendiente: {saldo}"
    ),
    "despedida": (
        "Si ya realizaste el pago o tienes dudas, escríbenos. "
        "¡Gracias por confiar en nosotros!"
    ),
    "firma": "Equipo de reservas",
}

_PLANTILLAS_RECORDATORIOS = (
    (TIPO_RECORDATORIO_EVENTO, PLANTILLA_RECORDATORIO_EVENTO_INICIAL),
    (TIPO_RECORDATORIO_PAGO, PLANTILLA_RECORDATORIO_PAGO_INICIAL),
)


def asegurar_plantillas_recordatorios():
    """
    Crea las plantillas de los dos recordatorios si todavía no existen.

    - Si ya existen las dos, no hace nada.
    - Si falta alguna y la base ya tiene reservas, primero hace un
      respaldo.
    - Es seguro ejecutarla cada vez que se abre la aplicación.
    - Nunca modifica una plantilla existente.
    """

    conexion = conectar()

    try:
        existentes = {
            fila[0]
            for fila in conexion.execute(
                "SELECT tipo FROM plantillas_correo"
            ).fetchall()
        }

        hay_reservas = conexion.execute(
            "SELECT COUNT(*) FROM reservas"
        ).fetchone()[0]

    finally:
        conexion.close()

    faltantes = [
        (tipo, plantilla)
        for tipo, plantilla in _PLANTILLAS_RECORDATORIOS
        if tipo not in existentes
    ]

    if not faltantes:
        _actualizar_pago_sin_editar()
        _actualizar_recordatorios_sin_editar()
        return None

    ruta_respaldo = None

    if hay_reservas:
        ruta_respaldo = crear_respaldo("antes_plantillas_recordatorios")

    conexion = conectar()

    try:
        for tipo, plantilla in faltantes:
            conexion.execute(
                """
                INSERT OR IGNORE INTO plantillas_correo
                    (tipo, asunto, mensaje, despedida, firma)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    tipo,
                    plantilla["asunto"],
                    plantilla["mensaje"],
                    plantilla["despedida"],
                    plantilla["firma"],
                ),
            )

        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()

    return ruta_respaldo


# --------------------------------------------------
# MEJORA DEL TEXTO DEL RECORDATORIO DE SALDO PENDIENTE
# --------------------------------------------------

# Texto con el que la etapa 1 creó este mensaje.
_PAGO_VERSION_ETAPA1 = {
    "asunto": "Recordatorio: tienes un saldo pendiente por pagar",
    "mensaje": (
        "Hola {nombre_cliente},\n\n"
        "Te recordamos que tu evento es mañana y todavía tienes un "
        "saldo pendiente por pagar.\n\n"
        "Espacio: {espacio}\n"
        "Fecha del evento: {fecha_evento}\n"
        "Monto total: {monto_total}\n"
        "Total pagado: {total_pagado}\n"
        "Saldo pendiente: {saldo}"
    ),
    "despedida": (
        "Si ya realizaste el pago o tienes dudas, escríbenos. "
        "¡Gracias por confiar en nosotros!"
    ),
    "firma": "Equipo de reservas",
}


def _actualizar_pago_sin_editar():
    """
    Cambia el texto del recordatorio de saldo pendiente por la versión
    nueva (que avisa que al completar el pago llega el código), pero
    SOLO si el mensaje guardado sigue idéntico al original de la etapa 1.
    Si alguien ya lo editó en la pantalla Correo, no se toca.
    """

    campos = ("asunto", "mensaje", "despedida", "firma")

    conexion = conectar()

    try:
        fila = conexion.execute(
            """
            SELECT asunto, mensaje, despedida, firma
            FROM plantillas_correo
            WHERE tipo = ?
            """,
            (TIPO_RECORDATORIO_PAGO,),
        ).fetchone()

    finally:
        conexion.close()

    if fila is None:
        return None

    if tuple(fila) != tuple(_PAGO_VERSION_ETAPA1[c] for c in campos):
        return None

    ruta_respaldo = crear_respaldo("antes_actualizar_recordatorio_pago")

    conexion = conectar()

    try:
        conexion.execute(
            """
            UPDATE plantillas_correo
            SET mensaje = ?,
                actualizado_en = CURRENT_TIMESTAMP
            WHERE tipo = ?
              AND mensaje = ?
            """,
            (
                PLANTILLA_RECORDATORIO_PAGO_INICIAL["mensaje"],
                TIPO_RECORDATORIO_PAGO,
                _PAGO_VERSION_ETAPA1["mensaje"],
            ),
        )
        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()

    return ruta_respaldo


# --------------------------------------------------
# PLANTILLA DEL CORREO DE DEUDA SALDADA
# --------------------------------------------------

TIPO_DEUDA_SALDADA = "deuda_saldada"

PLANTILLA_DEUDA_SALDADA_INICIAL = {
    "asunto": "Gracias por pagar tu saldo pendiente",
    "mensaje": (
        "Hola {nombre_cliente},\n\n"
        "Gracias por pagar el saldo que tenías pendiente. Tu pago "
        "quedó completado.\n\n"
        "Código de reserva: {codigo_reserva}\n"
        "Espacio: {espacio}\n"
        "Fecha del evento: {fecha_evento}\n"
        "Monto total: {monto_total}\n"
        "Total pagado: {total_pagado}\n"
        "Saldo pendiente: {saldo}"
    ),
    "despedida": "¡Gracias por confiar en nosotros!",
    "firma": "Equipo de reservas",
}


def asegurar_plantilla_deuda_saldada():
    """
    Crea la plantilla del correo de deuda saldada si todavía no existe.

    - Si ya existe, no hace nada.
    - Si falta y la base ya tiene reservas, primero hace un respaldo.
    - Es seguro ejecutarla cada vez que se abre la aplicación.
    - Nunca modifica una plantilla existente.
    """

    conexion = conectar()

    try:
        existe = conexion.execute(
            "SELECT 1 FROM plantillas_correo WHERE tipo = ?",
            (TIPO_DEUDA_SALDADA,),
        ).fetchone()

        hay_reservas = conexion.execute(
            "SELECT COUNT(*) FROM reservas"
        ).fetchone()[0]

    finally:
        conexion.close()

    if existe:
        return None

    ruta_respaldo = None

    if hay_reservas:
        ruta_respaldo = crear_respaldo("antes_plantilla_deuda_saldada")

    conexion = conectar()

    try:
        conexion.execute(
            """
            INSERT OR IGNORE INTO plantillas_correo
                (tipo, asunto, mensaje, despedida, firma)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                TIPO_DEUDA_SALDADA,
                PLANTILLA_DEUDA_SALDADA_INICIAL["asunto"],
                PLANTILLA_DEUDA_SALDADA_INICIAL["mensaje"],
                PLANTILLA_DEUDA_SALDADA_INICIAL["despedida"],
                PLANTILLA_DEUDA_SALDADA_INICIAL["firma"],
            ),
        )
        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()

    return ruta_respaldo


# --------------------------------------------------
# TEXTOS DE LOS RECORDATORIOS SIN "MAÑANA"
# --------------------------------------------------

# Versión anterior de los dos recordatorios (decían "mañana").
_EVENTO_VERSION_MANANA = {
    "asunto": "Recordatorio: tu evento es mañana ({codigo_reserva})",
    "mensaje": (
        "Hola {nombre_cliente},\n\n"
        "Te recordamos que tu evento es mañana.\n\n"
        "Código de reserva: {codigo_reserva}\n"
        "Espacio: {espacio}\n"
        "Fecha del evento: {fecha_evento}"
    ),
    "despedida": "¡Te esperamos!",
    "firma": "Equipo de reservas",
}

_PAGO_VERSION_MANANA = {
    "asunto": "Recordatorio: tienes un saldo pendiente por pagar",
    "mensaje": (
        "Hola {nombre_cliente},\n\n"
        "Te recordamos que tu evento es mañana y todavía tienes un "
        "saldo pendiente por pagar. Cuando completes el pago, te "
        "enviaremos tu código de reserva.\n\n"
        "Espacio: {espacio}\n"
        "Fecha del evento: {fecha_evento}\n"
        "Monto total: {monto_total}\n"
        "Total pagado: {total_pagado}\n"
        "Saldo pendiente: {saldo}"
    ),
    "despedida": (
        "Si ya realizaste el pago o tienes dudas, escríbenos. "
        "¡Gracias por confiar en nosotros!"
    ),
    "firma": "Equipo de reservas",
}


def _actualizar_recordatorios_sin_editar():
    """
    Cambia el texto de los dos recordatorios por la versión nueva (que
    ya no dice "mañana"), pero SOLO si el mensaje guardado sigue
    idéntico al anterior. Si alguien lo editó en la pantalla Correo,
    no se toca.

    Es seguro ejecutarla cada vez que se abre la aplicación.
    """

    campos = ("asunto", "mensaje", "despedida", "firma")

    cambios = (
        (
            TIPO_RECORDATORIO_EVENTO,
            _EVENTO_VERSION_MANANA,
            PLANTILLA_RECORDATORIO_EVENTO_INICIAL,
        ),
        (
            TIPO_RECORDATORIO_PAGO,
            _PAGO_VERSION_MANANA,
            PLANTILLA_RECORDATORIO_PAGO_INICIAL,
        ),
    )

    conexion = conectar()

    try:
        pendientes = []

        for tipo, anterior, nueva in cambios:
            fila = conexion.execute(
                """
                SELECT asunto, mensaje, despedida, firma
                FROM plantillas_correo
                WHERE tipo = ?
                """,
                (tipo,),
            ).fetchone()

            if fila is None:
                continue

            if tuple(fila) != tuple(anterior[c] for c in campos):
                continue

            pendientes.append((tipo, anterior, nueva))

    finally:
        conexion.close()

    if not pendientes:
        return None

    ruta_respaldo = crear_respaldo("antes_recordatorios_sin_manana")

    conexion = conectar()

    try:
        for tipo, anterior, nueva in pendientes:
            conexion.execute(
                """
                UPDATE plantillas_correo
                SET asunto = ?,
                    mensaje = ?,
                    actualizado_en = CURRENT_TIMESTAMP
                WHERE tipo = ?
                  AND asunto = ?
                  AND mensaje = ?
                """,
                (
                    nueva["asunto"],
                    nueva["mensaje"],
                    tipo,
                    anterior["asunto"],
                    anterior["mensaje"],
                ),
            )

        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()

    return ruta_respaldo
