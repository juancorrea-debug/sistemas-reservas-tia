"""
Etapa 3 del envío de correos: armar el mensaje y enviarlo por SMTP.

Este módulo NO toca la interfaz gráfica ni cambia reservas o pagos:
solo lee datos, reemplaza variables y envía. La interfaz y el envío
automático al pagar llegarán en etapas siguientes.
"""

import re
import smtplib
import socket
import sqlite3
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr

from database.correos_dominio import revisar_correo
from database.correos_db import (
    PLANTILLA_ABONO_INICIAL,
    PLANTILLA_ANTICIPADA_INICIAL,
    PLANTILLA_DEUDA_SALDADA_INICIAL,
    PLANTILLA_RECORDATORIO_EVENTO_INICIAL,
    PLANTILLA_RECORDATORIO_PAGO_INICIAL,
    TIPO_ABONO,
    TIPO_ANTICIPADA,
    TIPO_DEUDA_SALDADA,
    TIPO_RECORDATORIO_EVENTO,
    TIPO_RECORDATORIO_PAGO,
)
from database.database import conectar
from database.correos_config import (
    ErrorAlmacenContrasena,
    correo_valido,
    obtener_configuracion_correo,
    obtener_contrasena,
)


TIPO_CONFIRMACION = "confirmacion_pago_total"

# Segundos máximos de espera al conectar o hablar con el servidor.
TIEMPO_ESPERA = 20

# Variables que se pueden escribir entre llaves en el asunto y el mensaje.
VARIABLES_VALIDAS = (
    "nombre_cliente",
    "codigo_reserva",
    "fecha_evento",
    "espacio",
    "monto_total",
    "total_pagado",
    "saldo",
)

# Datos inventados para la vista previa y el correo de prueba.
VARIABLES_EJEMPLO = {
    "nombre_cliente": "María Pérez",
    "codigo_reserva": "RES-20261231-ABC123",
    "fecha_evento": "31/12/2026",
    "espacio": "Salón Principal",
    "monto_total": "$150.000",
    "total_pagado": "$150.000",
    "saldo": "$0",
}

# Ejemplo para el mensaje de confirmación anticipada: todavía hay saldo.
VARIABLES_EJEMPLO_ANTICIPADA = {
    "nombre_cliente": "María Pérez",
    "codigo_reserva": "RES-20261231-ABC123",
    "fecha_evento": "31/12/2026",
    "espacio": "Salón Principal",
    "monto_total": "$150.000",
    "total_pagado": "$50.000",
    "saldo": "$100.000",
}


# Ejemplo para el mensaje de abono: ya pagó la mitad, queda el resto.
VARIABLES_EJEMPLO_ABONO = {
    "nombre_cliente": "María Pérez",
    "codigo_reserva": "RES-20261231-ABC123",
    "fecha_evento": "31/12/2026",
    "espacio": "Salón Principal",
    "monto_total": "$150.000",
    "total_pagado": "$75.000",
    "saldo": "$75.000",
}


# Ejemplo para el recordatorio del evento (reserva ya pagada).
VARIABLES_EJEMPLO_RECORDATORIO_EVENTO = {
    "nombre_cliente": "María Pérez",
    "codigo_reserva": "RES-20261231-ABC123",
    "fecha_evento": "31/12/2026",
    "espacio": "Salón Principal",
    "monto_total": "$150.000",
    "total_pagado": "$150.000",
    "saldo": "$0",
}


# Ejemplo para el recordatorio de pago pendiente: queda saldo.
VARIABLES_EJEMPLO_RECORDATORIO_PAGO = {
    "nombre_cliente": "María Pérez",
    "codigo_reserva": "RES-20261231-ABC123",
    "fecha_evento": "31/12/2026",
    "espacio": "Salón Principal",
    "monto_total": "$150.000",
    "total_pagado": "$75.000",
    "saldo": "$75.000",
}


# Ejemplo para el correo de deuda saldada: ya no queda saldo.
VARIABLES_EJEMPLO_DEUDA_SALDADA = {
    "nombre_cliente": "María Pérez",
    "codigo_reserva": "RES-20261231-ABC123",
    "fecha_evento": "31/12/2026",
    "espacio": "Salón Principal",
    "monto_total": "$150.000",
    "total_pagado": "$150.000",
    "saldo": "$0",
}


def variables_ejemplo(tipo=TIPO_CONFIRMACION):
    """Datos inventados para la vista previa del mensaje de ese tipo."""

    if tipo == TIPO_RECORDATORIO_EVENTO:
        return dict(VARIABLES_EJEMPLO_RECORDATORIO_EVENTO)

    if tipo == TIPO_RECORDATORIO_PAGO:
        return dict(VARIABLES_EJEMPLO_RECORDATORIO_PAGO)

    if tipo == TIPO_ABONO:
        return dict(VARIABLES_EJEMPLO_ABONO)

    if tipo == TIPO_ANTICIPADA:
        return dict(VARIABLES_EJEMPLO_ANTICIPADA)

    if tipo == TIPO_DEUDA_SALDADA:
        return dict(VARIABLES_EJEMPLO_DEUDA_SALDADA)

    return dict(VARIABLES_EJEMPLO)

# Busca textos con forma {algo}, sin llaves dentro.
PATRON_VARIABLE = re.compile(r"\{([^{}]*)\}")


class ErrorEnvioCorreo(Exception):
    """Error al preparar o enviar un correo, con mensaje claro."""


# --------------------------------------------------
# FORMATO
# --------------------------------------------------


def formatear_pesos(monto):
    """150000 -> $150.000 (igual que en el resto de la aplicación)."""
    return f"${int(monto):,}".replace(",", ".")


def formatear_fecha(fecha_texto):
    """'2026-12-31' -> '31/12/2026'. Si no se entiende, la deja igual."""
    try:
        return datetime.strptime(fecha_texto, "%Y-%m-%d").strftime(
            "%d/%m/%Y"
        )
    except (TypeError, ValueError):
        return fecha_texto or ""


# --------------------------------------------------
# DATOS DE LA RESERVA Y PLANTILLA
# --------------------------------------------------


