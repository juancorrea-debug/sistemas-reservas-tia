"""
Revisión del correo de un cliente: ¿el dominio existe y recibe correos?

Una dirección como jajajajaj@fgads.com tiene "forma" de correo, pero si
el dominio fgads.com no existe, el mensaje nunca podrá llegar. Aquí se
comprueba eso ANTES de guardar o enviar.

Lo que NO se puede comprobar: si el buzón existe dentro de un dominio
real (por ejemplo, asdf123@gmail.com). Eso solo lo sabe el proveedor y
se descubre cuando devuelve un aviso de rebote.

Necesita la librería dnspython (pip install dnspython). Si no está
instalada o no hay internet, la revisión del dominio se omite y se
avisa, pero nunca se impide trabajar.
"""

import re

from database.correos_config import correo_valido


# Proveedores muy conocidos: se aceptan sin consultar internet.
DOMINIOS_CONOCIDOS = frozenset({
    "gmail.com", "googlemail.com",
    "hotmail.com", "hotmail.es", "hotmail.cl",
    "outlook.com", "outlook.es", "outlook.cl",
    "live.com", "live.cl", "msn.com",
    "yahoo.com", "yahoo.es", "yahoo.cl",
    "icloud.com", "me.com", "mac.com",
    "aol.com", "proton.me", "protonmail.com",
    "gmx.com", "zoho.com",
})

# Errores de tipeo frecuentes -> dominio correcto.
CORRECCIONES_DOMINIO = {
    "gmial.com": "gmail.com", "gmai.com": "gmail.com",
    "gmal.com": "gmail.com", "gmaill.com": "gmail.com",
    "gamil.com": "gmail.com", "gnail.com": "gmail.com",
    "gmail.co": "gmail.com", "gmail.cm": "gmail.com",
    "gmail.con": "gmail.com", "gmail.cl": "gmail.com",
    "hotmial.com": "hotmail.com", "hotmai.com": "hotmail.com",
    "hotmal.com": "hotmail.com", "hotmaill.com": "hotmail.com",
    "homail.com": "hotmail.com", "hotmail.co": "hotmail.com",
    "hotmail.con": "hotmail.com",
    "outlok.com": "outlook.com", "outllook.com": "outlook.com",
    "outloo.com": "outlook.com", "outlook.con": "outlook.com",
    "yahooo.com": "yahoo.com", "yaho.com": "yahoo.com",
    "yahho.com": "yahoo.com", "yahoo.con": "yahoo.com",
    "yahoo.co": "yahoo.com",
    "icloud.con": "icloud.com", "iclod.com": "icloud.com",
    "icoud.com": "icloud.com",
}

# Correcciones DUDOSAS: la terminación cortada o cambiada (gmail.co,
# gmail.cl...) podría ser una dirección real de otra persona, así que
# solo se sugiere y nunca se cambia sola.
DOMINIOS_DUDOSOS = frozenset({
    "gmail.co", "gmail.cm", "gmail.cl", "hotmail.co", "yahoo.co",
})

# Correcciones SEGURAS: errores clarísimos del nombre del proveedor
# (gmial.com) o la terminación inexistente ".con". Se corrigen solas.
CORRECCIONES_AUTOMATICAS = {
    dominio: correcto
    for dominio, correcto in CORRECCIONES_DOMINIO.items()
    if dominio not in DOMINIOS_DUDOSOS
}

_ETIQUETA = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
_TERMINACION = re.compile(r"^([a-z]{2,63}|xn--[a-z0-9-]{2,59})$")


def _normalizar_dominio(texto):
    """
    Devuelve el dominio en minúsculas y en ASCII (los dominios con
    tildes o ñ se pasan a su forma técnica), o None si no es válido.
    """

    texto = (texto or "").strip().strip(".").lower()

    try:
        dominio = texto.encode("idna").decode("ascii")
    except UnicodeError:
        return None

    etiquetas = dominio.split(".")

    if len(etiquetas) < 2 or len(dominio) > 253:
        return None

    if not all(_ETIQUETA.match(etiqueta) for etiqueta in etiquetas):
        return None

    if not _TERMINACION.match(etiquetas[-1]):
        return None

    return dominio


