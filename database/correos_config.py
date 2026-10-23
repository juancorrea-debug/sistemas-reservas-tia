"""
Etapa 2 del envío de correos: configuración del remitente y
almacenamiento seguro de la contraseña.

- Los datos NO secretos (correo, nombre, servidor, puerto, seguridad)
  se guardan en la tabla configuracion_correo de reservas.db.
- La contraseña se guarda en el almacén de credenciales del sistema
  (en Windows: Administrador de credenciales) usando la librería
  keyring. Nunca se escribe en SQLite, en archivos ni en mensajes
  de error.
"""

import re

from database.database import conectar


# Nombre con el que se guarda la contraseña en el almacén de Windows.
SERVICIO_KEYRING = "SistemaReservas-Correo"

# Formato básico de correo: algo@dominio.ext, sin espacios.
PATRON_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

SEGURIDADES_VALIDAS = ("STARTTLS", "SSL")

# Ajustes recomendados de Gmail (se pueden cambiar a mano).
AJUSTES_GMAIL = {
    "servidor_smtp": "smtp.gmail.com",
    "puerto": 587,
    "seguridad": "STARTTLS",
}


class ErrorAlmacenContrasena(Exception):
    """Falla al usar el almacén seguro de contraseñas."""


# --------------------------------------------------
# VALIDACIONES
# --------------------------------------------------


def correo_valido(correo):
    """Indica si el texto tiene formato de correo electrónico."""

    if not isinstance(correo, str):
        return False

    return bool(PATRON_CORREO.match(correo.strip()))


def normalizar_contrasena(texto):
    """Quita espacios y saltos de línea (Google la muestra en grupos)."""
    return "".join((texto or "").split())


def formato_contrasena_aplicacion(contrasena):
    """Una contraseña de aplicación de Google: 16 letras minúsculas."""
    return (
        len(contrasena) == 16
        and contrasena.isascii()
        and contrasena.isalpha()
        and contrasena.islower()
    )


# --------------------------------------------------
# CONFIGURACIÓN (tabla configuracion_correo)
# --------------------------------------------------


def obtener_configuracion_correo():
    """
    Devuelve la configuración guardada como diccionario.
    Nunca incluye la contraseña.
    """

    conexion = conectar()

    try:
        fila = conexion.execute(
            """
            SELECT correo_remitente, nombre_remitente,
                   servidor_smtp, puerto, seguridad
            FROM configuracion_correo
            WHERE id = 1
            """
        ).fetchone()

    finally:
        conexion.close()

    if fila is None:
        raise ValueError(
            "Falta la configuración de correo. Cierra y abre la "
            "aplicación para que se cree."
        )

    return {
        "correo_remitente": fila[0],
        "nombre_remitente": fila[1],
        "servidor_smtp": fila[2],
        "puerto": fila[3],
        "seguridad": fila[4],
    }


def guardar_configuracion_correo(
    correo_remitente,
    nombre_remitente,
    servidor_smtp,
    puerto,
    seguridad,
):
    """Valida y guarda la configuración del remitente."""

    correo_remitente = (correo_remitente or "").strip()
    nombre_remitente = (nombre_remitente or "").strip()
    servidor_smtp = (servidor_smtp or "").strip()
    seguridad = (seguridad or "").strip().upper()

    if not correo_valido(correo_remitente):
        raise ValueError(
            "El correo del remitente no tiene un formato válido."
        )

    if not nombre_remitente:
        raise ValueError(
            "Escribe el nombre que verá el cliente como remitente."
        )

    if not servidor_smtp or " " in servidor_smtp:
        raise ValueError("El servidor SMTP no es válido.")

    if (
        not isinstance(puerto, int)
        or isinstance(puerto, bool)
        or not 1 <= puerto <= 65535
    ):
        raise ValueError(
            "El puerto debe ser un número entre 1 y 65535."
        )

    if seguridad not in SEGURIDADES_VALIDAS:
        raise ValueError(
            "La seguridad debe ser STARTTLS o SSL."
        )

    conexion = conectar()

    try:
        resultado = conexion.execute(
            """
            UPDATE configuracion_correo
            SET correo_remitente = ?,
                nombre_remitente = ?,
                servidor_smtp = ?,
                puerto = ?,
                seguridad = ?,
                actualizado_en = CURRENT_TIMESTAMP
            WHERE id = 1
            """,
            (
                correo_remitente,
                nombre_remitente,
                servidor_smtp,
                puerto,
                seguridad,
            ),
        )

        if resultado.rowcount == 0:
            raise ValueError(
                "Falta la configuración de correo. Cierra y abre "
                "la aplicación para que se cree."
            )

        conexion.commit()

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()


# --------------------------------------------------
# CONTRASEÑA (almacén seguro del sistema)
# --------------------------------------------------


def _obtener_keyring():
    """Importa keyring y explica claramente si no está instalado."""

    try:
        import keyring
    except ImportError:
        raise ErrorAlmacenContrasena(
            "Falta instalar la librería keyring. Ejecuta en la "
            "terminal: pip install keyring"
        ) from None

    return keyring


def _clave_contrasena(correo):
    """
    La contraseña se guarda asociada al correo del remitente.
    Así, si cambias el correo, no se reutiliza por error la
    contraseña de otra cuenta.
    """

    correo = (correo or "").strip().lower()

    if not correo_valido(correo):
        raise ValueError(
            "Primero indica un correo remitente válido."
        )

    return correo


def guardar_contrasena(correo, contrasena):
    """Guarda la contraseña del correo en el almacén seguro."""

    clave = _clave_contrasena(correo)

    if not isinstance(contrasena, str) or not contrasena.strip():
        raise ValueError("La contraseña no puede estar vacía.")

    keyring = _obtener_keyring()

    try:
        keyring.set_password(SERVICIO_KEYRING, clave, contrasena)
    except Exception:
        # No se incluye el detalle del error para no filtrar datos.
        raise ErrorAlmacenContrasena(
            "No se pudo guardar la contraseña en el almacén "
            "seguro de Windows."
        ) from None


def obtener_contrasena(correo):
    """Devuelve la contraseña guardada, o None si no hay ninguna."""

    clave = _clave_contrasena(correo)
    keyring = _obtener_keyring()

    try:
        return keyring.get_password(SERVICIO_KEYRING, clave)
    except Exception:
        raise ErrorAlmacenContrasena(
            "No se pudo leer la contraseña del almacén seguro "
            "de Windows."
        ) from None


def hay_contrasena_guardada(correo):
    """Indica si hay contraseña guardada, sin mostrarla."""

    return bool(obtener_contrasena(correo))


def borrar_contrasena(correo):
    """Elimina la contraseña guardada. No falla si no existía."""

    clave = _clave_contrasena(correo)
    keyring = _obtener_keyring()

    try:
        keyring.delete_password(SERVICIO_KEYRING, clave)
    except Exception as error:
        # keyring avisa con un error si no había contraseña;
        # en ese caso no hay nada que borrar.
        if type(error).__name__ != "PasswordDeleteError":
            raise ErrorAlmacenContrasena(
                "No se pudo borrar la contraseña del almacén "
                "seguro de Windows."
            ) from None