def obtener_datos_reserva(reserva_id):
    """
    Lee de la base de datos todo lo necesario de una reserva.

    Devuelve un diccionario con:
      - datos numéricos y de estado (para las verificaciones previas
        al envío automático, etapa 6),
      - 'variables': los textos ya formateados para el mensaje.
    """

    conexion = conectar()

    try:
        fila = conexion.execute(
            """
            SELECT r.id, r.codigo_reserva, r.fecha_evento,
                   r.monto_total, r.estado,
                   c.nombre, c.correo,
                   e.nombre,
                   (SELECT COALESCE(SUM(p.monto), 0)
                    FROM pagos p
                    WHERE p.reserva_id = r.id),
                   r.confirmacion_anticipada
            FROM reservas r
            JOIN clientes c ON c.id = r.cliente_id
            JOIN espacios e ON e.id = r.espacio_id
            WHERE r.id = ?
            """,
            (reserva_id,),
        ).fetchone()

    finally:
        conexion.close()

    if fila is None:
        raise ValueError("La reserva no existe.")

    (
        id_reserva, codigo, fecha_evento, monto_total, estado,
        cliente_nombre, cliente_correo, espacio_nombre, total_pagado,
        anticipada,
    ) = fila

    saldo = monto_total - total_pagado

    return {
        "reserva_id": id_reserva,
        "codigo_reserva": codigo,
        "estado": estado,
        "correo_cliente": (cliente_correo or "").strip(),
        "cliente_nombre": cliente_nombre,
        "monto_total": monto_total,
        "total_pagado": total_pagado,
        "saldo": saldo,
        "anticipada": bool(anticipada),
        "variables": {
            "nombre_cliente": cliente_nombre,
            "codigo_reserva": codigo or "",
            "fecha_evento": formatear_fecha(fecha_evento),
            "espacio": espacio_nombre,
            "monto_total": formatear_pesos(monto_total),
            "total_pagado": formatear_pesos(total_pagado),
            "saldo": formatear_pesos(saldo),
        },
    }


def obtener_plantilla(tipo=TIPO_CONFIRMACION):
    """Lee el asunto, mensaje, despedida y firma guardados."""

    conexion = conectar()

    try:
        fila = conexion.execute(
            """
            SELECT asunto, mensaje, despedida, firma
            FROM plantillas_correo
            WHERE tipo = ?
            """,
            (tipo,),
        ).fetchone()

    finally:
        conexion.close()

    if fila is None:
        raise ValueError(
            "No existe la plantilla de correo. Cierra y abre la "
            "aplicación para que se cree."
        )

    return {
        "asunto": fila[0],
        "mensaje": fila[1],
        "despedida": fila[2],
        "firma": fila[3],
    }


