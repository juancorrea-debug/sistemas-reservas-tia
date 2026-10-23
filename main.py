
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QDate, QObject, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QHBoxLayout,
    QStackedWidget,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QMessageBox,
    QInputDialog,
    QHeaderView,
    QComboBox,
    QCheckBox,
    QDateEdit,
    QSpinBox,
    QFormLayout,
    QTabWidget,
    QDialog,
    QDialogButtonBox,
    QPlainTextEdit,
)

from database.database import (
    inicializar_base_datos,
    guardar_cliente,
    listar_clientes,
    actualizar_comentarios_cliente,
    actualizar_cliente,
    mensaje_error_telefono,
    guardar_espacio,
    listar_espacios,
    guardar_reserva,
    listar_reservas,
    listar_espacios_activos,
    contar_asistentes_reservados,
    guardar_pago,
    listar_reservas_para_pagos,
    listar_pagos,
    obtener_resumen_general,
    actualizar_estado_reserva,
    eliminar_reserva_sin_pagos,
    eliminar_cliente_sin_reservas,
    eliminar_espacio_sin_reservas,
    listar_historial_eventos,
    listar_espacios_historial,
    listar_pagos_historial,
    guardar_espacio,
    actualizar_espacio,
    listar_espacios,
    archivar_eventos_vencidos,
    limpiar_evento_manualmente,
    buscar_cliente_por_datos_historicos,
)


from database.correos import (
    enviar_correo_confirmacion_automatico,
    recuperar_envios_correo_interrumpidos,
)
from database.correos_config import correo_valido
from database.correos_db import inicializar_tablas_correos
from database.correos_dominio import corregir_correo, revisar_correo
from pantalla_correo import PaginaCorreo


def formato_pesos(monto):
    """Convierte un monto en formato chileno: 150000 -> $150.000."""
    return f"${int(monto):,}".replace(",", ".")

from PySide6.QtCore import QTimer


