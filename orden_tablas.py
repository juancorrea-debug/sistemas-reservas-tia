"""Orden de las tablas al hacer clic en el encabezado de una columna."""
import re
import unicodedata
from datetime import datetime

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QHeaderView

ASC = Qt.SortOrder.AscendingOrder
DESC = Qt.SortOrder.DescendingOrder

# Columnas que son botones, no datos.
SIN_ORDEN = {"marcar", "deshacer"}
FORMATOS_FECHA = (
    "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d",
    "%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S",
    "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S",
)
VACIOS = {"", "por configurar", "no disponible", "no especificado"}

# Se recuerda el orden elegido para cada tipo de tabla.
_elegido = {}


def _simple(texto):
    normal = unicodedata.normalize("NFD", texto.strip().casefold())
    return "".join(c for c in normal if unicodedata.category(c) != "Mn")


def _natural(texto):
    """Para que 'Sala 2' quede antes que 'Sala 10'."""
    partes = re.split(r"(\d+)", texto)
    return tuple(int(p) if i % 2 else p for i, p in enumerate(partes))


def _rango_estado(texto):
    if "anticipad" in texto:
        return 1
    if texto.startswith("confirmad"):
        return 0
    if "deuda" in texto:
        return 2
    if texto.startswith("pendiente"):
        return 3
    if texto.startswith("cancelad"):
        return 4
    return 5


def _fecha(texto):
    for formato in FORMATOS_FECHA:
        try:
            return datetime.strptime(texto, formato)
        except ValueError:
            pass
    return None


def _numero(texto):
    limpio = texto.replace("$", "").replace(" ", "")
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+(,\d+)?|-?\d+(,\d+)?", limpio):
        return float(limpio.replace(".", "").replace(",", "."))
    return None


def _clave(titulo, texto):
    """Devuelve (tipo, valor). Tipo 9 = vacío."""
    texto = _simple(texto)
    if texto in VACIOS:
        return (9, 0)
    if titulo == "estado":
        return (0, (_rango_estado(texto), texto))
    if titulo not in ("cliente", "nombre", "codigo", "telefono", "correo"):
        fecha = _fecha(texto)
        if fecha is not None:
            return (1, fecha)
        numero = _numero(texto)
        if numero is not None:
            return (2, numero)
    return (3, _natural(texto))


