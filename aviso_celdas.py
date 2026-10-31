# -*- coding: utf-8 -*-
"""
Ventanita con el texto completo cuando una celda (o un encabezado de
columna) tiene el texto cortado.

Se instala UNA sola vez en la aplicacion y funciona para todas las
tablas: cuando el mouse queda quieto sobre una celda cuyo texto no
cabe, muestra el texto entero. Si el texto cabe, no muestra nada.
"""

from html import escape

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QToolTip


# Espacio que el estilo de la tabla reserva a los lados del texto.
MARGEN_CELDA = 10
MARGEN_ENCABEZADO = 22


def texto_no_cabe(texto, ancho_disponible, medir, margen):
    """
    True si el texto no cabe en ancho_disponible píxeles.

    medir(linea) devuelve el ancho en píxeles de una línea de texto.
    Un texto con varias líneas se considera cortado, porque las celdas
    muestran una sola línea.
    """

    lineas = texto.splitlines() or [texto]

    if len(lineas) > 1:
        return True

    return medir(lineas[0]) > ancho_disponible - margen


def armar_ventanita(texto, ayuda=""):
    """Texto de la ventanita (con el aviso propio de la celda, si hay)."""

    contenido = (
        "<p style=\'white-space:pre-wrap\'>" + escape(texto) + "</p>"
    )

    if ayuda:
        contenido += "<p><i>" + escape(ayuda) + "</i></p>"

    return contenido


class AvisoTextoCortado(QObject):
    """Filtro de eventos: muestra el texto completo de lo que no cabe."""

    def eventFilter(self, objeto, evento):
        try:
            if evento.type() != QEvent.Type.ToolTip:
                return False

            vista = objeto.parent()

            if (
                not isinstance(vista, QAbstractItemView)
                or objeto is not vista.viewport()
            ):
                return False

            if isinstance(vista, QHeaderView):
                return self._encabezado(vista, objeto, evento)

            return self._celda(vista, objeto, evento)

        except Exception:
            # Ante cualquier cosa inesperada, no se hace nada especial.
            return False

    def _celda(self, vista, objeto, evento):
        indice = vista.indexAt(evento.pos())

        if not indice.isValid():
            return False

        texto = indice.data(Qt.ItemDataRole.DisplayRole)

        if texto is None:
            return False

        texto = str(texto)

        if not texto.strip():
            return False

        fuente = indice.data(Qt.ItemDataRole.FontRole)

        if not isinstance(fuente, QFont):
            fuente = vista.font()

        metrica = QFontMetrics(fuente)
        ancho = vista.visualRect(indice).width()

        if not texto_no_cabe(
            texto, ancho, metrica.horizontalAdvance, MARGEN_CELDA
        ):
            return False

        ayuda = indice.data(Qt.ItemDataRole.ToolTipRole)
        ayuda = str(ayuda) if ayuda else ""

        # Si la ventanita propia de la celda ya incluye el texto
        # completo (como la del Motivo del Historial), se deja esa.
        if ayuda and escape(texto) in ayuda:
            return False

        QToolTip.showText(
            evento.globalPos(),
            armar_ventanita(texto, ayuda),
            objeto,
        )
        return True

    def _encabezado(self, cabecera, objeto, evento):
        if cabecera.orientation() != Qt.Orientation.Horizontal:
            return False

        modelo = cabecera.model()
        seccion = cabecera.logicalIndexAt(evento.pos())

        if modelo is None or seccion < 0:
            return False

        texto = modelo.headerData(
            seccion,
            cabecera.orientation(),
            Qt.ItemDataRole.DisplayRole,
        )

        if texto is None:
            return False

        texto = str(texto)

        if not texto.strip():
            return False

        metrica = QFontMetrics(cabecera.font())

        if not texto_no_cabe(
            texto,
            cabecera.sectionSize(seccion),
            metrica.horizontalAdvance,
            MARGEN_ENCABEZADO,
        ):
            return False

        QToolTip.showText(
            evento.globalPos(),
            armar_ventanita(texto),
            objeto,
        )
        return True