class SpinBoxSeleccionaTodo(QSpinBox):
    """QSpinBox que selecciona todo al recibir el foco y,
    si se borra todo el número, vuelve al valor mínimo (0)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.lineEdit().textEdited.connect(self._al_editar_texto)

    def focusInEvent(self, evento):
        super().focusInEvent(evento)
        QTimer.singleShot(0, self.selectAll)

    def _al_editar_texto(self, texto):
        if texto == "":
            QTimer.singleShot(0, self._poner_minimo)

    def _poner_minimo(self):
        self.setValue(self.minimum())
        self.selectAll()



class _SenalesCorreoAutomatico(QObject):
    """Aviso que el hilo de envío manda a la ventana al terminar."""

    resultado = Signal(str, str)


def corregir_correo_cliente(parent, correo):
    """
    Corrige solos los errores de escritura claros del dominio
    (gmial.com -> gmail.com) y avisa qué cambió.

    Devuelve el correo que hay que usar (el corregido, o el mismo si no
    había nada que corregir).
    """

    corregido, hubo_cambio = corregir_correo(correo)

    if hubo_cambio:
        QMessageBox.information(
            parent,
            "Correo corregido",
            "El correo tenía un error de escritura y se corrigió.\n\n"
            f"Escribiste:  {correo}\n"
            f"Quedó como:  {corregido}",
        )

    return corregido


def confirmar_correo_cliente(parent, correo):
    """
    Revisa el correo de un cliente antes de guardarlo.

    Devuelve True si se puede guardar. Si el correo no sirve, avisa por
    qué y devuelve False. Si no se pudo comprobar (sin internet), deja
    elegir si guardarlo igual.
    """

    veredicto, mensaje = revisar_correo(correo)

    if veredicto == "ok":
        return True

    if veredicto == "invalido":
        QMessageBox.warning(
            parent,
            "Correo no válido",
            mensaje + "\n\nSi el cliente no tiene correo, déjalo vacío.",
        )
        return False

    respuesta = QMessageBox.question(
        parent,
        "No se pudo comprobar el correo",
        mensaje + "\n\n¿Guardar el correo de todas formas?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
    )

    return respuesta == QMessageBox.StandardButton.Yes


class DialogoEditarCliente(QDialog):
    """Ventana para modificar todos los datos de un cliente."""

    def __init__(self, parent, nombre, telefono, correo, comentarios):
        super().__init__(parent)

        self.setWindowTitle("Editar cliente")
        self._correo_original = (correo or "").strip()
        self._telefono_original = (telefono or "").strip()
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        formulario = QFormLayout()

        self.campo_nombre = QLineEdit(nombre)
        self.campo_telefono = QLineEdit(telefono)
        self.campo_correo = QLineEdit(correo)
        self.campo_comentarios = QPlainTextEdit(comentarios)
        self.campo_comentarios.setFixedHeight(90)

        formulario.addRow("Nombre:", self.campo_nombre)
        formulario.addRow("Teléfono:", self.campo_telefono)
        formulario.addRow("Correo:", self.campo_correo)
        formulario.addRow("Comentarios:", self.campo_comentarios)
        layout.addLayout(formulario)

        botones = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        botones.button(
            QDialogButtonBox.StandardButton.Save
        ).setText("Guardar cambios")
        botones.button(
            QDialogButtonBox.StandardButton.Cancel
        ).setText("Cancelar")
        botones.accepted.connect(self.accept)
        botones.rejected.connect(self.reject)
        layout.addWidget(botones)

    def datos(self):
        """Devuelve (nombre, teléfono, correo, comentarios) sin espacios."""

        return (
            self.campo_nombre.text().strip(),
            self.campo_telefono.text().strip(),
            self.campo_correo.text().strip(),
            self.campo_comentarios.toPlainText().strip(),
        )

    def accept(self):
        """Solo cierra la ventana si los datos son válidos."""

        nombre, _, correo, _ = self.datos()

        if not nombre:
            QMessageBox.warning(
                self, "Dato requerido", "Ingresa el nombre del cliente."
            )
            self.campo_nombre.setFocus()
            return

        # Solo se revisa si el correo cambió: así se puede corregir
        # el teléfono de un cliente antiguo sin que lo detenga un
        # correo que ya estaba guardado.
        # Solo se revisa si el teléfono cambió: así se pueden editar
        # otros datos de un cliente antiguo sin que lo detenga un
        # teléfono que ya estaba guardado.
        telefono = self.campo_telefono.text().strip()

        if telefono and telefono != self._telefono_original:
            problema = mensaje_error_telefono(telefono)

            if problema:
                QMessageBox.warning(
                    self, "Teléfono no válido", problema
                )
                self.campo_telefono.setFocus()
                return

        if correo:
            # Los errores de escritura claros se corrigen solos, aunque
            # el correo ya estuviera guardado así.
            corregido = corregir_correo_cliente(self, correo)

            if corregido != correo:
                correo = corregido
                self.campo_correo.setText(correo)

            if (
                correo != self._correo_original
                and not confirmar_correo_cliente(self, correo)
            ):
                self.campo_correo.setFocus()
                return

        super().accept()


class VentanaPrincipal(QMainWindow):

    def __init__(self):
        super().__init__()

        # Resultado del envío automático de correos (se envía en un
        # hilo aparte para no congelar la ventana).
        self._senales_correo_auto = _SenalesCorreoAutomatico()
        self._senales_correo_auto.resultado.connect(
            self._al_terminar_correo_automatico
        )

        self.setWindowTitle("Sistema de reservas")
        self.resize(1200, 750)

        # Contenedor principal.
        contenedor = QWidget()
        self.setCentralWidget(contenedor)

        layout_principal = QHBoxLayout(contenedor)

        # Menú lateral.
        menu = QVBoxLayout()
        menu.setSpacing(10)

        titulo_menu = QLabel("GESTIÓN")
        titulo_menu.setObjectName("titulo_pagina")
        menu.addWidget(titulo_menu)

        # Páginas de la aplicación.
        self.paginas = QStackedWidget()

        self.pagina_inicio = self.crear_pagina_inicio()
        self.pagina_clientes = self.crear_pagina_clientes()
        self.pagina_espacios = self.crear_pagina_espacios()
        self.pagina_reservas = self.crear_pagina_reservas()
        self.pagina_pagos = self.crear_pagina_pagos()
        self.pagina_historial = self.crear_pagina_historial()
        self.pagina_correo = PaginaCorreo()

        self.paginas.addWidget(self.pagina_inicio)     # 0
        self.paginas.addWidget(self.pagina_clientes)   # 1
        self.paginas.addWidget(self.pagina_espacios)   # 2
        self.paginas.addWidget(self.pagina_reservas)   # 3
        self.paginas.addWidget(self.pagina_pagos)      # 4
        self.paginas.addWidget(self.pagina_historial)  # 5
        self.paginas.addWidget(self.pagina_correo)     # 6
        secciones = [
            ("Inicio", 0),
            ("Correo", 6),
            ("Clientes", 1),
            ("Espacios", 2),
            ("Reservas", 3),
            ("Pagos", 4),
            ("Historial", 5),
        ]

        for nombre, indice in secciones:
            boton = QPushButton(nombre)
            boton.setMinimumHeight(42)
            boton.clicked.connect(
                lambda checked=False, i=indice: self.paginas.setCurrentIndex(i)
            )
            menu.addWidget(boton)

        menu.addStretch()

        layout_principal.addLayout(menu, 1)
        layout_principal.addWidget(self.paginas, 5)

        # Actualizar datos al abrir.
        self.actualizar_tabla_clientes()
        self.actualizar_tabla_espacios()
        self.actualizar_tabla_reservas()
        self.actualizar_opciones_reserva()
        self.actualizar_opciones_pago()
        self.actualizar_tabla_pagos()
        self.actualizar_resumen_general()
        self.actualizar_historial_completo()

        # Cargar los estilos existentes, si están disponibles.
        ruta_estilos = Path(__file__).parent / "styles" / "main.qss"
        if ruta_estilos.exists():
            with open(ruta_estilos, "r", encoding="utf-8") as archivo:
                self.setStyleSheet(archivo.read())

    # --------------------------------------------------
    # FUNCIONES GENERALES
    # --------------------------------------------------

    def crear_titulo(self, texto):
        titulo = QLabel(texto)
        titulo.setObjectName("titulo_pagina")
        return titulo

    def crear_tabla(self, encabezados):
        tabla = QTableWidget()
        tabla.setColumnCount(len(encabezados))
        tabla.setHorizontalHeaderLabels(encabezados)
        tabla.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        tabla.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        tabla.setAlternatingRowColors(True)
        tabla.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        return tabla

    def agregar_fila_tabla(self, tabla, fila, valores):
        for columna, valor in enumerate(valores):
            tabla.setItem(
                fila,
                columna,
                QTableWidgetItem(str(valor if valor is not None else "")),
            )

    # --------------------------------------------------
    # DOBLE CLIC SOBRE EL NOMBRE DEL CLIENTE
    # --------------------------------------------------

    def conectar_doble_clic_cliente(self, tabla, columna_cliente):
        """
        Conecta el doble clic de una tabla con la ficha del cliente.
        Se llama una sola vez por cada tabla. columna_cliente es el
        numero de la columna donde se muestra el nombre del cliente.
        """

        def al_hacer_doble_clic(fila, columna):
            self.abrir_cliente_desde_tabla(
                tabla, fila, columna, columna_cliente
            )

        tabla.cellDoubleClicked.connect(al_hacer_doble_clic)

    def marcar_celda_cliente(self, tabla, fila, columna, datos_cliente):
        """
        Guarda dentro de la celda del nombre los datos que identifican
        al cliente (su ID real o sus datos historicos). Lo que se ve
        en la tabla no cambia.
        """
        item = tabla.item(fila, columna)

        if item is not None:
            item.setData(Qt.ItemDataRole.UserRole, datos_cliente)
            item.setToolTip("Doble clic para ver la ficha del cliente")

    def abrir_cliente_desde_tabla(
        self, tabla, fila, columna, columna_cliente
    ):
        """Abre la ficha del cliente de la fila donde se hizo doble clic."""
        if columna != columna_cliente:
            return

        item = tabla.item(fila, columna)

        if item is None:
            return

        datos = item.data(Qt.ItemDataRole.UserRole)

        if not datos:
            return

        cliente_id = datos.get("cliente_id")

        if cliente_id is None:
            # Registro archivado: no guarda el ID del cliente, asi que se
            # busca una ficha que coincida con su nombre, telefono y correo.
            try:
                cliente_id = buscar_cliente_por_datos_historicos(
                    datos.get("nombre"),
                    datos.get("telefono"),
                    datos.get("correo"),
                )
            except Exception as error:
                QMessageBox.critical(
                    self,
                    "Error",
                    f"No se pudo buscar la ficha del cliente:\n{error}",
                )
                return

            if cliente_id is None:
                self.mostrar_contacto_historico(datos)
                return

        if not self.mostrar_ficha_cliente(cliente_id):
            QMessageBox.warning(
                self,
                "Cliente no encontrado",
                "No se encontró la ficha de este cliente "
                "en la página Clientes.",
            )

    def mostrar_ficha_cliente(self, cliente_id):
        """
        Abre la pagina Clientes, selecciona al cliente con ese ID y
        carga sus datos en el formulario. Devuelve False si no lo encuentra.
        """
        self.actualizar_tabla_clientes()

        for fila in range(self.tabla_clientes.rowCount()):
            item_id = self.tabla_clientes.item(fila, 0)

            if item_id is not None and int(item_id.text()) == int(cliente_id):
                self.paginas.setCurrentIndex(1)
                self.abrir_ficha_cliente(fila, 0)
                self.tabla_clientes.selectRow(fila)
                self.tabla_clientes.scrollToItem(item_id)
                self.tabla_clientes.setFocus()
                return True

        return False

    def mostrar_contacto_historico(self, datos):
        """Muestra los datos de contacto guardados en un registro archivado."""
        nombre = (datos.get("nombre") or "").strip() or "No registrado"
        telefono = (datos.get("telefono") or "").strip() or "No registrado"
        correo = (datos.get("correo") or "").strip() or "No registrado"

        QMessageBox.information(
            self,
            "Cliente sin ficha activa",
            "Este registro archivado no está vinculado a una ficha "
            "de cliente activa.\n\n"
            "Datos históricos de contacto:\n"
            f"Nombre: {nombre}\n"
            f"Teléfono: {telefono}\n"
            f"Correo: {correo}",
        )

    # --------------------------------------------------
    # INICIO
    # --------------------------------------------------

    
    

    def crear_pagina_inicio(self):
        pagina = QWidget()
        layout = QVBoxLayout(pagina)

        layout.addWidget(self.crear_titulo("Resumen del negocio"))

        bienvenida = QLabel(
            "Aquí puedes revisar el estado general de las reservas "
            "y los pagos registrados."
        )
        bienvenida.setWordWrap(True)
        layout.addWidget(bienvenida)

        self.label_total_reservado = QLabel("Total reservado: $0")
        self.label_total_recibido = QLabel("Total recibido: $0")
        self.label_saldo_general = QLabel("Saldo pendiente: $0")
        self.label_cantidad_reservas = QLabel("Reservas activas: 0")

        for etiqueta in [
            self.label_total_reservado,
            self.label_total_recibido,
            self.label_saldo_general,
            self.label_cantidad_reservas,
        ]:
            etiqueta.setMinimumHeight(45)
            layout.addWidget(etiqueta)

        layout.addStretch()
        return pagina

    def actualizar_resumen_general(self):
        (
            total_reservado,
            total_pagado,
            saldo_pendiente,
            cantidad_reservas,
        ) = obtener_resumen_general()

        self.label_total_reservado.setText(
            f"Total reservado: {formato_pesos(total_reservado)}"
        )
        self.label_total_recibido.setText(
            f"Total recibido: {formato_pesos(total_pagado)}"
        )
        self.label_saldo_general.setText(
            f"Saldo pendiente: {formato_pesos(saldo_pendiente)}"
        )
        self.label_cantidad_reservas.setText(
            f"Reservas activas: {cantidad_reservas}"
        )




    # --------------------------------------------------
    # CLIENTES
    # --------------------------------------------------

    def crear_pagina_clientes(self):
        pagina = QWidget()
        layout = QVBoxLayout(pagina)

        layout.addWidget(self.crear_titulo("Administración de clientes"))

        formulario = QFormLayout()

        self.input_nombre_cliente = QLineEdit()
        self.input_telefono_cliente = QLineEdit()
        self.input_correo_cliente = QLineEdit()
        self.input_comentarios_cliente = QLineEdit()

        self.input_nombre_cliente.setPlaceholderText("Nombre completo")
        self.input_telefono_cliente.setPlaceholderText("Teléfono")
        self.input_correo_cliente.setPlaceholderText("Correo electrónico")
        self.input_comentarios_cliente.setPlaceholderText(
            "Observaciones opcionales del cliente"
        )

        formulario.addRow("Nombre:", self.input_nombre_cliente)
        formulario.addRow("Teléfono:", self.input_telefono_cliente)
        formulario.addRow("Correo:", self.input_correo_cliente)
        formulario.addRow(
            "Comentarios (opcional):",
            self.input_comentarios_cliente
        )
        layout.addLayout(formulario)

        boton_guardar = QPushButton("Guardar cliente")
        boton_guardar.setMinimumHeight(40)
        boton_guardar.clicked.connect(self.guardar_cliente_desde_formulario)
        layout.addWidget(boton_guardar)

        layout.addWidget(QLabel("Clientes registrados"))

        self.tabla_clientes = self.crear_tabla(
            ["ID", "Nombre", "Teléfono", "Correo", "Comentarios"]
        )

        # Doble clic: carga la ficha en el formulario (una sola conexion).
        self.tabla_clientes.cellDoubleClicked.connect(
            self.abrir_ficha_cliente
        )

        layout.addWidget(self.tabla_clientes)

        boton_eliminar_cliente = QPushButton(
            "Eliminar cliente seleccionado"
        )
        boton_eliminar_cliente.setMinimumHeight(40)
        boton_eliminar_cliente.clicked.connect(
            self.eliminar_cliente_seleccionado
        )
        layout.addWidget(boton_eliminar_cliente)
        boton_editar_cliente = QPushButton(
            "Editar cliente seleccionado"
        )
        boton_editar_cliente.setMinimumHeight(40)
        boton_editar_cliente.clicked.connect(
            self.editar_cliente_seleccionado
        )
        layout.addWidget(boton_editar_cliente)
        return pagina


    def guardar_cliente_desde_formulario(self):
        nombre = self.input_nombre_cliente.text().strip()
        telefono = self.input_telefono_cliente.text().strip()
        correo = self.input_correo_cliente.text().strip()
        comentarios = self.input_comentarios_cliente.text().strip()

        if not nombre:
            QMessageBox.warning(
                self, "Dato requerido", "Ingresa el nombre del cliente."
            )
            return

        ficha = getattr(self, "ficha_cliente_cargada", None)

        if ficha is not None and (
            nombre, telefono, correo, comentarios
        ) == tuple(ficha[1:]):
            QMessageBox.information(
                self,
                "Cliente ya registrado",
                "Estos datos son los de un cliente que ya existe, "
                "así que no se guardó otro igual.\n\n"
                "Para registrar un cliente nuevo, cambia los datos "
                "del formulario.\n"
                "Para modificar los datos de este cliente, usa "
                "el botón «Editar cliente seleccionado».",
            )
            return

        problema = mensaje_error_telefono(telefono)

        if problema:
            QMessageBox.warning(self, "Teléfono no válido", problema)
            self.input_telefono_cliente.setFocus()
            return

        if correo:
            correo = corregir_correo_cliente(self, correo)
            self.input_correo_cliente.setText(correo)

            if not confirmar_correo_cliente(self, correo):
                self.input_correo_cliente.setFocus()
                return

        try:
            guardar_cliente(nombre, telefono, correo, comentarios)

            QMessageBox.information(
                self, "Cliente guardado", "El cliente se guardó correctamente."
            )

            self.input_nombre_cliente.clear()
            self.input_telefono_cliente.clear()
            self.input_correo_cliente.clear()
            self.input_comentarios_cliente.clear()
            self.ficha_cliente_cargada = None

            self.actualizar_tabla_clientes()
            self.actualizar_opciones_reserva()

        except Exception as error:
            QMessageBox.critical(
                self, "Error", f"No se pudo guardar el cliente:\n{error}"
            )

 
    def actualizar_tabla_clientes(self):
        clientes = listar_clientes()
        self.tabla_clientes.setRowCount(len(clientes))

        for fila, cliente in enumerate(clientes):
            self.agregar_fila_tabla(
                self.tabla_clientes,
                fila,
                cliente
            )
    def abrir_ficha_cliente(self, fila, columna):
            item_id = self.tabla_clientes.item(fila, 0)

            if item_id is None:
                return

            cliente_id = int(item_id.text())

            for cliente in listar_clientes():
                if int(cliente[0]) == cliente_id:
                    _, nombre, telefono, correo, comentarios = cliente

                    self.input_nombre_cliente.setText(nombre or "")
                    self.input_telefono_cliente.setText(telefono or "")
                    self.input_correo_cliente.setText(correo or "")
                    self.input_comentarios_cliente.setText(
                        comentarios or ""
                    )

                    # Recordar qué ficha está cargada, para no duplicarla
                    # si se presiona "Guardar cliente".
                    self.ficha_cliente_cargada = (
                        cliente_id,
                        (nombre or "").strip(),
                        (telefono or "").strip(),
                        (correo or "").strip(),
                        (comentarios or "").strip(),
                    )

                    self.tabla_clientes.selectRow(fila)
                    return
    def editar_cliente_seleccionado(self):
        """Abre una ventana para modificar todos los datos del cliente."""

        fila = self.tabla_clientes.currentRow()

        if fila < 0:
            QMessageBox.warning(
                self,
                "Selecciona un cliente",
                "Selecciona primero al cliente que deseas editar.",
            )
            return

        item_id = self.tabla_clientes.item(fila, 0)

        if item_id is None:
            QMessageBox.warning(
                self,
                "Error",
                "No se pudo obtener la información del cliente.",
            )
            return

        cliente_id = int(item_id.text())

        # Se leen los datos ACTUALES desde la base de datos, no desde
        # lo que muestra la tabla.
        cliente = next(
            (
                c for c in listar_clientes()
                if int(c[0]) == cliente_id
            ),
            None,
        )

        if cliente is None:
            QMessageBox.warning(
                self,
                "Cliente no encontrado",
                "Este cliente ya no existe. Se actualizará la lista.",
            )
            self.actualizar_tabla_clientes()
            return

        actuales = tuple((dato or "").strip() for dato in cliente[1:])

        dialogo = DialogoEditarCliente(self, *actuales)

        if not dialogo.exec():
            return

        nuevos = dialogo.datos()

        if nuevos == actuales:
            QMessageBox.information(
                self,
                "Sin cambios",
                "No modificaste ningún dato del cliente.",
            )
            return

        try:
            actualizar_cliente(cliente_id, *nuevos)

        except Exception as error:
            QMessageBox.critical(
                self,
                "Error",
                f"No se pudo actualizar el cliente:\n{error}",
            )
            return

        nombre, telefono, correo, comentarios = nuevos

        try:
            self.actualizar_tabla_clientes()

            # Si esta ficha estaba cargada en el formulario, ponerla al
            # día para que no quede con los datos viejos.
            ficha = getattr(self, "ficha_cliente_cargada", None)

            if ficha is not None and ficha[0] == cliente_id:
                self.input_nombre_cliente.setText(nombre)
                self.input_telefono_cliente.setText(telefono)
                self.input_correo_cliente.setText(correo)
                self.input_comentarios_cliente.setText(comentarios)
                self.ficha_cliente_cargada = (
                    cliente_id, nombre, telefono, correo, comentarios,
                )

            # El nombre del cliente aparece también en reservas y pagos.
            self.actualizar_opciones_reserva()
            self.actualizar_tabla_reservas()
            self.actualizar_opciones_pago()
            self.actualizar_filtro_pagos()

            for numero in range(self.tabla_clientes.rowCount()):
                item = self.tabla_clientes.item(numero, 0)

                if item is not None and int(item.text()) == cliente_id:
                    self.tabla_clientes.selectRow(numero)
                    break

        except Exception as error:
            QMessageBox.warning(
                self,
                "Cliente actualizado",
                "Los datos se guardaron, pero no se pudieron refrescar "
                f"todas las pantallas ({type(error).__name__}). "
                "Cierra y abre la aplicación para verlas al día.",
            )
            return

        QMessageBox.information(
            self,
            "Cliente actualizado",
            f"Los datos de {nombre} se actualizaron correctamente.",
        )

    def editar_comentarios_cliente(self):
        fila = self.tabla_clientes.currentRow()

        if fila < 0:
            QMessageBox.warning(
                self,
                "Selecciona un cliente",
                "Selecciona primero al cliente que deseas editar."
            )
            return

        item_id = self.tabla_clientes.item(fila, 0)
        item_nombre = self.tabla_clientes.item(fila, 1)
        item_comentarios = self.tabla_clientes.item(fila, 4)

        if item_id is None or item_nombre is None:
            QMessageBox.warning(
                self,
                "Error",
                "No se pudo obtener la información del cliente."
            )
            return

        cliente_id = int(item_id.text())
        nombre = item_nombre.text()

        comentarios_actuales = ""
        if item_comentarios is not None:
            comentarios_actuales = item_comentarios.text()

        comentarios, aceptado = QInputDialog.getMultiLineText(
            self,
            "Editar comentarios",
            f"Comentarios de {nombre}:",
            comentarios_actuales
        )

        if not aceptado:
            return

        try:
            actualizar_comentarios_cliente(
                cliente_id,
                comentarios.strip()
            )

            self.actualizar_tabla_clientes()

            QMessageBox.information(
                self,
                "Comentarios actualizados",
                f"Los comentarios de {nombre} se actualizaron correctamente."
            )

        except Exception as error:
            QMessageBox.critical(
                self,
                "Error",
                f"No se pudieron actualizar los comentarios:\n{error}"
            )

    
    def eliminar_cliente_seleccionado(self):
        fila = self.tabla_clientes.currentRow()

        if fila < 0:
            QMessageBox.warning(
                self,
                "Selecciona un cliente",
                "Selecciona el cliente que deseas eliminar.",
            )
            return

        item_id = self.tabla_clientes.item(fila, 0)
        item_nombre = self.tabla_clientes.item(fila, 1)

        if item_id is None:
            return

        cliente_id = int(item_id.text())
        nombre = item_nombre.text() if item_nombre else "Sin nombre"

        respuesta = QMessageBox.question(
            self,
            "Confirmar eliminación",
            f"¿Deseas eliminar definitivamente al cliente "
            f"'{nombre}'?\n\n"
            "Esta acción no se puede deshacer. "
            "Si tiene reservas asociadas, no podrá eliminarse.",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if respuesta != QMessageBox.StandardButton.Yes:
            return

        try:
            eliminar_cliente_sin_reservas(cliente_id)

            self.actualizar_tabla_clientes()
            self.actualizar_opciones_reserva()

            QMessageBox.information(
                self,
                "Cliente eliminado",
                f"El cliente '{nombre}' se eliminó correctamente.",
            )

        except ValueError as error:
            QMessageBox.warning(
                self,
                "No se puede eliminar",
                str(error),
            )

        except Exception as error:
            QMessageBox.critical(
                self,
                "Error",
                f"No se pudo eliminar el cliente:\n{error}",
            )

    # --------------------------------------------------
    # ESPACIOS
    # --------------------------------------------------

   
    def crear_pagina_espacios(self):
        pagina = QWidget()
        layout = QVBoxLayout(pagina)

        layout.addWidget(self.crear_titulo("Administración de espacios"))

        formulario = QFormLayout()

        self.input_nombre_espacio = QLineEdit()
        self.input_descripcion_espacio = QLineEdit()

        self.input_nombre_espacio.setPlaceholderText("Nombre del espacio")
        self.input_descripcion_espacio.setPlaceholderText(
            "Descripción del espacio"
        )

        self.input_precio_espacio = SpinBoxSeleccionaTodo()
        self.input_precio_espacio.setRange(0, 2_000_000_000)
        self.input_precio_espacio.setSingleStep(10000)

        self.input_capacidad_espacio = SpinBoxSeleccionaTodo()
        self.input_capacidad_espacio.setRange(0, 100000)
        self.input_capacidad_espacio.setValue(0)
        self.input_capacidad_espacio.setSingleStep(1)

        self.fecha_evento_espacio = QDateEdit()
        self.fecha_evento_espacio.setCalendarPopup(True)
        self.fecha_evento_espacio.setDisplayFormat("dd/MM/yyyy")
        self.fecha_evento_espacio.setDate(QDate.currentDate())

        formulario.addRow("Nombre:", self.input_nombre_espacio)
        formulario.addRow("Descripción:", self.input_descripcion_espacio)
        formulario.addRow(
            "Valor por persona ($):", self.input_precio_espacio
        )
        formulario.addRow(
            "Capacidad máxima:", self.input_capacidad_espacio
        )
        formulario.addRow(
            "Fecha fija del evento:", self.fecha_evento_espacio
        )

        layout.addLayout(formulario)

        self.espacio_id_edicion = None

        boton_guardar = QPushButton("Guardar espacio nuevo")
        boton_guardar.setMinimumHeight(40)
        boton_guardar.clicked.connect(
            self.guardar_espacio_desde_formulario
        )
        layout.addWidget(boton_guardar)

        boton_cargar = QPushButton("Cargar seleccionado para editar")
        boton_cargar.setMinimumHeight(40)
        boton_cargar.clicked.connect(self.cargar_espacio_para_editar)
        layout.addWidget(boton_cargar)

        boton_actualizar = QPushButton("Actualizar espacio seleccionado")
        boton_actualizar.setMinimumHeight(40)
        boton_actualizar.clicked.connect(
            self.actualizar_espacio_seleccionado
        )
        layout.addWidget(boton_actualizar)

        boton_limpiar = QPushButton("Limpiar formulario")
        boton_limpiar.clicked.connect(self.limpiar_formulario_espacio)
        layout.addWidget(boton_limpiar)

        layout.addWidget(QLabel("Espacios registrados"))

        self.tabla_espacios = self.crear_tabla(
            [
                "ID",
                "Nombre",
                "Descripción",
                "Valor por persona",
                "Capacidad máxima",
                "Fecha del evento",
                "Activo",
            ]
        )

        layout.addWidget(self.tabla_espacios)

        boton_eliminar_espacio = QPushButton(
            "Cerrar y limpiar evento seleccionado"
        )
        boton_eliminar_espacio.setMinimumHeight(40)
        boton_eliminar_espacio.clicked.connect(
            self.eliminar_espacio_seleccionado
        )
        layout.addWidget(boton_eliminar_espacio)

        return pagina

    def limpiar_formulario_espacio(self):
        self.espacio_id_edicion = None
        self.input_nombre_espacio.clear()
        self.input_descripcion_espacio.clear()
        self.input_precio_espacio.setValue(0)
        self.input_capacidad_espacio.setValue(0)
        self.fecha_evento_espacio.setDate(QDate.currentDate())

    def guardar_espacio_desde_formulario(self):
        nombre = self.input_nombre_espacio.text().strip()
        descripcion = self.input_descripcion_espacio.text().strip()
        precio = self.input_precio_espacio.value()
        capacidad = self.input_capacidad_espacio.value()
        fecha_evento = self.fecha_evento_espacio.date().toString("yyyy-MM-dd")

        if not nombre:
            QMessageBox.warning(
                self,
                "Dato requerido",
                "Ingresa el nombre del espacio.",
            )
            return

        if precio <= 0:
            QMessageBox.warning(
                self,
                "Valor inválido",
                "El valor por persona debe ser mayor que cero.",
            )
            return

        if capacidad <= 0:
            QMessageBox.warning(
                self,
                "Capacidad requerida",
                "Ingresa una capacidad máxima mayor que cero.",
            )
            return

        try:
            guardar_espacio(nombre, descripcion, precio, capacidad, fecha_evento)

            QMessageBox.information(
                self,
                "Espacio guardado",
                "El espacio se guardó correctamente.",
            )

            self.limpiar_formulario_espacio()
            self.actualizar_tabla_espacios()
            self.actualizar_opciones_reserva()

        except Exception as error:
            QMessageBox.critical(
                self,
                "Error",
                f"No se pudo guardar el espacio:\n{error}",
            )

    def cargar_espacio_para_editar(self):
        fila = self.tabla_espacios.currentRow()

        if fila < 0:
            QMessageBox.warning(
                self,
                "Selecciona un espacio",
                "Selecciona un espacio de la tabla para editarlo.",
            )
            return

        item_id = self.tabla_espacios.item(fila, 0)

        if item_id is None:
            return

        espacio_id = int(item_id.text())
        espacios = listar_espacios()

        espacio = next(
            (e for e in espacios if int(e[0]) == espacio_id),
            None,
        )

        if espacio is None:
            QMessageBox.warning(
                self,
                "Espacio no encontrado",
                "No se pudo encontrar el espacio seleccionado.",
            )
            return

        (
            espacio_id,
            nombre,
            descripcion,
            precio,
            activo,
            capacidad,
            fecha_evento,
        ) = espacio

        self.espacio_id_edicion = espacio_id
        self.input_nombre_espacio.setText(nombre)
        self.input_descripcion_espacio.setText(descripcion or "")
        self.input_precio_espacio.setValue(int(precio))
        self.input_capacidad_espacio.setValue(int(capacidad))
        if fecha_evento:
            self.fecha_evento_espacio.setDate(
                QDate.fromString(fecha_evento, "yyyy-MM-dd")
            )
        else:
            self.fecha_evento_espacio.setDate(QDate.currentDate())

        if fecha_evento:
            aviso_fecha = "La fecha fija actual está cargada."
        else:
            aviso_fecha = (
                "Este espacio todavía no tiene una fecha fija guardada. "
                "Selecciona la fecha real del evento antes de actualizarlo."
            )

        QMessageBox.information(
            self,
            "Espacio cargado",
            f"Puedes editar los datos de '{nombre}'.\n\n"
            f"{aviso_fecha}\n\n"
            "Cuando termines, pulsa 'Actualizar espacio seleccionado'.",
        )

    def actualizar_espacio_seleccionado(self):
        if self.espacio_id_edicion is None:
            QMessageBox.warning(
                self,
                "Primero carga un espacio",
                "Selecciona un espacio de la tabla y pulsa "
                "'Cargar seleccionado para editar'.",
            )
            return

        nombre = self.input_nombre_espacio.text().strip()
        descripcion = self.input_descripcion_espacio.text().strip()
        precio = self.input_precio_espacio.value()
        capacidad = self.input_capacidad_espacio.value()
        fecha_evento = self.fecha_evento_espacio.date().toString("yyyy-MM-dd")

        if not nombre:
            QMessageBox.warning(
                self,
                "Dato requerido",
                "El nombre del espacio no puede estar vacío.",
            )
            return

        if precio <= 0:
            QMessageBox.warning(
                self,
                "Valor inválido",
                "El valor por persona debe ser mayor que cero.",
            )
            return

        if capacidad <= 0:
            QMessageBox.warning(
                self,
                "Capacidad requerida",
                "Configura una capacidad máxima mayor que cero.",
            )
            return

        try:
            actualizar_espacio(
                self.espacio_id_edicion,
                nombre,
                descripcion,
                precio,
                capacidad,
                fecha_evento,
            )

            QMessageBox.information(
                self,
                "Espacio actualizado",
                f"El espacio '{nombre}' se actualizó correctamente.",
            )

            self.limpiar_formulario_espacio()
            self.actualizar_tabla_espacios()
            self.actualizar_opciones_reserva()

        except Exception as error:
            QMessageBox.critical(
                self,
                "Error",
                f"No se pudo actualizar el espacio:\n{error}",
            )

    def actualizar_tabla_espacios(self):
        espacios = listar_espacios()
        self.tabla_espacios.setRowCount(len(espacios))

        for fila, espacio in enumerate(espacios):
            (
                espacio_id,
                nombre,
                descripcion,
                precio,
                activo,
                capacidad,
                fecha_evento,
            ) = espacio

            valores = [
                espacio_id,
                nombre,
                descripcion or "",
                formato_pesos(precio),
                capacidad if capacidad > 0 else "Por configurar",
                QDate.fromString(fecha_evento, "yyyy-MM-dd").toString("dd/MM/yyyy")
                if fecha_evento else "Por configurar",
                "Sí" if activo else "No",
            ]

            self.agregar_fila_tabla(self.tabla_espacios, fila, valores)

    
    def eliminar_espacio_seleccionado(self):
        fila = self.tabla_espacios.currentRow()

        if fila < 0:
            QMessageBox.warning(
                self,
                "Selecciona un evento",
                "Selecciona el evento que deseas cerrar y limpiar.",
            )
            return

        item_id = self.tabla_espacios.item(fila, 0)
        item_nombre = self.tabla_espacios.item(fila, 1)

        if item_id is None:
            return

        espacio_id = int(item_id.text())
        nombre = item_nombre.text() if item_nombre else "Sin nombre"

        respuesta = QMessageBox.question(
            self,
            "Confirmar cierre del evento",
            f"¿Deseas cerrar y limpiar el evento '{nombre}'?\n\n"
            "Si el evento tiene reservas, se archivarán sus datos y pagos "
            "en el historial, incluidas las reservas pendientes, "
            "confirmadas y canceladas. Después se eliminarán los registros "
            "operativos y el evento se eliminará por completo de la lista. "
            "Si no tiene reservas, se eliminará sin crear historial. "
            "Esta acción no se puede deshacer.",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if respuesta != QMessageBox.StandardButton.Yes:
            return

        try:
            cantidad = limpiar_evento_manualmente(espacio_id)

            self.actualizar_tabla_espacios()
            self.actualizar_opciones_reserva()
            self.actualizar_tabla_historial()

            if cantidad == 0:
                mensaje = (
                    f"El evento '{nombre}' se eliminó completamente "
                    "porque no tenía reservas."
                )
            else:
                mensaje = (
                    f"El evento '{nombre}' se cerró correctamente.\n"
                    f"Reservas archivadas: {cantidad}.\n"
                    "Los datos y pagos quedaron conservados en el historial."
                )

            QMessageBox.information(
                self,
                "Evento cerrado",
                mensaje,
            )

        except ValueError as error:
            QMessageBox.warning(
                self,
                "No se pudo limpiar el evento",
                str(error),
            )

        except Exception as error:
            QMessageBox.critical(
                self,
                "Error al limpiar el evento",
                f"No se pudo completar la limpieza:\n{error}",
            )



    # --------------------------------------------------
    # RESERVAS
    # --------------------------------------------------

    
    
    def crear_pagina_reservas(self):
        pagina = QWidget()
        layout = QVBoxLayout(pagina)

        layout.addWidget(
            self.crear_titulo("Administración de reservas")
        )

        formulario = QFormLayout()

        self.combo_cliente_reserva = QComboBox()
        self.combo_espacio_reserva = QComboBox()

        self.datos_espacios_reserva = {}

        self.fecha_reserva = QDateEdit()
        self.fecha_reserva.setCalendarPopup(True)
        self.fecha_reserva.setDisplayFormat("dd/MM/yyyy")
        self.fecha_reserva.setDate(QDate.currentDate())
        self.fecha_reserva.setEnabled(False)

        self.input_asistentes_reserva = SpinBoxSeleccionaTodo()
        self.input_asistentes_reserva.setRange(1, 100000)
        self.input_asistentes_reserva.setValue(1)

        self.input_total_reserva = SpinBoxSeleccionaTodo()
        self.input_total_reserva.setRange(0, 2_000_000_000)
        self.input_total_reserva.setSingleStep(10000)
        self.input_total_reserva.setEnabled(False)

        self.check_precio_manual = QCheckBox(
            "Modificar precio final manualmente"
        )

        self.label_detalle_espacio_reserva = QLabel(
            "Selecciona un espacio."
        )

        formulario.addRow(
            "Cliente:", self.combo_cliente_reserva
        )
        formulario.addRow(
            "Espacio:", self.combo_espacio_reserva
        )
        formulario.addRow(
            "Detalle del espacio:",
            self.label_detalle_espacio_reserva
        )
        formulario.addRow(
            "Fecha del evento:", self.fecha_reserva
        )
        formulario.addRow(
            "Cantidad de asistentes:",
            self.input_asistentes_reserva
        )
        formulario.addRow(
            "Monto total ($):", self.input_total_reserva
        )
        formulario.addRow("", self.check_precio_manual)

        layout.addLayout(formulario)

        self.combo_espacio_reserva.currentIndexChanged.connect(
            self.actualizar_calculo_total_reserva
        )
        self.input_asistentes_reserva.valueChanged.connect(
            self.actualizar_calculo_total_reserva
        )
        self.check_precio_manual.toggled.connect(
            self.input_total_reserva.setEnabled
        )
        self.check_precio_manual.toggled.connect(
            self.alternar_precio_manual
        )

        boton_guardar = QPushButton("Crear reserva")
        boton_guardar.setMinimumHeight(40)
        boton_guardar.clicked.connect(
            self.guardar_reserva_desde_formulario
        )
        layout.addWidget(boton_guardar)

        botones_estado = QHBoxLayout()

        boton_confirmar = QPushButton(
            "Confirmar reserva seleccionada"
        )
        boton_confirmar.setMinimumHeight(40)
        boton_confirmar.clicked.connect(
            lambda: self.cambiar_estado_reserva("confirmada")
        )

        boton_cancelar = QPushButton(
            "Cancelar reserva seleccionada"
        )
        boton_cancelar.setMinimumHeight(40)
        boton_cancelar.clicked.connect(
            lambda: self.cambiar_estado_reserva("cancelada")
        )

        botones_estado.addWidget(boton_confirmar)
        botones_estado.addWidget(boton_cancelar)
        layout.addLayout(botones_estado)

        boton_eliminar = QPushButton(
            "Eliminar reserva cancelada seleccionada"
        )
        boton_eliminar.setMinimumHeight(40)
        boton_eliminar.clicked.connect(
            self.eliminar_reserva_cancelada
        )
        layout.addWidget(boton_eliminar)

        layout.addWidget(QLabel("Reservas por espacio"))

        self.pestanas_reservas = QTabWidget()
        self.tablas_reservas = {}

        layout.addWidget(self.pestanas_reservas)

        return pagina

    def actualizar_opciones_reserva(self):
        self.combo_cliente_reserva.clear()

        for cliente in listar_clientes():
            cliente_id, nombre, telefono, correo, comentarios = cliente
            self.combo_cliente_reserva.addItem(
                f"{nombre} (ID {cliente_id})",
                cliente_id,
            )

        self.datos_espacios_reserva = {}
        self.combo_espacio_reserva.clear()

        for espacio in listar_espacios_activos():
            espacio_id, nombre, precio, capacidad_maxima, fecha_evento = espacio

            self.datos_espacios_reserva[espacio_id] = {
                "precio": precio,
                "capacidad": capacidad_maxima,
                "fecha_evento": fecha_evento,
            }

            if capacidad_maxima > 0:
                detalle_capacidad = (
                    f"capacidad: {capacidad_maxima} personas"
                )
            else:
                detalle_capacidad = "capacidad sin configurar"

            fecha_texto = (
                QDate.fromString(fecha_evento, "yyyy-MM-dd").toString("dd/MM/yyyy")
                if fecha_evento else "fecha por configurar"
            )
            texto = (
                f"{nombre} - {formato_pesos(precio)} por persona "
                f"({detalle_capacidad}; evento: {fecha_texto})"
            )

            self.combo_espacio_reserva.addItem(
                texto,
                espacio_id,
            )

        self.actualizar_calculo_total_reserva()

    def actualizar_calculo_total_reserva(self, *args):
        espacio_id = self.combo_espacio_reserva.currentData()
        asistentes = self.input_asistentes_reserva.value()

        datos = self.datos_espacios_reserva.get(espacio_id)

        if datos is None:
            self.label_detalle_espacio_reserva.setText(
                "Selecciona un espacio."
            )
            if not self.check_precio_manual.isChecked():
                self.input_total_reserva.setValue(0)
            return

        precio_persona = datos["precio"]
        capacidad = datos["capacidad"]
        fecha_evento = datos.get("fecha_evento")

        if fecha_evento:
            fecha_qdate = QDate.fromString(fecha_evento, "yyyy-MM-dd")
            if fecha_qdate.isValid():
                self.fecha_reserva.setDate(fecha_qdate)
        else:
            self.label_detalle_espacio_reserva.setText(
                f"Valor por persona: {formato_pesos(precio_persona)}. "
                "Debes configurar la fecha fija del evento en Espacios."
            )
            if not self.check_precio_manual.isChecked():
                self.input_total_reserva.setValue(precio_persona * asistentes)
            return

        if capacidad > 0:
            reservados = contar_asistentes_reservados(
                espacio_id,
                fecha_evento,
            )
            disponibles = max(0, capacidad - reservados)
            ocupacion = (
                f"Capacidad máxima: {capacidad} personas | "
                f"Ya reservados para esta fecha: {reservados} | "
                f"Cupos disponibles: {disponibles}"
            )
        else:
            ocupacion = (
                "Debes configurar la capacidad antes de reservar."
            )

        self.label_detalle_espacio_reserva.setText(
            f"Valor por persona: {formato_pesos(precio_persona)}. "
            f"{ocupacion}"
        )

        if not self.check_precio_manual.isChecked():
            total_calculado = precio_persona * asistentes
            self.input_total_reserva.setValue(total_calculado)

    def alternar_precio_manual(self, activado):
        if not activado:
            self.actualizar_calculo_total_reserva()

    def guardar_reserva_desde_formulario(self):
        cliente_id = self.combo_cliente_reserva.currentData()
        espacio_id = self.combo_espacio_reserva.currentData()
        datos_espacio = self.datos_espacios_reserva.get(espacio_id, {})
        fecha = datos_espacio.get("fecha_evento")
        monto_total = self.input_total_reserva.value()
        asistentes = self.input_asistentes_reserva.value()

        if cliente_id is None:
            QMessageBox.warning(
                self,
                "Sin clientes",
                "Primero debes registrar un cliente.",
            )
            return

        if espacio_id is None:
            QMessageBox.warning(
                self,
                "Sin espacios",
                "Primero debes registrar un espacio activo.",
            )
            return

        if not fecha:
            QMessageBox.warning(
                self,
                "Fecha sin configurar",
                "Primero configura la fecha fija de este evento en la sección Espacios.",
            )
            return

        if asistentes < 1:
            QMessageBox.warning(
                self,
                "Asistentes inválidos",
                "La reserva debe tener al menos un asistente.",
            )
            return

        if monto_total <= 0:
            QMessageBox.warning(
                self,
                "Monto inválido",
                "El monto total debe ser mayor que cero.",
            )
            return

        try:
            codigo = guardar_reserva(
                cliente_id,
                espacio_id,
                fecha,
                monto_total,
                asistentes,
            )

            QMessageBox.information(
                self,
                "Reserva creada",
                f"La reserva se creó correctamente.\n"
                f"Código: {codigo}",
            )

            self.actualizar_tabla_reservas()
            self.actualizar_opciones_pago()
            self.actualizar_resumen_general()
            self.actualizar_calculo_total_reserva()

        except Exception as error:
            QMessageBox.warning(
                self,
                "No se pudo crear la reserva",
                str(error),
            )


    
    def actualizar_tabla_reservas(self):
        reservas = listar_reservas()
        espacios = listar_espacios_activos()

        # Recordar qué pestaña estaba seleccionada
        pestana_anterior = self.pestanas_reservas.tabText(
        self.pestanas_reservas.currentIndex()
        ) if self.pestanas_reservas.count() > 0 else "Todas"

        self.pestanas_reservas.clear()
        self.tablas_reservas = {}

        encabezados = [
            "ID",
            "Código",
            "Cliente",
            "Espacio",
            "Fecha",
            "Asistentes",
            "Total",
            "Pagado",
            "Saldo pendiente",
            "Estado",
        ]

        # Crear una pestaña para todos los espacios
        tabla_todas = self.crear_tabla(encabezados)
        self.conectar_doble_clic_cliente(tabla_todas, 2)
        self.tablas_reservas["Todas"] = tabla_todas
        self.pestanas_reservas.addTab(tabla_todas, "Todas")

        # Crear una pestaña por cada espacio activo
        for espacio in espacios:
            espacio_id, nombre_espacio, precio, capacidad_maxima, fecha_evento = espacio

            tabla = self.crear_tabla(encabezados)
            self.conectar_doble_clic_cliente(tabla, 2)
            self.tablas_reservas[nombre_espacio] = tabla

            self.pestanas_reservas.addTab(tabla, nombre_espacio)

        # Distribuir las reservas en las tablas correspondientes
        reservas_por_tabla = {
            nombre: [] for nombre in self.tablas_reservas
        }

        for reserva in reservas:
            (
                reserva_id,
                codigo,
                cliente,
                espacio,
                fecha,
                asistentes,
                monto_total,
                total_pagado,
                estado,
                cliente_id,
            ) = reserva

            valores = [
                reserva_id,
                codigo,
                cliente,
                espacio,
                fecha,
                asistentes,
                formato_pesos(monto_total),
                formato_pesos(total_pagado),
                formato_pesos(monto_total - total_pagado),
                estado,
            ]

            datos_cliente = {
                "cliente_id": cliente_id,
                "nombre": cliente,
            }

            reservas_por_tabla["Todas"].append((valores, datos_cliente))

            if espacio in reservas_por_tabla:
                reservas_por_tabla[espacio].append((valores, datos_cliente))

        # Cargar las filas de cada tabla
        for nombre, tabla in self.tablas_reservas.items():
            filas = reservas_por_tabla[nombre]
            tabla.setRowCount(len(filas))

            for indice, (valores, datos_cliente) in enumerate(filas):
                self.agregar_fila_tabla(
                    tabla,
                    indice,
                    valores,
                )
                self.marcar_celda_cliente(tabla, indice, 2, datos_cliente)

        # Restaurar la pestaña anterior si sigue existiendo
        indice_anterior = self.pestanas_reservas.indexOf(
            self.tablas_reservas.get(pestana_anterior)
        )

        if indice_anterior >= 0:
            self.pestanas_reservas.setCurrentIndex(indice_anterior)
        else:
            self.pestanas_reservas.setCurrentIndex(0)

        
    
    def cambiar_estado_reserva(self, nuevo_estado):
        tabla = self.pestanas_reservas.currentWidget()

        if tabla is None:
            return

        fila = tabla.currentRow()

        if fila < 0:
            QMessageBox.warning(
                self,
                "Selecciona una reserva",
                "Selecciona una reserva de la pestaña actual.",
            )
            return

        item_id = tabla.item(fila, 0)

        if item_id is None:
            return

        reserva_id = int(item_id.text())

        accion = (
            "confirmar"
            if nuevo_estado == "confirmada"
            else "cancelar"
        )

        respuesta = QMessageBox.question(
            self,
            "Confirmar acción",
            f"¿Deseas {accion} la reserva seleccionada?",
        )

        if respuesta != QMessageBox.StandardButton.Yes:
            return

        try:
            actualizar_estado_reserva(reserva_id, nuevo_estado)

            self.actualizar_tabla_reservas()
            self.actualizar_opciones_pago()
            self.actualizar_resumen_general()
            self.actualizar_calculo_total_reserva()

            QMessageBox.information(
                self,
                "Estado actualizado",
                f"La reserva ahora está en estado: {nuevo_estado}.",
            )

        except Exception as error:
            QMessageBox.critical(
                self,
                "Error",
                f"No se pudo actualizar la reserva:\n{error}",
            )
    
    def eliminar_reserva_cancelada(self):
        tabla = self.pestanas_reservas.currentWidget()

        if tabla is None:
            return

        fila = tabla.currentRow()

        if fila < 0:
            QMessageBox.warning(
                self,
                "Selecciona una reserva",
                "Selecciona una reserva cancelada de la tabla actual.",
            )
            return

        item_id = tabla.item(fila, 0)

        if item_id is None:
            return

        reserva_id = int(item_id.text())
        item_codigo = tabla.item(fila, 1)
        item_cliente = tabla.item(fila, 2)
        item_estado = tabla.item(fila, 9)

        codigo = item_codigo.text() if item_codigo else ""
        cliente = item_cliente.text() if item_cliente else ""
        estado = item_estado.text().strip().lower() if item_estado else ""

        if estado != "cancelada":
            QMessageBox.warning(
                self,
                "Reserva no cancelada",
                "Solo puedes eliminar reservas cuyo estado sea "
                "'cancelada'.",
            )
            return

        respuesta = QMessageBox.question(
            self,
            "Confirmar eliminación",
            f"¿Eliminar definitivamente la reserva {codigo} "
            f"del cliente {cliente}?\n\n"
            "Esta acción no se puede deshacer. "
            "La ficha del cliente se conservará.",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if respuesta != QMessageBox.StandardButton.Yes:
            return

        try:
            eliminar_reserva_sin_pagos(reserva_id)

            self.actualizar_tabla_reservas()
            self.actualizar_opciones_pago()
            self.actualizar_resumen_general()
            self.actualizar_resumen_pagos()

            QMessageBox.information(
                self,
                "Reserva eliminada",
                f"La reserva {codigo} se eliminó correctamente.",
            )

        except ValueError as error:
            QMessageBox.warning(
                self,
                "No se puede eliminar",
                str(error),
            )

        except Exception as error:
            QMessageBox.critical(
                self,
                "Error",
                f"No se pudo eliminar la reserva:\n{error}",
            )


    # --------------------------------------------------
    # PAGOS
    # --------------------------------------------------
    def actualizar_resumen_pagos(self):
        total_reservado, total_pagado, saldo_pendiente, cantidad = (
            obtener_resumen_general()
        )

        self.label_total_reservado_pagos.setText(
            f"Total reservado: {formato_pesos(total_reservado)}"
        )

        self.label_total_pagado_pagos.setText(
            f"Total recibido: {formato_pesos(total_pagado)}"
        )

        self.label_saldo_pendiente_pagos.setText(
            f"Saldo pendiente: {formato_pesos(saldo_pendiente)}"
        )
    
    # --------------------------------------------------
    # HISTORIAL DE EVENTOS Y PAGOS
    # --------------------------------------------------

    def crear_pagina_historial(self):
        pagina = QWidget()
        layout = QVBoxLayout(pagina)

        layout.addWidget(
            self.crear_titulo("Historial de eventos")
        )

        descripcion = QLabel(
            "Consulta eventos archivados, sus datos y los pagos "
            "conservados. Este historial no se elimina al limpiar "
            "las reservas operativas."
        )
        descripcion.setWordWrap(True)
        layout.addWidget(descripcion)

        filtro_layout = QHBoxLayout()
        filtro_layout.addWidget(QLabel("Filtrar por espacio:"))

        self.combo_filtro_historial = QComboBox()
        self.combo_filtro_historial.addItem("Todos los espacios")
        self.combo_filtro_historial.currentIndexChanged.connect(
            self.actualizar_tabla_historial
        )
        filtro_layout.addWidget(self.combo_filtro_historial)

        boton_actualizar = QPushButton("Actualizar historial")
        boton_actualizar.clicked.connect(
            self.actualizar_historial_completo
        )
        filtro_layout.addWidget(boton_actualizar)

        layout.addLayout(filtro_layout)

        layout.addWidget(QLabel("Eventos archivados"))

        self.tabla_historial = self.crear_tabla(
            [
                "ID",
                "Código",
                "Cliente",
                "Espacio",
                "Fecha del evento",
                "Asistentes",
                "Monto total",
                "Total pagado",
                "Saldo pendiente",
                "Estado original",
                "Motivo",
                "Fecha de archivo",
            ]
        )
        self.tabla_historial.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.tabla_historial.itemSelectionChanged.connect(
            self.actualizar_tabla_pagos_historial
        )
        self.conectar_doble_clic_cliente(self.tabla_historial, 2)
        layout.addWidget(self.tabla_historial)

        layout.addWidget(QLabel("Pagos del evento seleccionado"))

        self.tabla_pagos_historial = self.crear_tabla(
            [
                "ID del pago original",
                "Monto",
                "Método",
                "Fecha del pago",
                "Cliente",
            ]
        )
        self.conectar_doble_clic_cliente(self.tabla_pagos_historial, 4)
        layout.addWidget(self.tabla_pagos_historial)

        return pagina

    def actualizar_historial_completo(self):
        espacio_seleccionado = (
            self.combo_filtro_historial.currentText()
            if hasattr(self, "combo_filtro_historial")
            else "Todos los espacios"
        )

        espacios = listar_espacios_historial()

        self.combo_filtro_historial.blockSignals(True)
        self.combo_filtro_historial.clear()
        self.combo_filtro_historial.addItem("Todos los espacios")
        self.combo_filtro_historial.addItems(espacios)

        indice = self.combo_filtro_historial.findText(
            espacio_seleccionado
        )
        if indice >= 0:
            self.combo_filtro_historial.setCurrentIndex(indice)

        self.combo_filtro_historial.blockSignals(False)

        self.actualizar_tabla_historial()

    def actualizar_tabla_historial(self, *args):
        if not hasattr(self, "tabla_historial"):
            return

        espacio = self.combo_filtro_historial.currentText()

        if espacio == "Todos los espacios":
            eventos = listar_historial_eventos()
        else:
            eventos = listar_historial_eventos(espacio)

        self.tabla_historial.setRowCount(len(eventos))
        self.tabla_pagos_historial.setRowCount(0)

        for fila, evento in enumerate(eventos):
            (
                evento_id,
                codigo,
                cliente,
                telefono,
                correo,
                espacio_nombre,
                fecha_evento,
                asistentes,
                monto_total,
                total_pagado,
                saldo,
                estado,
                motivo,
                eliminado_en,
            ) = evento

            valores = [
                evento_id,
                codigo,
                cliente,
                espacio_nombre,
                fecha_evento,
                asistentes,
                formato_pesos(monto_total),
                formato_pesos(total_pagado),
                formato_pesos(saldo),
                estado,
                motivo,
                eliminado_en,
            ]

            self.agregar_fila_tabla(
                self.tabla_historial,
                fila,
                valores,
            )

            self.marcar_celda_cliente(
                self.tabla_historial,
                fila,
                2,
                {
                    "cliente_id": None,
                    "nombre": cliente,
                    "telefono": telefono,
                    "correo": correo,
                },
            )

        self.tabla_historial.clearSelection()

    def actualizar_tabla_pagos_historial(self):
        if not hasattr(self, "tabla_pagos_historial"):
            return

        fila = self.tabla_historial.currentRow()

        if fila < 0:
            self.tabla_pagos_historial.setRowCount(0)
            return

        elemento_id = self.tabla_historial.item(fila, 0)

        if elemento_id is None:
            return

        evento_id = int(elemento_id.text())
        pagos = listar_pagos_historial(evento_id)

        # Cliente del evento seleccionado (nombre y datos para identificarlo).
        item_cliente = self.tabla_historial.item(fila, 2)
        nombre_cliente = (
            item_cliente.text() if item_cliente is not None else ""
        )
        datos_cliente = (
            item_cliente.data(Qt.ItemDataRole.UserRole)
            if item_cliente is not None
            else None
        )

        self.tabla_pagos_historial.setRowCount(len(pagos))

        for fila_pago, pago in enumerate(pagos):
            pago_original_id, monto, metodo, fecha_pago = pago

            valores = [
                pago_original_id
                if pago_original_id is not None
                else "No disponible",
                formato_pesos(monto),
                metodo or "No especificado",
                fecha_pago or "",
                nombre_cliente,
            ]

            self.agregar_fila_tabla(
                self.tabla_pagos_historial,
                fila_pago,
                valores,
            )

            if datos_cliente:
                self.marcar_celda_cliente(
                    self.tabla_pagos_historial,
                    fila_pago,
                    4,
                    datos_cliente,
                )
  
    def crear_pagina_pagos(self):
        pagina = QWidget()
        layout = QVBoxLayout(pagina)

        layout.addWidget(self.crear_titulo("Administración de pagos"))
                # Resumen financiero de todas las reservas.
        self.label_total_reservado_pagos = QLabel("Total reservado: $0")
        self.label_total_pagado_pagos = QLabel("Total recibido: $0")
        self.label_saldo_pendiente_pagos = QLabel("Saldo pendiente: $0")

        layout.addWidget(self.label_total_reservado_pagos)
        layout.addWidget(self.label_total_pagado_pagos)
        layout.addWidget(self.label_saldo_pendiente_pagos)

        self.actualizar_resumen_pagos()

        formulario = QFormLayout()

        self.combo_reserva_pago = QComboBox()

        self.label_saldo_pago = QLabel(
            "Saldo pendiente: $0"
        )

        self.input_monto_pago = QLineEdit()
        self.input_monto_pago.setPlaceholderText("Ej.: 50000")
        self.input_monto_pago.setMaxLength(12)

        self.combo_metodo_pago = QComboBox()
        self.combo_metodo_pago.addItems(
            ["Transferencia", "Efectivo", "Débito", "Crédito", "Otro"]
        )

        formulario.addRow("Reserva:", self.combo_reserva_pago)
        formulario.addRow("Saldo:", self.label_saldo_pago)
        formulario.addRow("Monto del pago:", self.input_monto_pago)
        formulario.addRow("Método de pago:", self.combo_metodo_pago)

        layout.addLayout(formulario)

        boton_guardar = QPushButton("Registrar pago")
        boton_guardar.setMinimumHeight(40)
        boton_guardar.clicked.connect(
            self.guardar_pago_desde_formulario
        )
        layout.addWidget(boton_guardar)

        
        layout.addWidget(QLabel("Historial de pagos"))

        filtro_evento_layout = QHBoxLayout()
        filtro_evento_layout.addWidget(QLabel("Filtrar por evento:"))

        self.combo_filtro_pagos = QComboBox()
        self.combo_filtro_pagos.addItem("Todos los eventos")
        self.combo_filtro_pagos.currentIndexChanged.connect(
            self.actualizar_tabla_pagos
        )
        filtro_evento_layout.addWidget(self.combo_filtro_pagos)

        boton_actualizar_pagos = QPushButton("Actualizar pagos")
        boton_actualizar_pagos.clicked.connect(
            self.actualizar_filtro_pagos
        )
        filtro_evento_layout.addWidget(boton_actualizar_pagos)

        layout.addLayout(filtro_evento_layout)


        self.tabla_pagos = self.crear_tabla(
            [
                "ID",
                "Código de reserva",
                "Cliente",
                "Evento / espacio",
                "Monto",
                "Método",
                "Fecha de pago",
            ]
        )
        self.conectar_doble_clic_cliente(self.tabla_pagos, 2)
        layout.addWidget(self.tabla_pagos)

        self.combo_reserva_pago.currentIndexChanged.connect(
            self.actualizar_saldo_pago
        )
        
        self.actualizar_filtro_pagos()

        return pagina

    def actualizar_opciones_pago(self):
        self.combo_reserva_pago.clear()

        for reserva in listar_reservas_para_pagos():
            (
                reserva_id,
                codigo,
                cliente,
                espacio,
                fecha,
                monto_total,
                total_pagado,
                saldo,
                estado,
            ) = reserva

            if estado == "cancelada" or saldo <= 0:
                continue

            texto = (
                f"{cliente} | {espacio} | "
                f"Saldo: {formato_pesos(saldo)} | "
                f"Reserva: {codigo}"
            )

            self.combo_reserva_pago.addItem(texto, reserva_id)

        self.actualizar_saldo_pago()

    def actualizar_saldo_pago(self, indice=None):
        reserva_id = self.combo_reserva_pago.currentData()

        if reserva_id is None:
            self.label_saldo_pago.setText(
                "No hay reservas con saldo pendiente."
            )
            return

        for reserva in listar_reservas_para_pagos():
            if reserva[0] == reserva_id:
                saldo = reserva[7]
                self.label_saldo_pago.setText(
                    f"Saldo pendiente: {formato_pesos(saldo)}"
                )
                return

        self.label_saldo_pago.setText("No se encontró el saldo.")

    def guardar_pago_desde_formulario(self):
        reserva_id = self.combo_reserva_pago.currentData()
        texto_monto = self.input_monto_pago.text().strip()
        metodo = self.combo_metodo_pago.currentText()

        if reserva_id is None:
            QMessageBox.warning(
                self,
                "Sin reserva",
                "No hay reservas disponibles con saldo pendiente.",
            )
            return

        if not texto_monto.isdigit():
            QMessageBox.warning(
                self,
                "Monto inválido",
                "Ingresa el monto usando solamente números.",
            )
            return

        monto = int(texto_monto)

        if monto <= 0:
            QMessageBox.warning(
                self,
                "Monto inválido",
                "El monto debe ser mayor que cero.",
            )
            return

        respuesta = QMessageBox.question(
            self,
            "Confirmar pago",
            f"¿Registrar un pago de {formato_pesos(monto)} "
            f"mediante {metodo}?",
        )

        if respuesta != QMessageBox.StandardButton.Yes:
            return

        try:
            confirmada_ahora = guardar_pago(reserva_id, monto, metodo)

            texto_pago = "El pago se guardó correctamente."

            if confirmada_ahora:
                texto_pago += (
                    "\n\nLa reserva quedó confirmada. Se enviará el "
                    "correo de confirmación al cliente."
                )

            QMessageBox.information(
                self,
                "Pago registrado",
                texto_pago,
            )

            if confirmada_ahora:
                self.iniciar_envio_correo_confirmacion(reserva_id)

            self.input_monto_pago.clear()
            self.actualizar_opciones_pago()
            self.actualizar_tabla_pagos()
            self.actualizar_tabla_reservas()
            self.actualizar_resumen_general()
            self.actualizar_resumen_pagos()
            

        except ValueError as error:
            QMessageBox.warning(
                self,
                "No se pudo registrar el pago",
                str(error),
            )

        except Exception as error:
            QMessageBox.critical(
                self,
                "Error",
                f"No se pudo guardar el pago:\n{error}",
            )

    
    def iniciar_envio_correo_confirmacion(self, reserva_id):
        """Envía el correo de confirmación sin congelar la ventana."""

        try:
            hilo = threading.Thread(
                target=self._tarea_correo_confirmacion,
                args=(reserva_id,),
                daemon=True,
            )
            hilo.start()

        except Exception as error:
            QMessageBox.warning(
                self,
                "Correo de confirmación",
                "El pago quedó guardado, pero no se pudo iniciar el "
                f"envío del correo ({type(error).__name__}).",
            )

    def _tarea_correo_confirmacion(self, reserva_id):
        """Corre en un hilo aparte (no toca la interfaz directamente)."""

        try:
            estado, texto = enviar_correo_confirmacion_automatico(
                reserva_id
            )

        except Exception as error:
            estado = "fallido"
            texto = (
                f"Ocurrió un error inesperado "
                f"({type(error).__name__})."
            )

        self._senales_correo_auto.resultado.emit(estado, texto)

    def _al_terminar_correo_automatico(self, estado, texto):
        """Se ejecuta en la ventana principal cuando termina el envío."""

        # Que el historial de la pantalla Correo muestre el resultado.
        self.pagina_correo.cargar_historial()

        if estado in ("enviado", "omitido"):
            self.statusBar().showMessage(texto, 15000)
            return

        QMessageBox.warning(
            self,
            "Correo de confirmación no enviado",
            "El pago y la confirmación de la reserva quedaron "
            "guardados, pero el correo no se pudo enviar:\n\n"
            f"{texto}\n\n"
            "El intento quedó registrado como fallido.",
        )

    def actualizar_filtro_pagos(self):
        seleccion_actual = self.combo_filtro_pagos.currentText()

        eventos = sorted({
            pago[3]
            for pago in listar_pagos()
            if pago[3]
        })

        self.combo_filtro_pagos.blockSignals(True)
        self.combo_filtro_pagos.clear()
        self.combo_filtro_pagos.addItem("Todos los eventos")
        self.combo_filtro_pagos.addItems(eventos)

        indice = self.combo_filtro_pagos.findText(seleccion_actual)
        if indice >= 0:
            self.combo_filtro_pagos.setCurrentIndex(indice)

        self.combo_filtro_pagos.blockSignals(False)
        self.actualizar_tabla_pagos()


    def actualizar_tabla_pagos(self, indice=None):
        pagos = listar_pagos()
        evento_seleccionado = self.combo_filtro_pagos.currentText()

        if evento_seleccionado != "Todos los eventos":
            pagos = [
                pago for pago in pagos
                if pago[3] == evento_seleccionado
            ]

        self.tabla_pagos.setRowCount(len(pagos))

        for fila, pago in enumerate(pagos):
            (
                pago_id,
                codigo,
                cliente,
                evento,
                monto,
                metodo,
                fecha,
                cliente_id,
                telefono_historico,
                correo_historico,
            ) = pago

            valores = [
                pago_id,
                codigo,
                cliente,
                evento,
                formato_pesos(monto),
                metodo or "No especificado",
                fecha,
            ]

            self.agregar_fila_tabla(self.tabla_pagos, fila, valores)

            self.marcar_celda_cliente(
                self.tabla_pagos,
                fila,
                2,
                {
                    "cliente_id": cliente_id,
                    "nombre": cliente,
                    "telefono": telefono_historico,
                    "correo": correo_historico,
                },
            )



# --------------------------------------------------
# INICIAR LA APLICACIÓNA
# --------------------------------------------------

if __name__ == "__main__":
    inicializar_base_datos()
    inicializar_tablas_correos()
    recuperar_envios_correo_interrumpidos()
    archivar_eventos_vencidos()

    app = QApplication(sys.argv)
    ventana = VentanaPrincipal()
    ventana.show()

    sys.exit(app.exec())