def _consultar_dominio(dominio):
    """
    Pregunta a internet si el dominio recibe correos.

    Devuelve: 'ok', 'no_existe', 'sin_correo', 'no_verificado'
    (sin internet u otro problema) o 'sin_libreria'.
    """

    try:
        import dns.exception
        import dns.resolver
    except ImportError:
        return "sin_libreria"

    resolvedor = dns.resolver.Resolver()
    resolvedor.timeout = 2.0
    resolvedor.lifetime = 4.0

    try:
        try:
            respuesta = resolvedor.resolve(dominio, "MX")

        except dns.resolver.NoAnswer:
            # Sin registro MX, el estándar manda el correo a la
            # dirección (A o AAAA) del propio dominio.
            for tipo in ("A", "AAAA"):
                try:
                    resolvedor.resolve(dominio, tipo)
                    return "ok"
                except dns.resolver.NoAnswer:
                    continue

            return "sin_correo"

        # MX nulo ("MX 0 ."): el dominio declara que NO recibe correos.
        if all(str(r.exchange).rstrip(".") == "" for r in respuesta):
            return "sin_correo"

        return "ok"

    except dns.resolver.NXDOMAIN:
        return "no_existe"

    except dns.exception.DNSException:
        return "no_verificado"


def revisar_correo(correo, consultar=_consultar_dominio):
    """
    Revisa un correo y devuelve (veredicto, mensaje):

      'ok'            -> se puede usar (o está vacío: el correo es opcional).
      'invalido'      -> hay que corregirlo; el mensaje explica por qué.
      'no_verificado' -> no se pudo comprobar el dominio (sin internet o
                         sin dnspython); se puede usar con precaución.
    """

    correo = (correo or "").strip()

    if not correo:
        return "ok", ""

    if not correo_valido(correo):
        return (
            "invalido",
            "El correo no tiene un formato válido.\n"
            "Ejemplo: nombre@correo.cl",
        )

    usuario, _, dominio_escrito = correo.rpartition("@")
    dominio = _normalizar_dominio(dominio_escrito)

    if dominio is None:
        return (
            "invalido",
            f"El dominio «{dominio_escrito}» no es válido. "
            "Revisa cómo está escrito.",
        )

    if dominio in CORRECCIONES_DOMINIO:
        sugerido = f"{usuario}@{CORRECCIONES_DOMINIO[dominio]}"
        return (
            "invalido",
            f"El dominio «{dominio}» parece mal escrito. "
            f"¿Quisiste decir {sugerido}?",
        )

    if dominio in DOMINIOS_CONOCIDOS:
        return "ok", ""

    estado = consultar(dominio)

    if estado == "ok":
        return "ok", ""

    if estado == "no_existe":
        return (
            "invalido",
            f"El dominio «{dominio}» no existe, así que ese correo no "
            "puede recibir mensajes. Revisa cómo está escrito.",
        )

    if estado == "sin_correo":
        return (
            "invalido",
            f"El dominio «{dominio}» existe, pero no está configurado "
            "para recibir correos.",
        )

    if estado == "sin_libreria":
        return (
            "no_verificado",
            "Falta instalar la librería dnspython, por eso no se pudo "
            "comprobar que el dominio exista.",
        )

    return (
        "no_verificado",
        "No se pudo comprobar que el dominio exista "
        "(¿sin conexión a internet?).",
    )


def corregir_correo(correo):
    """
    Corrige los errores de escritura claros del dominio, sin tocar la
    parte de antes de la arroba.

    Devuelve (correo_corregido, hubo_cambio). Ejemplo:
    'pepe@gmial.com' -> ('pepe@gmail.com', True)
    """

    correo = (correo or "").strip()
    usuario, arroba, dominio_escrito = correo.rpartition("@")

    if not arroba or not usuario:
        return correo, False

    dominio = dominio_escrito.strip().strip(".").lower()
    correcto = CORRECCIONES_AUTOMATICAS.get(dominio)

    if correcto is None:
        return correo, False

    return f"{usuario}@{correcto}", True