class OrdenTabla(QObject):
    def __init__(self, tabla):
        super().__init__(tabla)
        self.tabla = tabla
        self.ordenando = False
        self.titulos = [
            _simple(tabla.horizontalHeaderItem(c).text())
            for c in range(tabla.columnCount())
        ]
        self.tipo = tuple(self.titulos)

        # Se espera a que la tabla termine de llenarse para ordenar.
        self.reloj = QTimer(self)
        self.reloj.setSingleShot(True)
        self.reloj.setInterval(0)
        self.reloj.timeout.connect(self.aplicar)

        tabla.horizontalHeader().sectionClicked.connect(self.al_clic)
        tabla.model().dataChanged.connect(self.programar)
        tabla.model().rowsInserted.connect(self.programar)
        tabla.installEventFilter(self)

    def eventFilter(self, objeto, evento):
        if evento.type() == QEvent.Type.Show:
            self.programar()
        return False

    def programar(self, *args):
        if not self.ordenando and self.tipo in _elegido:
            self.reloj.start()

    def al_clic(self, columna):
        titulo = self.titulos[columna]
        if titulo in SIN_ORDEN:
            self.mostrar_flecha()
            return

        anterior = _elegido.get(self.tipo)
        if anterior and anterior[0] == columna:
            sentido = DESC if anterior[1] == ASC else ASC
        else:
            sentido = self.primer_sentido(columna)

        _elegido[self.tipo] = (columna, sentido)
        self.aplicar()

    def primer_sentido(self, columna):
        """Números y montos: mayor a menor. Lo demás: ascendente."""
        titulo = self.titulos[columna]
        for fila in range(self.tabla.rowCount()):
            item = self.tabla.item(fila, columna)
            tipo = _clave(titulo, item.text() if item else "")[0]
            if tipo != 9:
                return DESC if tipo == 2 else ASC
        return ASC

    def mostrar_flecha(self):
        cabecera = self.tabla.horizontalHeader()
        if self.tipo not in _elegido:
            cabecera.setSortIndicatorShown(False)
            return
        cabecera.setSortIndicatorShown(True)
        cabecera.setSortIndicator(*_elegido[self.tipo])

    def aplicar(self):
        if self.tipo not in _elegido:
            return
        columna, sentido = _elegido[self.tipo]
        tabla = self.tabla
        self.mostrar_flecha()

        def clave(fila):
            item = tabla.item(fila, columna)
            return _clave(self.titulos[columna], item.text() if item else "")

        claves = [clave(f) for f in range(tabla.rowCount())]
        con_dato = [f for f, k in enumerate(claves) if k[0] != 9]
        vacias = [f for f, k in enumerate(claves) if k[0] == 9]
        con_dato.sort(key=claves.__getitem__, reverse=sentido == DESC)
        orden = con_dato + vacias  # los vacíos siempre van al final

        if orden == list(range(tabla.rowCount())):
            return

        columnas = range(tabla.columnCount())
        actual = tabla.currentItem()
        seleccion = tabla.selectedItems()

        self.ordenando = True
        estaban = tabla.blockSignals(True)
        try:
            tabla.clearSelection()
            filas = [[tabla.takeItem(f, c) for c in columnas]
                     for f in range(tabla.rowCount())]
            for destino, origen in enumerate(orden):
                for c in columnas:
                    if filas[origen][c] is not None:
                        tabla.setItem(destino, c, filas[origen][c])

            # La selección sigue a la misma reserva, no a la posición.
            if actual is not None:
                tabla.setCurrentItem(actual)
                tabla.clearSelection()
            for item in seleccion:
                item.setSelected(True)
        finally:
            tabla.blockSignals(estaban)
            self.ordenando = False
        tabla.viewport().update()


class AnchoColumnas(QObject):
    """Cada columna mide al menos lo que su contenido; si sobra, se reparte."""

    def __init__(self, tabla):
        super().__init__(tabla)
        self.tabla = tabla
        self.activo = False

        self.reloj = QTimer(self)
        self.reloj.setSingleShot(True)
        self.reloj.setInterval(0)
        self.reloj.timeout.connect(self.ajustar)

        modelo = tabla.model()
        modelo.dataChanged.connect(self.programar)
        modelo.rowsInserted.connect(self.programar)
        modelo.rowsRemoved.connect(self.programar)
        tabla.installEventFilter(self)
        tabla.viewport().installEventFilter(self)
        self.programar()

    def eventFilter(self, objeto, evento):
        if evento.type() in (QEvent.Type.Show, QEvent.Type.Resize):
            self.programar()
        return False

    def programar(self, *args):
        self.reloj.start()

    def ajustar(self):
        tabla = self.tabla
        cabecera = tabla.horizontalHeader()
        columnas = [
            c for c in range(tabla.columnCount())
            if not tabla.isColumnHidden(c)
        ]
        if not columnas:
            return

        if not self.activo:
            # Las tablas con anchos propios (como Verificar) no se tocan.
            modo = QHeaderView.ResizeMode
            if any(cabecera.sectionResizeMode(c) != modo.Stretch
                   for c in columnas):
                return
            cabecera.setSectionResizeMode(modo.Interactive)
            self.activo = True

        anchos = [
            max(cabecera.sectionSizeHint(c), tabla.sizeHintForColumn(c)) + 18
            for c in columnas
        ]
        sobra = max(0, tabla.viewport().width() - sum(anchos))
        extra, resto = divmod(sobra, len(columnas))
        for i, (columna, ancho) in enumerate(zip(columnas, anchos)):
            cabecera.resizeSection(columna, ancho + extra + (i < resto))


def activar_orden(tabla):
    OrdenTabla(tabla)
    AnchoColumnas(tabla)