# Texto con el que se crea el mensaje (sirve para "restaurar").
PLANTILLA_ORIGINAL = {
    "asunto": "Reserva confirmada {codigo_reserva}",
    "mensaje": (
        "Hola {nombre_cliente},\n\n"
        "Recibimos el pago total de tu reserva y quedó confirmada.\n\n"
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


def plantilla_original(tipo=TIPO_CONFIRMACION):
    """Texto con el que se crea el mensaje de ese tipo (restaurar)."""

    if tipo == TIPO_RECORDATORIO_EVENTO:
        return dict(PLANTILLA_RECORDATORIO_EVENTO_INICIAL)

    if tipo == TIPO_RECORDATORIO_PAGO:
        return dict(PLANTILLA_RECORDATORIO_PAGO_INICIAL)

    if tipo == TIPO_ABONO:
        return dict(PLANTILLA_ABONO_INICIAL)

    if tipo == TIPO_ANTICIPADA:
        return dict(PLANTILLA_ANTICIPADA_INICIAL)

    if tipo == TIPO_DEUDA_SALDADA:
        return dict(PLANTILLA_DEUDA_SALDADA_INICIAL)

    return dict(PLANTILLA_ORIGINAL)


def guardar_plantilla(
    asunto, mensaje, despedida, firma, tipo=TIPO_CONFIRMACION
):
    """
    Valida y guarda el mensaje. No guarda si hay variables mal
    escritas, para que nunca se envíe un correo con {llaves} rotas.
    """

    asunto = " ".join((asunto or "").split())
    mensaje = (mensaje or "").replace("\r\n", "\n").strip()
    despedida = (despedida or "").replace("\r\n", "\n").strip()
    firma = (firma or "").replace("\r\n", "\n").strip()

    if not asunto:
        raise ValueError("El asunto no puede estar vacío.")

    if not mensaje:
        raise ValueError("El mensaje principal no puede estar vacío.")

    problemas = encontrar_problemas_variables(
        asunto, mensaje, despedida, firma
    )

    if problemas:
        raise ValueError(" ".join(problemas))

    conexion = conectar()

    try:
        resultado = conexion.execute(
            """
            UPDATE plantillas_correo
            SET asunto = ?, mensaje = ?, despedida = ?, firma = ?,
                actualizado_en = CURRENT_TIMESTAMP
            WHERE tipo = ?
            """,
            (asunto, mensaje, despedida, firma, tipo),
        )

        if resultado.rowcount == 0:
            raise ValueError(
                "No existe la plantilla de correo. Cierra y abre la "
                "aplicación para que se cree."
            )

        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()


# --------------------------------------------------
# VARIABLES
# --------------------------------------------------


def encontrar_problemas_variables(*textos):
    """
    Revisa los textos y devuelve una lista de advertencias
    (vacía si todo está bien):
      - variables que no existen o están mal escritas, ej. {nombre_clinte}
      - llaves que se abren o cierran sin pareja
    """

    problemas = []

    for texto in textos:
        texto = texto or ""

        for coincidencia in PATRON_VARIABLE.finditer(texto):
            nombre = coincidencia.group(1)

            if nombre not in VARIABLES_VALIDAS:
                aviso = (
                    f"La variable {{{nombre}}} no existe o está mal "
                    f"escrita."
                )
                if aviso not in problemas:
                    problemas.append(aviso)

        sobrante = PATRON_VARIABLE.sub("", texto)

        if "{" in sobrante or "}" in sobrante:
            aviso = "Hay una llave { o } sin su pareja."
            if aviso not in problemas:
                problemas.append(aviso)

    return problemas


def reemplazar_variables(texto, variables):
    """
    Reemplaza {variable} por su valor.

    Solo reemplaza las variables conocidas. No usa str.format a
    propósito: así un texto raro con llaves no puede acceder a
    nada interno del programa.
    """

    def cambiar(coincidencia):
        nombre = coincidencia.group(1)

        if nombre in VARIABLES_VALIDAS and nombre in variables:
            return str(variables[nombre])

        return coincidencia.group(0)

    return PATRON_VARIABLE.sub(cambiar, texto or "")


# --------------------------------------------------
# ARMADO DEL MENSAJE
# --------------------------------------------------


def componer_correo(plantilla, variables):
    """
    Arma el asunto y el cuerpo reemplazando las variables.

    Devuelve (asunto, cuerpo, advertencias). Sirve para la vista
    previa: no lanza error aunque haya variables mal escritas.
    """

    advertencias = encontrar_problemas_variables(
        plantilla["asunto"],
        plantilla["mensaje"],
        plantilla["despedida"],
        plantilla["firma"],
    )

    # El asunto va en una sola línea.
    asunto = " ".join(
        reemplazar_variables(plantilla["asunto"], variables).split()
    )

    partes = [
        reemplazar_variables(plantilla[campo], variables).strip()
        for campo in ("mensaje", "despedida", "firma")
    ]

    # Se conservan los saltos de línea de cada parte.
    cuerpo = "\n\n".join(parte for parte in partes if parte)
    cuerpo = cuerpo.replace("\r\n", "\n")

    return asunto, cuerpo, advertencias


def armar_correo(plantilla, variables):
    """
    Igual que componer_correo, pero con una regla estricta:
    si hay variables mal escritas, NO continúa.
    """

    asunto, cuerpo, advertencias = componer_correo(plantilla, variables)

    if advertencias:
        raise ErrorEnvioCorreo(
            "No se puede enviar. " + " ".join(advertencias)
        )

    if not asunto:
        raise ErrorEnvioCorreo("El asunto del correo está vacío.")

    if not cuerpo:
        raise ErrorEnvioCorreo("El mensaje del correo está vacío.")

    return asunto, cuerpo


# --------------------------------------------------
# ENVÍO POR SMTP
# --------------------------------------------------


def enviar_correo(configuracion, contrasena, destinatario, asunto, cuerpo):
    """
    Envía un correo por SMTP con conexión cifrada (STARTTLS o SSL).

    Termina sin error SOLO cuando el servidor de correo aceptó el
    mensaje. Eso NO garantiza que llegue a la bandeja de entrada
    del cliente: puede ir a spam o rebotar después.

    Los errores se explican en español y nunca incluyen la contraseña.
    """

    destinatario = (destinatario or "").strip()
    remitente = (configuracion.get("correo_remitente") or "").strip()
    seguridad = configuracion.get("seguridad")

    if not correo_valido(destinatario):
        raise ErrorEnvioCorreo(
            "El correo del destinatario no tiene un formato válido."
        )

    if not correo_valido(remitente):
        raise ErrorEnvioCorreo(
            "Falta configurar un correo remitente válido."
        )

    if not contrasena:
        raise ErrorEnvioCorreo(
            "Falta la contraseña del correo remitente."
        )

    if seguridad not in ("STARTTLS", "SSL"):
        raise ErrorEnvioCorreo(
            "La seguridad de la conexión debe ser STARTTLS o SSL."
        )

    mensaje = EmailMessage()
    mensaje["From"] = formataddr(
        (configuracion.get("nombre_remitente") or "", remitente)
    )
    mensaje["To"] = destinatario
    mensaje["Subject"] = " ".join((asunto or "").split())
    # quoted-printable: el correo viaja en ASCII puro y las tildes
    # llegan bien aunque el servidor no acepte 8 bits.
    mensaje.set_content(cuerpo, cte="quoted-printable")

    servidor_smtp = configuracion["servidor_smtp"]
    puerto = configuracion["puerto"]
    contexto = ssl.create_default_context()
    paso = "conectar con el servidor"

    try:
        if seguridad == "SSL":
            conexion = smtplib.SMTP_SSL(
                servidor_smtp, puerto,
                timeout=TIEMPO_ESPERA, context=contexto,
            )
        else:
            conexion = smtplib.SMTP(
                servidor_smtp, puerto, timeout=TIEMPO_ESPERA,
            )

        with conexion:
            paso = "presentarse al servidor"
            conexion.ehlo()

            if seguridad == "STARTTLS":
                paso = "activar el cifrado"
                conexion.starttls(context=contexto)
                conexion.ehlo()

            paso = "iniciar sesión"
            conexion.login(remitente, contrasena)

            paso = "enviar el mensaje"
            rechazados = conexion.send_message(mensaje)

        if rechazados:
            raise ErrorEnvioCorreo(
                "El servidor de correo rechazó al destinatario."
            )

    except ErrorEnvioCorreo:
        raise

    except smtplib.SMTPAuthenticationError:
        raise ErrorEnvioCorreo(
            "El servidor rechazó el correo o la contraseña. Si usas "
            "Gmail, debe ser una contraseña de aplicación, no la "
            "clave normal de tu cuenta."
        ) from None

    except smtplib.SMTPRecipientsRefused:
        raise ErrorEnvioCorreo(
            "El servidor de correo rechazó la dirección del "
            "destinatario."
        ) from None

    except smtplib.SMTPSenderRefused:
        raise ErrorEnvioCorreo(
            "El servidor de correo rechazó al remitente."
        ) from None

    except smtplib.SMTPServerDisconnected:
        if paso == "iniciar sesión":
            # smtplib reintenta con otro método tras un rechazo y Gmail
            # corta la conexión: en la práctica es contraseña rechazada.
            raise ErrorEnvioCorreo(
                "El servidor cerró la conexión al iniciar sesión. Con "
                "Gmail esto suele pasar cuando rechaza la contraseña: "
                "debe ser una contraseña de aplicación de 16 letras, "
                "no la clave normal de tu cuenta. Vuelve a guardarla "
                "con python probar_envio.py"
            ) from None

        raise ErrorEnvioCorreo(
            f"El servidor cerró la conexión al intentar {paso}. "
            "Revisa el servidor, el puerto y el tipo de seguridad. "
            "También puede ser un antivirus o firewall que bloquea "
            "el correo: ejecuta python diagnosticar_correo.py."
        ) from None

    except smtplib.SMTPException as error:
        raise ErrorEnvioCorreo(
            f"El servidor de correo no pudo enviar el mensaje "
            f"({type(error).__name__})."
        ) from None

    except ssl.SSLError:
        raise ErrorEnvioCorreo(
            "No se pudo establecer la conexión segura. Revisa el "
            "puerto y el tipo de seguridad (STARTTLS o SSL)."
        ) from None

    except socket.gaierror:
        raise ErrorEnvioCorreo(
            "No se encontró el servidor de correo. Revisa tu "
            "conexión a Internet y el nombre del servidor."
        ) from None

    except (socket.timeout, TimeoutError):
        raise ErrorEnvioCorreo(
            "El servidor de correo tardó demasiado en responder."
        ) from None

    except OSError:
        raise ErrorEnvioCorreo(
            "No se pudo conectar con el servidor de correo. Revisa "
            "tu conexión a Internet."
        ) from None


def enviar_correo_prueba(destinatario, tipo=TIPO_CONFIRMACION):
    """
    Envía la plantilla actual con datos de ejemplo, usando el
    remitente configurado. Sirve para comprobar el remitente y el
    texto antes de usarlo con clientes reales.
    """

    configuracion = obtener_configuracion_correo()

    try:
        contrasena = obtener_contrasena(
            configuracion["correo_remitente"]
        )
    except (ErrorAlmacenContrasena, ValueError) as error:
        raise ErrorEnvioCorreo(str(error)) from None

    if not contrasena:
        raise ErrorEnvioCorreo(
            "Todavía no hay una contraseña guardada para este "
            "correo remitente."
        )

    plantilla = obtener_plantilla(tipo)
    asunto, cuerpo = armar_correo(plantilla, variables_ejemplo(tipo))

    enviar_correo(
        configuracion,
        contrasena,
        destinatario,
        "[PRUEBA] " + asunto,
        "*** Este es un correo de prueba con datos de ejemplo ***"
        "\n\n" + cuerpo,
    )


# --------------------------------------------------
# ENVÍO AUTOMÁTICO AL CONFIRMAR LA RESERVA
# --------------------------------------------------


def _tomar_turno_envio_automatico(
    reserva_id, codigo, cliente_nombre, destinatario,
    tipo=TIPO_CONFIRMACION,
):
    """
    Reserva el ÚNICO envío automático permitido para esta reserva.

    Devuelve el id del registro en envios_correo si se puede enviar,
    o None si ya existe un envío (enviado o en curso): así nunca se
    manda el mismo correo dos veces, ni siquiera con dos envíos a la
    vez. Si el intento anterior quedó 'fallido', se puede reintentar.
    """

    conexion = conectar()

    try:
        try:
            cursor = conexion.execute(
                """
                INSERT INTO envios_correo (
                    reserva_id, codigo_reserva, cliente_nombre,
                    destinatario, tipo, automatico, estado
                )
                VALUES (?, ?, ?, ?, ?, 1, 'pendiente')
                """,
                (
                    reserva_id, codigo, cliente_nombre,
                    destinatario, tipo,
                ),
            )
            envio_id = cursor.lastrowid

        except sqlite3.IntegrityError:
            # Ya hay un envío automático de esta reserva: solo se
            # vuelve a intentar si el anterior falló.
            fila = conexion.execute(
                """
                SELECT id
                FROM envios_correo
                WHERE codigo_reserva = ?
                  AND tipo = ?
                  AND automatico = 1
                  AND estado = 'fallido'
                """,
                (codigo, tipo),
            ).fetchone()

            if fila is None:
                conexion.rollback()
                return None

            cursor = conexion.execute(
                """
                UPDATE envios_correo
                SET estado = 'pendiente',
                    error = NULL,
                    cliente_nombre = ?,
                    destinatario = ?,
                    actualizado_en = CURRENT_TIMESTAMP
                WHERE id = ?
                  AND estado = 'fallido'
                """,
                (cliente_nombre, destinatario, fila[0]),
            )

            if cursor.rowcount == 0:
                conexion.rollback()
                return None

            envio_id = fila[0]

        conexion.commit()
        return envio_id

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()


def _cerrar_envio_automatico(envio_id, estado, error=None):
    """Anota en envios_correo cómo terminó el intento."""

    conexion = conectar()

    try:
        conexion.execute(
            """
            UPDATE envios_correo
            SET estado = ?,
                error = ?,
                actualizado_en = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (estado, error[:500] if error else None, envio_id),
        )
        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()


def reserva_anticipada_saldada(reserva_id):
    """
    Indica si la reserva ya estaba confirmada de antemano (con
    confirmación anticipada o confirmada a mano con saldo pendiente)
    y ya no debe nada. Sirve para saber si un pago acaba de completar
    una reserva así (en ese caso corresponde el correo de pago total).
    """

    try:
        datos = obtener_datos_reserva(reserva_id)
    except ValueError:
        return False

    return (
        datos["estado"] == "confirmada"
        and datos["saldo"] <= 0
    )


def evento_de_reserva_terminado(reserva_id):
    """
    Indica si el evento de la reserva ya terminó: su fecha ya pasó o
    el evento ya está cerrado (espacio inactivo). Se usa para NO enviar
    correos de pago cuando se cobra una deuda después del evento.
    Si la reserva no existe, devuelve False.
    """

    hoy = datetime.now().date().isoformat()

    conexion = conectar()

    try:
        fila = conexion.execute(
            """
            SELECT r.fecha_evento, e.activo
            FROM reservas r
            JOIN espacios e ON e.id = r.espacio_id
            WHERE r.id = ?
            """,
            (reserva_id,),
        ).fetchone()

    finally:
        conexion.close()

    if fila is None:
        return False

    fecha_evento, activo = fila

    if activo == 0:
        return True

    fecha_evento = (fecha_evento or "").strip()

    return bool(fecha_evento) and fecha_evento < hoy


def _cumple_condiciones_abono(datos):
    """
    True si la reserva está en el caso del correo de abono: sigue
    pendiente, no es de confirmación anticipada, ya pagó el 50 % o
    más del total y todavía debe saldo.
    """

    return (
        datos["estado"] == "pendiente"
        and not datos["anticipada"]
        and datos["monto_total"] > 0
        and datos["saldo"] > 0
        and datos["total_pagado"] * 2 >= datos["monto_total"]
    )


def corresponde_correo_abono(reserva_id):
    """
    Indica si, después de un pago, hay que enviar el correo de abono:
    se cumplen las condiciones y este correo todavía no se envió (ni
    se está enviando) para esta reserva. Si un intento anterior
    falló, vuelve a corresponder.
    """

    try:
        datos = obtener_datos_reserva(reserva_id)
    except ValueError:
        return False

    if not _cumple_condiciones_abono(datos):
        return False

    codigo = datos["codigo_reserva"] or f"ID-{reserva_id}"

    conexion = conectar()

    try:
        ya_enviado = conexion.execute(
            """
            SELECT 1
            FROM envios_correo
            WHERE codigo_reserva = ?
              AND tipo = ?
              AND automatico = 1
              AND estado IN ('pendiente', 'enviado')
            """,
            (codigo, TIPO_ABONO),
        ).fetchone()

    finally:
        conexion.close()

    return ya_enviado is None


def enviar_correo_confirmacion_automatico(reserva_id):
    """
    Envía al cliente el correo de "reserva confirmada" usando el
    remitente y el mensaje configurados en la pantalla Correo.

    Devuelve (estado, texto):
      - 'enviado': el servidor de correo aceptó el mensaje.
      - 'fallido': no se pudo enviar; el motivo queda anotado en
        envios_correo.
      - 'omitido': no correspondía enviar (la reserva no está
        pagada y confirmada, o ya se había enviado).

    Los errores esperados NO se lanzan: el pago y la confirmación ya
    están guardados y un problema de correo no debe deshacerlos.
    Esta función puede tardar (conecta con Internet): hay que llamarla
    desde un hilo aparte, nunca desde la ventana directamente.
    """

    try:
        datos = obtener_datos_reserva(reserva_id)
    except ValueError as error:
        return "omitido", str(error)

    # Qué correo corresponde:
    #  - confirmada y sin saldo         -> pago total
    #  - confirmada, con saldo y marcada
    #    como anticipada                -> confirmación anticipada
    #  - cualquier otro caso            -> no se envía
    if datos["estado"] == "confirmada" and datos["saldo"] <= 0:
        # Si la reserva venía con confirmación anticipada, o si
        # el evento ya terminó, el cliente ya tiene su reserva:
        # se le agradece haber pagado su deuda. Si ya existe un
        # intento del correo de pago total (por ejemplo, uno
        # fallido), se mantiene ese para poder reintentarlo.
        codigo_previo = datos["codigo_reserva"] or f"ID-{reserva_id}"

        conexion_previa = conectar()

        try:
            envio_previo = _ultimo_envio_automatico(
                conexion_previa, codigo_previo, TIPO_CONFIRMACION
            )
        finally:
            conexion_previa.close()

        if envio_previo is not None:
            tipo = TIPO_CONFIRMACION

        elif datos["anticipada"] or evento_de_reserva_terminado(
            reserva_id
        ):
            tipo = TIPO_DEUDA_SALDADA

        else:
            tipo = TIPO_CONFIRMACION

    elif (
        datos["estado"] == "confirmada"
        and datos["saldo"] > 0
        and datos["anticipada"]
    ):
        tipo = TIPO_ANTICIPADA

    elif _cumple_condiciones_abono(datos):
        tipo = TIPO_ABONO

    else:
        return (
            "omitido",
            "La reserva no está confirmada y pagada por completo, "
            "por eso no se envió el correo.",
        )

    codigo = datos["codigo_reserva"] or f"ID-{reserva_id}"
    destinatario = datos["correo_cliente"]

    envio_id = _tomar_turno_envio_automatico(
        reserva_id, codigo, datos["cliente_nombre"], destinatario,
        tipo,
    )

    if envio_id is None:
        return (
            "omitido",
            "El correo de confirmación de esta reserva ya se envió "
            "o se está enviando.",
        )

    try:
        if not correo_valido(destinatario):
            raise ErrorEnvioCorreo(
                "El cliente no tiene un correo válido registrado. "
                "Corrígelo en la sección Clientes."
            )

        # Si el dominio no existe, no se envía: el mensaje nunca
        # llegaría. Si no se pudo comprobar (sin internet), se envía.
        veredicto, motivo = revisar_correo(destinatario)

        if veredicto == "invalido":
            raise ErrorEnvioCorreo(
                f"{motivo} Corrígelo con «Editar cliente» en la sección "
                "Clientes y reintenta desde Correo > Historial."
            )

        configuracion = obtener_configuracion_correo()

        contrasena = obtener_contrasena(
            configuracion["correo_remitente"]
        )

        if not contrasena:
            raise ErrorEnvioCorreo(
                "Todavía no hay una contraseña guardada para el "
                "correo remitente. Configúrala en la sección Correo."
            )

        plantilla = obtener_plantilla(tipo)
        asunto, cuerpo = armar_correo(plantilla, datos["variables"])

        enviar_correo(
            configuracion, contrasena, destinatario, asunto, cuerpo
        )

    except (ErrorEnvioCorreo, ErrorAlmacenContrasena, ValueError) \
            as error:
        texto = str(error)
        _cerrar_envio_automatico(envio_id, "fallido", texto)
        return "fallido", texto

    except Exception as error:
        texto = f"Ocurrió un error inesperado ({type(error).__name__})."
        _cerrar_envio_automatico(envio_id, "fallido", texto)
        return "fallido", texto

    _cerrar_envio_automatico(envio_id, "enviado")

    return (
        "enviado",
        f"Se envió el correo de confirmación a {destinatario}.",
    )


# --------------------------------------------------
# HISTORIAL DE ENVÍOS
# --------------------------------------------------

# Nombre de cada tipo de correo, para mostrarlo en el historial.
ETIQUETAS_TIPO_ENVIO = {
    TIPO_CONFIRMACION: "Pago completo (con código)",
    TIPO_ANTICIPADA: "Confirmación anticipada (con código)",
    TIPO_ABONO: "Abono (sin código)",
    TIPO_RECORDATORIO_EVENTO: "Recordatorio: aviso del evento",
    TIPO_RECORDATORIO_PAGO: "Recordatorio: saldo pendiente",
    TIPO_DEUDA_SALDADA: "Deuda saldada (gracias por pagar)",
}

ETIQUETAS_ESTADO_ENVIO = {
    "pendiente": "Enviando...",
    "enviado": "Enviado",
    "fallido": "Fallido",
}

MENSAJE_ENVIO_INTERRUMPIDO = (
    "La aplicación se cerró o se interrumpió mientras se enviaba este "
    "correo. No se sabe si llegó a enviarse: revisa la carpeta "
    "Enviados del correo remitente antes de reintentar."
)


def formatear_fecha_hora_local(texto_utc):
    """
    La base guarda las horas en UTC ('2026-10-22 23:15:00').
    Aquí se pasan a la hora de este computador: '22/10/2026 20:15'.
    """

    try:
        momento = datetime.strptime(
            texto_utc, "%Y-%m-%d %H:%M:%S"
        ).replace(tzinfo=timezone.utc)

        return momento.astimezone().strftime("%d/%m/%Y %H:%M")

    except (TypeError, ValueError):
        return texto_utc or ""


def listar_envios_correo(limite=300):
    """
    Devuelve los últimos envíos de correo (el más reciente primero),
    como una lista de diccionarios listos para mostrar en una tabla.
    """

    conexion = conectar()

    try:
        filas = conexion.execute(
            """
            SELECT id, reserva_id, codigo_reserva, cliente_nombre,
                   destinatario, estado, error, actualizado_en, tipo
            FROM envios_correo
            ORDER BY actualizado_en DESC, id DESC
            LIMIT ?
            """,
            (int(limite),),
        ).fetchall()

    finally:
        conexion.close()

    return [
        {
            "id": fila[0],
            "reserva_id": fila[1],
            "codigo_reserva": fila[2] or "",
            "cliente_nombre": fila[3] or "",
            "destinatario": fila[4] or "",
            "estado": fila[5],
            "estado_texto": ETIQUETAS_ESTADO_ENVIO.get(fila[5], fila[5]),
            "error": fila[6] or "",
            "fecha": formatear_fecha_hora_local(fila[7]),
            "tipo": fila[8] or "",
            "tipo_texto": ETIQUETAS_TIPO_ENVIO.get(
                fila[8], fila[8] or ""
            ),
        }
        for fila in filas
    ]


def recuperar_envios_correo_interrumpidos(minutos=5):
    """
    Un envío queda 'pendiente' solo mientras se está enviando (unos
    segundos). Si lleva más de unos minutos así, la aplicación se
    cerró a mitad del envío: se pasa a 'fallido' para que no quede
    bloqueado y se pueda reintentar a conciencia.

    Devuelve cuántos envíos se marcaron. Nunca lanza errores: es una
    tarea de limpieza y no debe impedir que la aplicación abra.
    """

    conexion = None

    try:
        conexion = conectar()

        cursor = conexion.execute(
            """
            UPDATE envios_correo
            SET estado = 'fallido',
                error = ?,
                actualizado_en = CURRENT_TIMESTAMP
            WHERE estado = 'pendiente'
              AND actualizado_en <= datetime('now', ?)
            """,
            (MENSAJE_ENVIO_INTERRUMPIDO, f"-{int(minutos)} minutes"),
        )
        conexion.commit()

        return cursor.rowcount

    except sqlite3.Error:
        return 0

    finally:
        if conexion is not None:
            conexion.close()


# --------------------------------------------------
# A QUIÉN LE TOCA CADA RECORDATORIO (solo decide, NO envía)
# --------------------------------------------------


def fecha_de_manana():
    """La fecha de mañana en el formato de la base: '2026-12-31'."""

    return (datetime.now().date() + timedelta(days=1)).isoformat()


def _ultimo_envio_automatico(conexion, codigo, tipo):
    """Estado del último envío automático de ese tipo, o None."""

    fila = conexion.execute(
        """
        SELECT estado
        FROM envios_correo
        WHERE codigo_reserva = ?
          AND tipo = ?
          AND automatico = 1
        ORDER BY id DESC
        LIMIT 1
        """,
        (codigo, tipo),
    ).fetchone()

    return fila[0] if fila else None


def calcular_recordatorios(
    fecha_evento=None,
    reintentar_fallidos=False,
    espacio_id=None,
):
    """
    Decide a quién le toca cada recordatorio para los eventos de una
    fecha (por defecto, mañana). Si se indica espacio_id, solo mira
    las reservas de ese evento. Si la fecha ya pasó, no se envía
    ninguno. SOLO LEE la base: no envía nada.

    Devuelve un diccionario con:
      - 'fecha_evento': la fecha revisada ('2026-12-31').
      - 'evento': lista para el recordatorio "tu evento es mañana"
        (reservas confirmadas: pagaron completo o tienen confirmación
        anticipada).
      - 'pago': lista para el recordatorio de saldo pendiente
        (reservas pendientes que todavía deben y NO son anticipadas).
      - 'sin_recordatorio': reservas de esa fecha que no reciben ninguno.

    Cada elemento de 'evento' y 'pago' trae los datos de la reserva y:
      - 'accion': 'enviar' u 'omitir'.
      - 'motivo': por qué se omite (vacío si se envía).
    """

    fecha = (fecha_evento or fecha_de_manana()).strip()

    conexion = conectar()

    try:
        ids = [
            fila[0]
            for fila in conexion.execute(
                """
                SELECT r.id
                FROM reservas r
                JOIN espacios e ON e.id = r.espacio_id
                WHERE r.fecha_evento = ?
                  AND r.estado != 'cancelada'
                  AND e.activo = 1
                  AND (? IS NULL OR r.espacio_id = ?)
                ORDER BY r.id
                """,
                (fecha, espacio_id, espacio_id),
            ).fetchall()
        ]

    finally:
        conexion.close()

    # Desde el día siguiente al evento ya no se envían recordatorios.
    evento_pasado = fecha < datetime.now().date().isoformat()

    resultado = {
        "fecha_evento": fecha,
        "evento": [],
        "pago": [],
        "sin_recordatorio": [],
    }

    for reserva_id in ids:
        datos = obtener_datos_reserva(reserva_id)

        codigo = datos["codigo_reserva"] or f"ID-{reserva_id}"

        entrada = {
            "reserva_id": reserva_id,
            "codigo": codigo,
            "cliente": datos["cliente_nombre"],
            "correo": datos["correo_cliente"],
            "estado": datos["estado"],
            "anticipada": datos["anticipada"],
            "monto_total": datos["monto_total"],
            "total_pagado": datos["total_pagado"],
            "saldo": datos["saldo"],
            "tipo": None,
            "accion": "omitir",
            "motivo": "",
        }

        if datos["estado"] == "confirmada" and (
            datos["saldo"] <= 0 or datos["anticipada"]
        ):
            grupo = "evento"
            entrada["tipo"] = TIPO_RECORDATORIO_EVENTO

        elif (
            datos["estado"] == "pendiente"
            and not datos["anticipada"]
            and datos["saldo"] > 0
        ):
            grupo = "pago"
            entrada["tipo"] = TIPO_RECORDATORIO_PAGO

        else:
            if datos["estado"] == "confirmada":
                entrada["motivo"] = (
                    "Está confirmada y debe saldo, pero no es de "
                    "confirmación anticipada: revisar a mano."
                )
            else:
                entrada["motivo"] = (
                    f"Estado «{datos['estado']}» sin saldo pendiente: "
                    "no corresponde ningún recordatorio."
                )

            resultado["sin_recordatorio"].append(entrada)
            continue

        # ¿Se puede enviar?
        if evento_pasado:
            entrada["motivo"] = (
                "El evento ya pasó: ya no se pueden enviar "
                "recordatorios."
            )

        elif not correo_valido(datos["correo_cliente"]):
            entrada["motivo"] = "El cliente no tiene un correo válido."

        else:
            conexion = conectar()

            try:
                previo = _ultimo_envio_automatico(
                    conexion, codigo, entrada["tipo"]
                )
            finally:
                conexion.close()

            if previo == "enviado":
                entrada["motivo"] = "Este recordatorio ya se envió."
            elif previo == "pendiente":
                entrada["motivo"] = "Este recordatorio se está enviando."
            elif previo == "fallido" and not reintentar_fallidos:
                entrada["motivo"] = (
                    "El envío anterior falló: revisa Correo > Historial."
                )
            else:
                entrada["accion"] = "enviar"

                if previo == "fallido":
                    entrada["motivo"] = (
                        "Se reintentará: el envío anterior falló."
                    )

        resultado[grupo].append(entrada)

    return resultado


# --------------------------------------------------
# ENVÍO DE LOS RECORDATORIOS (botón de la pestaña Recordatorios)
# --------------------------------------------------


def listar_eventos_recordatorios():
    """
    Eventos para los que todavía se pueden enviar recordatorios: los
    espacios activos con reservas (no canceladas) cuya fecha es hoy o
    posterior. Desde el día siguiente al evento ya no aparece.
    SOLO LEE la base: no envía nada.

    Devuelve una lista (ordenada por fecha) de diccionarios:
      - 'espacio_id', 'nombre', 'fecha_evento' ('2026-12-31').
      - 'reservas': cuántas reservas tiene el evento.
      - 'por_enviar': cuántos recordatorios se enviarían ahora.
      - 'dias': días que faltan (0 = hoy, 1 = mañana).
    """

    hoy = datetime.now().date()

    conexion = conectar()

    try:
        filas = conexion.execute(
            """
            SELECT e.id, e.nombre, r.fecha_evento, COUNT(r.id)
            FROM reservas r
            JOIN espacios e ON e.id = r.espacio_id
            WHERE r.fecha_evento >= ?
              AND r.estado != 'cancelada'
              AND e.activo = 1
            GROUP BY e.id, e.nombre, r.fecha_evento
            ORDER BY r.fecha_evento, e.nombre
            """,
            (hoy.isoformat(),),
        ).fetchall()

    finally:
        conexion.close()

    eventos = []

    for espacio_id, nombre, fecha, cantidad in filas:
        try:
            dias = (
                datetime.strptime(fecha, "%Y-%m-%d").date() - hoy
            ).days
        except (TypeError, ValueError):
            continue

        calculo = calcular_recordatorios(
            fecha,
            reintentar_fallidos=True,
            espacio_id=espacio_id,
        )

        por_enviar = sum(
            1
            for grupo in ("evento", "pago")
            for entrada in calculo[grupo]
            if entrada["accion"] == "enviar"
        )

        eventos.append({
            "espacio_id": espacio_id,
            "nombre": nombre,
            "fecha_evento": fecha,
            "reservas": cantidad,
            "por_enviar": por_enviar,
            "dias": dias,
        })

    return eventos


def remitente_listo():
    """
    Revisa que el correo remitente y su contraseña estén configurados.
    Devuelve (True, "") o (False, motivo). No envía nada.
    """

    try:
        configuracion = obtener_configuracion_correo()

        if not correo_valido(configuracion["correo_remitente"]):
            return False, (
                "Falta configurar el correo remitente en la sección Correo."
            )

        if not obtener_contrasena(configuracion["correo_remitente"]):
            return False, (
                "Falta guardar la contraseña del correo remitente en la "
                "sección Correo."
            )

    except (ErrorAlmacenContrasena, ValueError) as error:
        return False, str(error)

    return True, ""


def _fecha_evento_de_reserva(reserva_id):
    """La fecha del evento de la reserva ('2026-12-31'), o None."""

    conexion = conectar()

    try:
        fila = conexion.execute(
            "SELECT fecha_evento FROM reservas WHERE id = ?",
            (reserva_id,),
        ).fetchone()

    finally:
        conexion.close()

    return fila[0] if fila else None


def enviar_un_recordatorio(reserva_id, tipo, fecha_esperada):
    """
    Envía UN recordatorio (tipo evento o tipo pago) a una reserva.

    Antes de enviar vuelve a comprobar que todo siga igual que cuando se
    decidió (la fecha del evento, el estado y el saldo de la reserva).

    Devuelve (estado, texto): 'enviado', 'fallido' u 'omitido'. Los
    errores esperados NO se lanzan: quedan anotados en envios_correo.
    Puede tardar (conecta con Internet): llamar desde un hilo aparte.
    """

    if tipo not in (TIPO_RECORDATORIO_EVENTO, TIPO_RECORDATORIO_PAGO):
        return "omitido", "Tipo de recordatorio desconocido."

    try:
        datos = obtener_datos_reserva(reserva_id)
    except ValueError as error:
        return "omitido", str(error)

    if (
        _fecha_evento_de_reserva(reserva_id) != fecha_esperada
        or evento_de_reserva_terminado(reserva_id)
    ):
        return "omitido", "El evento ya no corresponde a esa fecha."

    if tipo == TIPO_RECORDATORIO_EVENTO:
        corresponde = datos["estado"] == "confirmada" and (
            datos["saldo"] <= 0 or datos["anticipada"]
        )
    else:
        corresponde = (
            datos["estado"] == "pendiente"
            and not datos["anticipada"]
            and datos["saldo"] > 0
        )

    if not corresponde:
        return "omitido", (
            "La reserva cambió y ya no le corresponde este recordatorio."
        )

    codigo = datos["codigo_reserva"] or f"ID-{reserva_id}"
    destinatario = datos["correo_cliente"]

    envio_id = _tomar_turno_envio_automatico(
        reserva_id, codigo, datos["cliente_nombre"], destinatario, tipo
    )

    if envio_id is None:
        return "omitido", (
            "Este recordatorio ya se envió o se está enviando."
        )

    try:
        if not correo_valido(destinatario):
            raise ErrorEnvioCorreo(
                "El cliente no tiene un correo válido registrado. "
                "Corrígelo en la sección Clientes."
            )

        veredicto, motivo = revisar_correo(destinatario)

        if veredicto == "invalido":
            raise ErrorEnvioCorreo(
                f"{motivo} Corrígelo con «Editar cliente» en la sección "
                "Clientes."
            )

        configuracion = obtener_configuracion_correo()

        contrasena = obtener_contrasena(
            configuracion["correo_remitente"]
        )

        if not contrasena:
            raise ErrorEnvioCorreo(
                "Todavía no hay una contraseña guardada para el "
                "correo remitente. Configúrala en la sección Correo."
            )

        plantilla = obtener_plantilla(tipo)
        asunto, cuerpo = armar_correo(plantilla, datos["variables"])

        enviar_correo(
            configuracion, contrasena, destinatario, asunto, cuerpo
        )

    except (ErrorEnvioCorreo, ErrorAlmacenContrasena, ValueError) \
            as error:
        texto = str(error)
        _cerrar_envio_automatico(envio_id, "fallido", texto)
        return "fallido", texto

    except Exception as error:
        texto = f"Ocurrió un error inesperado ({type(error).__name__})."
        _cerrar_envio_automatico(envio_id, "fallido", texto)
        return "fallido", texto

    _cerrar_envio_automatico(envio_id, "enviado")

    return "enviado", f"Se envió el recordatorio a {destinatario}."


def enviar_recordatorios_ahora(fecha_evento=None, espacio_id=None):
    """
    Envía los recordatorios de los eventos de una fecha (por defecto,
    mañana); con espacio_id, solo los de ese evento. Lo dispara una
    persona con el botón de la pestaña
    Recordatorios: NO existe envío automático.

    También reintenta los que fallaron antes. Los que ya se enviaron no
    se repiten. Pensada para llamarse desde un hilo aparte.

    Devuelve un diccionario:
      - 'fecha_evento': fecha revisada ('2026-12-31').
      - 'enviados': códigos de reserva a los que se envió.
      - 'fallidos': lista de {'codigo', 'cliente', 'texto'}.
      - 'omitidos': cuántos se saltó porque algo cambió.
      - 'sin_remitente': motivo si falta configurar el remitente
        (vacío si todo está bien).
    """

    resultado = {
        "fecha_evento": None,
        "enviados": [],
        "fallidos": [],
        "omitidos": 0,
        "sin_remitente": "",
    }

    calculo = calcular_recordatorios(
        fecha_evento,
        reintentar_fallidos=True,
        espacio_id=espacio_id,
    )
    resultado["fecha_evento"] = calculo["fecha_evento"]

    candidatos = [
        entrada
        for grupo in ("evento", "pago")
        for entrada in calculo[grupo]
        if entrada["accion"] == "enviar"
    ]

    if not candidatos:
        return resultado

    listo, motivo = remitente_listo()

    if not listo:
        # No se intenta ni se anota nada como fallido.
        resultado["sin_remitente"] = motivo
        return resultado

    for entrada in candidatos:
        estado, texto = enviar_un_recordatorio(
            entrada["reserva_id"],
            entrada["tipo"],
            calculo["fecha_evento"],
        )

        if estado == "enviado":
            resultado["enviados"].append(entrada["codigo"])

        elif estado == "fallido":
            resultado["fallidos"].append({
                "codigo": entrada["codigo"],
                "cliente": entrada["cliente"],
                "texto": texto,
            })

        else:
            resultado["omitidos"] += 1

    return resultado
