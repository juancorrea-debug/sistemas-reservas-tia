"""
Pantalla "Correo" de la aplicación (etapas 4 y 5).

Pestaña "Remitente": correo desde el que se envía, nombre visible,
contraseña de aplicación (se guarda en el almacén seguro de Windows,
nunca en la base de datos) y botón de correo de prueba.

Pestaña "Mensaje": asunto, mensaje, despedida y firma, con variables
automáticas, vista previa en vivo y aviso de variables mal escritas.

Pestaña "Historial": lista de los correos automáticos enviados a
clientes, con el motivo de los que fallaron y un botón para
reintentarlos.

Los correos a clientes se envían solos al confirmarse una reserva
(desde main.py); aquí solo se configuran, se prueban y se
reintentan los fallidos.
"""

import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from database.correos import (
    ErrorEnvioCorreo,
    PLANTILLA_ORIGINAL,
    TIPO_ABONO,
    TIPO_ANTICIPADA,
    TIPO_CONFIRMACION,
    TIPO_DEUDA_SALDADA,
    TIPO_RECORDATORIO_EVENTO,
    TIPO_RECORDATORIO_PAGO,
    VARIABLES_EJEMPLO,
    VARIABLES_VALIDAS,
    plantilla_original,
    variables_ejemplo,
    componer_correo,
    enviar_correo_confirmacion_automatico,
    enviar_correo_prueba,
    listar_envios_correo,
    ETIQUETAS_TIPO_ENVIO,
    calcular_recordatorios,
    listar_eventos_recordatorios,
    enviar_recordatorios_ahora,
    formatear_fecha,
    remitente_listo,
    recuperar_envios_correo_interrumpidos,
    guardar_plantilla,
    obtener_plantilla,
)
from database.correos_config import (
    ErrorAlmacenContrasena,
    correo_valido,
    formato_contrasena_aplicacion,
    guardar_configuracion_correo,
    guardar_contrasena,
    hay_contrasena_guardada,
    normalizar_contrasena,
    obtener_configuracion_correo,
)


class _Senales(QObject):
    """Avisos que el hilo de envío manda a la pantalla."""

    resultado = Signal(bool, str)
    reintento = Signal(str, str)
    recordatorios = Signal(object)


class PaginaCorreo(QWidget):

    def __init__(self):
        super().__init__()

        self._enviando = False
        self._reintentando = False
        self._enviando_recordatorios = False

        # Hilos de envío de recordatorios: la ventana principal espera
        # a que terminen si se intenta cerrar la aplicación.
        self._hilos_envio = []

        # Mensaje que se está editando en la pestaña "Mensaje".
        self._tipo_actual = TIPO_CONFIRMACION

        # El envío corre en un hilo aparte para no congelar la ventana.
        # Esta señal lleva el resultado de vuelta a la pantalla.
        self._senales = _Senales()
        self._senales.resultado.connect(self._al_terminar_prueba)
        self._senales.reintento.connect(self._al_terminar_reintento)
        self._senales.recordatorios.connect(
            self._al_terminar_recordatorios
        )

        layout = QVBoxLayout(self)

        titulo = QLabel("Correo")
        titulo.setObjectName("titulo_pagina")
        layout.addWidget(titulo)

        self.pestanas = QTabWidget()
        self.pestanas.addTab(self._crear_pestana_remitente(), "Remitente")
        self.pestanas.addTab(self._crear_pestana_mensaje(), "Mensaje")
        self.pestanas.addTab(
            self._crear_pestana_recordatorios(), "Recordatorios"
        )
        self.pestanas.addTab(
            self._crear_pestana_historial(), "Historial"
        )
        layout.addWidget(self.pestanas)

        # La lista de recordatorios se actualiza al abrir su pestaña.
        self.pestanas.currentChanged.connect(
            lambda _indice: self.cargar_recordatorios()
        )

        self.cargar_datos()

    # --------------------------------------------------
    # PESTAÑA: REMITENTE
    # --------------------------------------------------

    def _crear_pestana_remitente(self):
        pagina = QWidget()
        layout = QVBoxLayout(pagina)

        ayuda = QLabel(
            "Los correos automáticos a los clientes se envían desde "
            "esta cuenta.<br><br>"
            "<b>Si usas Gmail necesitas una contraseña de "
            "aplicación</b> (no la clave normal de tu correo):<br>"
            "1. Activa la verificación en dos pasos en tu cuenta de "
            "Google.<br>"
            "2. Entra a "
            "<a href=\"https://myaccount.google.com/apppasswords\">"
            "myaccount.google.com/apppasswords</a>.<br>"
            "3. Ponle un nombre (por ejemplo, Reservas) y pulsa "
            "Crear.<br>"
            "4. Copia el código de 16 letras y pégalo abajo."
        )
        ayuda.setTextFormat(Qt.TextFormat.RichText)
        ayuda.setOpenExternalLinks(True)
        ayuda.setWordWrap(True)
        layout.addWidget(ayuda)

        formulario = QFormLayout()

        self.campo_correo = QLineEdit()
        self.campo_correo.setPlaceholderText("ejemplo: micorreo@gmail.com")
        self.campo_correo.editingFinished.connect(
            self._actualizar_estado_contrasena
        )
        formulario.addRow("Correo desde el que se envía:", self.campo_correo)

        self.campo_nombre = QLineEdit()
        self.campo_nombre.setPlaceholderText(
            "Nombre que verá el cliente, por ejemplo: Eventos Mi Tía"
        )
        formulario.addRow("Nombre del remitente:", self.campo_nombre)

        fila_contrasena = QHBoxLayout()
        self.campo_contrasena = QLineEdit()
        self.campo_contrasena.setEchoMode(QLineEdit.EchoMode.Password)
        self.campo_contrasena.setPlaceholderText(
            "Déjala vacía para mantener la guardada"
        )
        self.campo_contrasena.textChanged.connect(
            self._al_cambiar_contrasena
        )
        self.check_mostrar = QCheckBox("Mostrar")
        self.check_mostrar.toggled.connect(self._cambiar_visibilidad)
        fila_contrasena.addWidget(self.campo_contrasena)
        fila_contrasena.addWidget(self.check_mostrar)
        formulario.addRow("Contraseña de aplicación:", fila_contrasena)

        layout.addLayout(formulario)

        self.etiqueta_caracteres = QLabel("")
        layout.addWidget(self.etiqueta_caracteres)

        self.etiqueta_contrasena = QLabel("")
        self.etiqueta_contrasena.setWordWrap(True)
        layout.addWidget(self.etiqueta_contrasena)

        # Ajustes del servidor: ocultos, porque Gmail es lo habitual.
        self.check_avanzado = QCheckBox(
            "Mostrar ajustes del servidor (solo si no usas Gmail)"
        )
        self.check_avanzado.toggled.connect(self._mostrar_avanzado)
        layout.addWidget(self.check_avanzado)

        self.contenedor_avanzado = QWidget()
        form_avanzado = QFormLayout(self.contenedor_avanzado)

        self.campo_servidor = QLineEdit()
        form_avanzado.addRow("Servidor SMTP:", self.campo_servidor)

        self.spin_puerto = QSpinBox()
        self.spin_puerto.setRange(1, 65535)
        form_avanzado.addRow("Puerto:", self.spin_puerto)

        self.combo_seguridad = QComboBox()
        self.combo_seguridad.addItems(["STARTTLS", "SSL"])
        form_avanzado.addRow("Seguridad:", self.combo_seguridad)

        self.contenedor_avanzado.setVisible(False)
        layout.addWidget(self.contenedor_avanzado)

        self.boton_guardar_remitente = QPushButton("Guardar configuración")
        self.boton_guardar_remitente.setMinimumHeight(40)
        self.boton_guardar_remitente.clicked.connect(
            self.guardar_configuracion
        )
        layout.addWidget(self.boton_guardar_remitente)

        # Correo de prueba.
        self.campo_destino_prueba = QLineEdit()
        self.campo_destino_prueba.setPlaceholderText(
            "Correo al que enviar la prueba (si lo dejas vacío, "
            "se envía al mismo remitente)"
        )
        layout.addWidget(self.campo_destino_prueba)

        self.boton_prueba = QPushButton("Enviar correo de prueba")
        self.boton_prueba.setMinimumHeight(40)
        self.boton_prueba.clicked.connect(self.enviar_prueba)
        layout.addWidget(self.boton_prueba)

        layout.addStretch()
        return pagina

    def _cambiar_visibilidad(self, mostrar):
        modo = (
            QLineEdit.EchoMode.Normal
            if mostrar
            else QLineEdit.EchoMode.Password
        )
        self.campo_contrasena.setEchoMode(modo)

    def _mostrar_avanzado(self, mostrar):
        self.contenedor_avanzado.setVisible(mostrar)

    def _al_cambiar_contrasena(self, texto):
        limpia = normalizar_contrasena(texto)

        if not limpia:
            self.etiqueta_caracteres.setText("")
            return

        if formato_contrasena_aplicacion(limpia):
            self.etiqueta_caracteres.setText(
                f"Caracteres: {len(limpia)}  ✔ formato correcto"
            )
        else:
            self.etiqueta_caracteres.setText(
                f"Caracteres: {len(limpia)}  (una contraseña de "
                f"aplicación de Google tiene 16 letras minúsculas)"
            )

    def _actualizar_estado_contrasena(self):
        correo = self.campo_correo.text().strip()

        if not correo_valido(correo):
            self.etiqueta_contrasena.setText(
                "Escribe un correo válido para ver si tiene "
                "contraseña guardada."
            )
            return

        try:
            hay = hay_contrasena_guardada(correo)
        except (ErrorAlmacenContrasena, ValueError) as error:
            self.etiqueta_contrasena.setText(str(error))
            return

        if hay:
            self.etiqueta_contrasena.setText(
                "✔ Hay una contraseña guardada para este correo. "
                "Déjala vacía para mantenerla."
            )
        else:
            self.etiqueta_contrasena.setText(
                "✖ Todavía no hay una contraseña guardada para este "
                "correo. Pégala arriba y guarda."
            )

    def guardar_configuracion(self, silencioso=False):
        """Guarda el remitente y, si se escribió, la contraseña.
        Devuelve True si todo se guardó."""

        # Cuando el botón "clicked" llama a esta función, pasa un
        # valor booleano; solo True explícito cuenta como silencioso.
        silencioso = silencioso is True

        correo = self.campo_correo.text().strip()
        nombre = self.campo_nombre.text().strip()
        servidor = self.campo_servidor.text().strip()
        puerto = self.spin_puerto.value()
        seguridad = self.combo_seguridad.currentText()
        nueva = normalizar_contrasena(self.campo_contrasena.text())

        if (
            nueva
            and "gmail" in servidor.lower()
            and not formato_contrasena_aplicacion(nueva)
        ):
            respuesta = QMessageBox.question(
                self,
                "La contraseña tiene un formato extraño",
                f"Una contraseña de aplicación de Google tiene 16 "
                f"letras minúsculas, y lo que escribiste tiene "
                f"{len(nueva)} caracteres. Es probable que esté mal "
                f"copiada.\n\n¿Guardarla de todas formas?",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )

            if respuesta != QMessageBox.StandardButton.Yes:
                return False

        try:
            guardar_configuracion_correo(
                correo, nombre, servidor, puerto, seguridad
            )

            if nueva:
                guardar_contrasena(correo, nueva)
                self.campo_contrasena.clear()

        except (ValueError, ErrorAlmacenContrasena) as error:
            QMessageBox.warning(self, "No se pudo guardar", str(error))
            return False

        self._actualizar_estado_contrasena()

        if not silencioso:
            QMessageBox.information(
                self,
                "Configuración guardada",
                "La configuración del remitente quedó guardada.\n\n"
                "Te recomiendo enviar un correo de prueba para "
                "comprobar que funciona.",
            )

        return True

    def enviar_prueba(self):
        if self._enviando:
            return

        if not self.guardar_configuracion(silencioso=True):
            return

        correo = self.campo_correo.text().strip()
        destino = self.campo_destino_prueba.text().strip() or correo

        if not correo_valido(destino):
            QMessageBox.warning(
                self,
                "Correo de prueba",
                "El correo al que se enviará la prueba no tiene un "
                "formato válido.",
            )
            return

        try:
            hay = hay_contrasena_guardada(correo)
        except (ErrorAlmacenContrasena, ValueError) as error:
            QMessageBox.warning(self, "Correo de prueba", str(error))
            return

        if not hay:
            QMessageBox.warning(
                self,
                "Correo de prueba",
                "Falta la contraseña de aplicación de este correo. "
                "Pégala en el campo de contraseña y vuelve a probar.",
            )
            return

        self._enviando = True
        self.boton_prueba.setEnabled(False)
        self.boton_prueba.setText("Enviando...")

        hilo = threading.Thread(
            target=self._tarea_prueba,
            args=(destino, self._tipo_actual),
            daemon=True,
        )
        hilo.start()

    def _tarea_prueba(self, destino, tipo=TIPO_CONFIRMACION):
        """Corre en un hilo aparte (no toca la interfaz directamente)."""

        try:
            enviar_correo_prueba(destino, tipo)
            ok = True
            texto = (
                f"El servidor de correo aceptó el mensaje de prueba "
                f"para {destino}.\n\n"
                f"Revisa su bandeja de entrada y también la carpeta "
                f"de spam. Que el servidor lo acepte no garantiza "
                f"que llegue a la bandeja del destinatario."
            )

        except (ErrorEnvioCorreo, ErrorAlmacenContrasena, ValueError) \
                as error:
            ok = False
            texto = str(error)

        except Exception as error:
            ok = False
            texto = (
                f"Ocurrió un error inesperado "
                f"({type(error).__name__})."
            )

        self._senales.resultado.emit(ok, texto)

    def _al_terminar_prueba(self, ok, texto):
        """Se ejecuta en la ventana principal cuando termina el envío."""

        self._enviando = False
        self.boton_prueba.setEnabled(True)
        self.boton_prueba.setText("Enviar correo de prueba")

        if ok:
            QMessageBox.information(self, "Correo de prueba", texto)
        else:
            QMessageBox.warning(
                self, "No se pudo enviar el correo de prueba", texto
            )

    # --------------------------------------------------
    # PESTAÑA: MENSAJE
    # --------------------------------------------------

    def _crear_pestana_mensaje(self):
        pagina = QWidget()
        layout = QVBoxLayout(pagina)

        fila_tipo = QHBoxLayout()
        fila_tipo.addWidget(QLabel("Mensaje a editar:"))

        self.combo_tipo_mensaje = QComboBox()
        self.combo_tipo_mensaje.addItem(
            "Pago total completado", TIPO_CONFIRMACION
        )
        self.combo_tipo_mensaje.addItem(
            "Confirmación anticipada", TIPO_ANTICIPADA
        )
        self.combo_tipo_mensaje.addItem(
            "Abono del 50 % (sin código)", TIPO_ABONO
        )
        self.combo_tipo_mensaje.addItem(
            "Recordatorio: aviso del evento", TIPO_RECORDATORIO_EVENTO
        )
        self.combo_tipo_mensaje.addItem(
            "Recordatorio: saldo pendiente", TIPO_RECORDATORIO_PAGO
        )
        self.combo_tipo_mensaje.addItem(
            "Deuda saldada (gracias por pagar)", TIPO_DEUDA_SALDADA
        )
        self.combo_tipo_mensaje.currentIndexChanged.connect(
            self._al_cambiar_tipo_mensaje
        )
        fila_tipo.addWidget(self.combo_tipo_mensaje)
        fila_tipo.addStretch()
        layout.addLayout(fila_tipo)

        self.explicacion_mensaje = QLabel("")
        self.explicacion_mensaje.setWordWrap(True)
        layout.addWidget(self.explicacion_mensaje)
        self._actualizar_explicacion_mensaje()

        formulario = QFormLayout()

        self.campo_asunto = QLineEdit()
        formulario.addRow("Asunto:", self.campo_asunto)

        self.campo_mensaje = QTextEdit()
        self.campo_mensaje.setAcceptRichText(False)
        self.campo_mensaje.setMinimumHeight(150)
        formulario.addRow("Mensaje principal:", self.campo_mensaje)

        self.campo_despedida = QTextEdit()
        self.campo_despedida.setAcceptRichText(False)
        self.campo_despedida.setMaximumHeight(60)
        formulario.addRow("Despedida:", self.campo_despedida)

        self.campo_firma = QTextEdit()
        self.campo_firma.setAcceptRichText(False)
        self.campo_firma.setMaximumHeight(70)
        formulario.addRow("Firma del negocio:", self.campo_firma)

        layout.addLayout(formulario)

        fila_variables = QHBoxLayout()
        fila_variables.addWidget(QLabel("Variable:"))

        self.combo_variables = QComboBox()
        self.combo_variables.addItems(
            [f"{{{nombre}}}" for nombre in VARIABLES_VALIDAS]
        )
        fila_variables.addWidget(self.combo_variables)

        boton_insertar = QPushButton("Insertar en el mensaje")
        boton_insertar.clicked.connect(self._insertar_variable)
        fila_variables.addWidget(boton_insertar)
        fila_variables.addStretch()
        layout.addLayout(fila_variables)

        layout.addWidget(QLabel("Vista previa (con datos de ejemplo):"))

        self.vista_previa = QTextEdit()
        self.vista_previa.setReadOnly(True)
        self.vista_previa.setMinimumHeight(140)
        layout.addWidget(self.vista_previa)

        self.etiqueta_advertencias = QLabel("")
        self.etiqueta_advertencias.setWordWrap(True)
        self.etiqueta_advertencias.setStyleSheet("color: #b00020;")
        layout.addWidget(self.etiqueta_advertencias)

        botones = QHBoxLayout()

        self.boton_guardar_mensaje = QPushButton("Guardar mensaje")
        self.boton_guardar_mensaje.setMinimumHeight(40)
        self.boton_guardar_mensaje.clicked.connect(self.guardar_mensaje)
        botones.addWidget(self.boton_guardar_mensaje)

        self.boton_restaurar = QPushButton("Restaurar mensaje original")
        self.boton_restaurar.setMinimumHeight(40)
        self.boton_restaurar.clicked.connect(self.restaurar_mensaje)
        botones.addWidget(self.boton_restaurar)

        layout.addLayout(botones)

        # La vista previa se actualiza sola mientras se escribe.
        self.campo_asunto.textChanged.connect(self._actualizar_vista_previa)
        self.campo_mensaje.textChanged.connect(self._actualizar_vista_previa)
        self.campo_despedida.textChanged.connect(
            self._actualizar_vista_previa
        )
        self.campo_firma.textChanged.connect(self._actualizar_vista_previa)

        return pagina

    def _leer_editor(self):
        return {
            "asunto": self.campo_asunto.text(),
            "mensaje": self.campo_mensaje.toPlainText(),
            "despedida": self.campo_despedida.toPlainText(),
            "firma": self.campo_firma.toPlainText(),
        }

    def _poner_en_editor(self, plantilla):
        self.campo_asunto.setText(plantilla["asunto"])
        self.campo_mensaje.setPlainText(plantilla["mensaje"])
        self.campo_despedida.setPlainText(plantilla["despedida"])
        self.campo_firma.setPlainText(plantilla["firma"])
        self._actualizar_vista_previa()

    def _actualizar_explicacion_mensaje(self):
        if self._tipo_actual == TIPO_ABONO:
            texto = (
                "Este es el correo que recibe el cliente cuando "
                "abona el 50 % o más de su reserva, sin haber "
                "pagado todavía el total. Se envía una sola vez "
                "y NO lleva el código de reserva: el código se "
                "envía cuando completa el pago. Las variables "
                "entre llaves, como {nombre_cliente}, se "
                "reemplazan por los datos reales de la reserva."
            )
        elif self._tipo_actual == TIPO_RECORDATORIO_EVENTO:
            texto = (
                "Este es el correo de recordatorio que recibe el cliente "
                "antes de su evento, enviado desde la pestaña "
                "Recordatorios cuando tú quieras (hasta el día del "
                "evento). Se envía "
                "una sola vez a las reservas confirmadas. Las variables "
                "entre llaves, como {nombre_cliente}, se reemplazan "
                "por los datos reales de la reserva."
            )
        elif self._tipo_actual == TIPO_RECORDATORIO_PAGO:
            texto = (
                "Este es el correo de recordatorio que recibe el cliente "
                "antes de su evento (hasta el día del evento) si "
                "todavía le falta pagar parte del "
                "total. Se envía una sola vez y NO se envía a las "
                "reservas con confirmación anticipada. No lleva el "
                "código de reserva: el código se envía cuando "
                "completa el pago. Las variables entre llaves, como "
                "{nombre_cliente}, se reemplazan por los datos reales "
                "de la reserva."
            )
        elif self._tipo_actual == TIPO_DEUDA_SALDADA:
            texto = (
                "Este es el correo que recibe el cliente cuando "
                "paga el saldo que debía: una reserva con "
                "confirmación anticipada que completa su pago, o "
                "una deuda que se paga después del evento. Se "
                "envía una sola vez y reemplaza al correo de pago "
                "total en esos casos. Las variables entre llaves, "
                "como {nombre_cliente}, se reemplazan por los "
                "datos reales de la reserva."
            )
        elif self._tipo_actual == TIPO_ANTICIPADA:
            texto = (
                "Este es el correo que recibe el cliente cuando su "
                "reserva se confirma con confirmación anticipada "
                "(confirmada aunque todavía deba un saldo). Las "
                "variables entre llaves, como {nombre_cliente}, se "
                "reemplazan por los datos reales de la reserva."
            )
        else:
            texto = (
                "Este es el correo que recibe el cliente cuando su "
                "reserva queda pagada completamente. Las variables "
                "entre llaves, como {nombre_cliente}, se reemplazan "
                "por los datos reales de la reserva."
            )

        self.explicacion_mensaje.setText(texto)

    @staticmethod
    def _normalizar_mensaje(plantilla):
        """Deja el mensaje como lo guardaría guardar_plantilla."""
        return {
            "asunto": " ".join((plantilla["asunto"] or "").split()),
            "mensaje": (plantilla["mensaje"] or "")
            .replace("\r\n", "\n").strip(),
            "despedida": (plantilla["despedida"] or "")
            .replace("\r\n", "\n").strip(),
            "firma": (plantilla["firma"] or "")
            .replace("\r\n", "\n").strip(),
        }

    def _editor_tiene_cambios(self):
        """True si lo escrito en el editor no coincide con lo guardado."""

        try:
            guardada = obtener_plantilla(self._tipo_actual)
        except Exception:
            return False

        return (
            self._normalizar_mensaje(self._leer_editor())
            != self._normalizar_mensaje(guardada)
        )

    def _volver_al_mensaje_actual(self):
        """Deja el selector en el mensaje que sigue en el editor."""

        self.combo_tipo_mensaje.blockSignals(True)
        self.combo_tipo_mensaje.setCurrentIndex(
            self.combo_tipo_mensaje.findData(self._tipo_actual)
        )
        self.combo_tipo_mensaje.blockSignals(False)

    def _al_cambiar_tipo_mensaje(self, indice):
        nuevo = self.combo_tipo_mensaje.itemData(indice)

        if nuevo == self._tipo_actual:
            return

        if self._editor_tiene_cambios():
            respuesta = QMessageBox.question(
                self,
                "Cambios sin guardar",
                "Hay cambios sin guardar en este mensaje. Si cambias "
                "de mensaje se perderán.\n\n"
                "¿Descartarlos y cambiar?",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )

            if respuesta != QMessageBox.StandardButton.Yes:
                self._volver_al_mensaje_actual()
                return

        try:
            plantilla = obtener_plantilla(nuevo)
        except Exception as error:
            QMessageBox.warning(
                self,
                "Correo",
                f"No se pudo leer el mensaje: {error}",
            )
            self._volver_al_mensaje_actual()
            return

        self._tipo_actual = nuevo
        self._actualizar_explicacion_mensaje()
        self._poner_en_editor(plantilla)

    def _insertar_variable(self):
        self.campo_mensaje.insertPlainText(
            self.combo_variables.currentText()
        )
        self.campo_mensaje.setFocus()

    def _actualizar_vista_previa(self, *_):
        # *_ : algunos campos avisan con el texto nuevo; no se usa.
        asunto, cuerpo, advertencias = componer_correo(
            self._leer_editor(), variables_ejemplo(self._tipo_actual)
        )

        self.vista_previa.setPlainText(f"Asunto: {asunto}\n\n{cuerpo}")

        if advertencias:
            self.etiqueta_advertencias.setText(
                "⚠ " + "\n⚠ ".join(advertencias)
            )
        else:
            self.etiqueta_advertencias.setText("")

    def guardar_mensaje(self):
        datos = self._leer_editor()

        try:
            guardar_plantilla(
                datos["asunto"],
                datos["mensaje"],
                datos["despedida"],
                datos["firma"],
                self._tipo_actual,
            )
        except ValueError as error:
            QMessageBox.warning(
                self, "No se pudo guardar el mensaje", str(error)
            )
            return

        QMessageBox.information(
            self,
            "Mensaje guardado",
            "El mensaje quedó guardado y se usará en los correos "
            "que se envíen desde ahora.",
        )

    def restaurar_mensaje(self):
        respuesta = QMessageBox.question(
            self,
            "Restaurar mensaje original",
            "Se cargará el mensaje original en el editor. No se "
            "guarda hasta que pulses \"Guardar mensaje\".\n\n"
            "¿Continuar?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if respuesta == QMessageBox.StandardButton.Yes:
            self._poner_en_editor(plantilla_original(self._tipo_actual))

    # --------------------------------------------------
    # CARGA INICIAL
    # --------------------------------------------------

    def cargar_datos(self):
        try:
            configuracion = obtener_configuracion_correo()
            plantilla = obtener_plantilla(self._tipo_actual)
        except Exception as error:
            QMessageBox.warning(
                self,
                "Correo",
                f"No se pudo leer la configuración de correo: {error}",
            )
            return

        self.campo_correo.setText(configuracion["correo_remitente"])
        self.campo_nombre.setText(configuracion["nombre_remitente"])
        self.campo_servidor.setText(configuracion["servidor_smtp"])
        self.spin_puerto.setValue(configuracion["puerto"])
        self.combo_seguridad.setCurrentText(configuracion["seguridad"])
        self._actualizar_estado_contrasena()

        self._poner_en_editor(plantilla)

    # --------------------------------------------------
    # PESTAÑA: RECORDATORIOS (un día antes del evento)
    # --------------------------------------------------

    def _crear_pestana_recordatorios(self):
        pagina = QWidget()
        layout = QVBoxLayout(pagina)

        self._cargando_eventos_recordatorios = False
        self._nombres_eventos_recordatorios = {}

        ayuda = QLabel(
            "Elige un evento y pulsa «Enviar recordatorios» para avisar "
            "a sus clientes cuando tú quieras (no hace falta esperar al "
            "día anterior). A quienes ya pagaron todo (o tienen "
            "confirmación anticipada) se les recuerda su evento. A "
            "quienes todavía les falta pagar se les recuerda su saldo "
            "pendiente y que recibirán su código de reserva al completar "
            "el pago. Cada recordatorio se envía una sola vez por "
            "reserva. Se puede enviar hasta el día del evento; desde el "
            "día siguiente ya no. No se envía nada solo: solo sale lo "
            "que tú confirmas."
        )
        ayuda.setWordWrap(True)
        layout.addWidget(ayuda)

        fila_evento = QHBoxLayout()
        fila_evento.addWidget(QLabel("Evento:"))

        self.combo_evento_recordatorios = QComboBox()
        self.combo_evento_recordatorios.currentIndexChanged.connect(
            self._al_cambiar_evento_recordatorios
        )
        fila_evento.addWidget(self.combo_evento_recordatorios, 1)

        layout.addLayout(fila_evento)

        self.etiqueta_fecha_recordatorios = QLabel("")
        layout.addWidget(self.etiqueta_fecha_recordatorios)

        encabezados = [
            "Recordatorio", "Reserva", "Cliente", "Correo del cliente",
            "Saldo", "¿Se envía?", "Detalle",
        ]

        self.tabla_recordatorios = QTableWidget()
        self.tabla_recordatorios.setColumnCount(len(encabezados))
        self.tabla_recordatorios.setHorizontalHeaderLabels(encabezados)
        self.tabla_recordatorios.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.tabla_recordatorios.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.tabla_recordatorios.setAlternatingRowColors(True)

        cabecera = self.tabla_recordatorios.horizontalHeader()
        cabecera.setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        cabecera.setSectionResizeMode(
            len(encabezados) - 1, QHeaderView.ResizeMode.Stretch
        )
        layout.addWidget(self.tabla_recordatorios)

        self.etiqueta_resumen_recordatorios = QLabel("")
        self.etiqueta_resumen_recordatorios.setWordWrap(True)
        layout.addWidget(self.etiqueta_resumen_recordatorios)

        fila_botones = QHBoxLayout()

        self.boton_actualizar_recordatorios = QPushButton(
            "Actualizar lista"
        )
        self.boton_actualizar_recordatorios.setMinimumHeight(40)
        self.boton_actualizar_recordatorios.clicked.connect(
            self.cargar_recordatorios
        )
        fila_botones.addWidget(self.boton_actualizar_recordatorios)

        self.boton_enviar_recordatorios = QPushButton(
            "Enviar recordatorios"
        )
        self.boton_enviar_recordatorios.setMinimumHeight(40)
        self.boton_enviar_recordatorios.setEnabled(False)
        self.boton_enviar_recordatorios.clicked.connect(
            self.enviar_recordatorios
        )
        fila_botones.addWidget(self.boton_enviar_recordatorios)

        layout.addLayout(fila_botones)

        self.cargar_recordatorios()
        return pagina

    @staticmethod
    def _contar_recordatorios(calculo):
        """Cuántos correos se enviarían: (evento, pago)."""

        en_evento = sum(
            1 for e in calculo["evento"] if e["accion"] == "enviar"
        )
        en_pago = sum(
            1 for e in calculo["pago"] if e["accion"] == "enviar"
        )

        return en_evento, en_pago

    @staticmethod
    def _texto_dias_evento(dias):
        if dias == 0:
            return "hoy"

        if dias == 1:
            return "mañana"

        return f"en {dias} días"

    def _evento_recordatorios_elegido(self):
        """(espacio_id, fecha) del evento elegido, o None si no hay."""

        clave = self.combo_evento_recordatorios.currentData()

        if not clave:
            return None

        try:
            espacio_id, fecha = str(clave).split("|", 1)
            return int(espacio_id), fecha

        except ValueError:
            return None

    def _al_cambiar_evento_recordatorios(self, *_):
        if self._cargando_eventos_recordatorios:
            return

        self._mostrar_recordatorios_del_evento()

    def cargar_recordatorios(self, *_):
        """Actualiza la lista de eventos y los recordatorios del elegido."""

        try:
            eventos = listar_eventos_recordatorios()

        except Exception as error:
            self.etiqueta_fecha_recordatorios.setText(
                f"No se pudo revisar la lista: {error}"
            )
            self.boton_enviar_recordatorios.setEnabled(False)
            return

        anterior = self.combo_evento_recordatorios.currentData()

        self._cargando_eventos_recordatorios = True
        self._nombres_eventos_recordatorios = {}

        try:
            self.combo_evento_recordatorios.clear()

            for evento in eventos:
                clave = f"{evento['espacio_id']}|{evento['fecha_evento']}"
                self._nombres_eventos_recordatorios[clave] = evento["nombre"]

                texto = (
                    f"{evento['nombre']} - "
                    f"{formatear_fecha(evento['fecha_evento'])} "
                    f"({self._texto_dias_evento(evento['dias'])}) - "
                    f"{evento['por_enviar']} por enviar"
                )
                self.combo_evento_recordatorios.addItem(texto, clave)

            if eventos:
                indice = self.combo_evento_recordatorios.findData(anterior)
                self.combo_evento_recordatorios.setCurrentIndex(
                    indice if indice >= 0 else 0
                )

        finally:
            self._cargando_eventos_recordatorios = False

        self._mostrar_recordatorios_del_evento()

    def _mostrar_recordatorios_del_evento(self):
        """Muestra a quién le tocaría cada recordatorio (no envía)."""

        elegido = self._evento_recordatorios_elegido()

        if elegido is None:
            self.tabla_recordatorios.setRowCount(0)
            self.etiqueta_fecha_recordatorios.setText("")
            self.etiqueta_resumen_recordatorios.setText(
                "No hay eventos con reservas para enviar recordatorios. "
                "Los eventos aparecen aquí hasta el día en que se hacen."
            )
            self.boton_enviar_recordatorios.setText("Enviar recordatorios")
            self.boton_enviar_recordatorios.setEnabled(False)
            return

        espacio_id, fecha = elegido

        try:
            calculo = calcular_recordatorios(
                fecha,
                reintentar_fallidos=True,
                espacio_id=espacio_id,
            )

        except Exception as error:
            self.etiqueta_fecha_recordatorios.setText(
                f"No se pudo revisar la lista: {error}"
            )
            self.boton_enviar_recordatorios.setEnabled(False)
            return

        self.etiqueta_fecha_recordatorios.setText(
            f"Fecha del evento: {formatear_fecha(calculo['fecha_evento'])}"
        )

        filas = (
            calculo["evento"]
            + calculo["pago"]
            + calculo["sin_recordatorio"]
        )

        self.tabla_recordatorios.setRowCount(len(filas))

        for numero, e in enumerate(filas):
            if e["tipo"]:
                tipo_texto = ETIQUETAS_TIPO_ENVIO.get(e["tipo"], e["tipo"])
            else:
                tipo_texto = "Ninguno"

            valores = [
                tipo_texto,
                e["codigo"],
                e["cliente"],
                e["correo"] or "Sin correo",
                f"{e['saldo']:,.0f}".replace(",", "."),
                "Sí" if e["accion"] == "enviar" else "No",
                e["motivo"],
            ]

            for columna, valor in enumerate(valores):
                item = QTableWidgetItem(str(valor))
                item.setToolTip(str(valor))
                self.tabla_recordatorios.setItem(numero, columna, item)

        en_evento, en_pago = self._contar_recordatorios(calculo)
        total = en_evento + en_pago
        no_se_envian = len(filas) - total

        if total:
            self.etiqueta_resumen_recordatorios.setText(
                f"Se enviarán {total} correo(s): {en_evento} de aviso "
                f"del evento y {en_pago} de saldo pendiente. "
                f"No se enviarán {no_se_envian} (ver «Detalle»)."
            )
        elif filas:
            self.etiqueta_resumen_recordatorios.setText(
                "No hay recordatorios por enviar para este evento (ver "
                "«Detalle» de cada reserva)."
            )
        else:
            self.etiqueta_resumen_recordatorios.setText(
                "Este evento no tiene reservas para recordar."
            )

        self.boton_enviar_recordatorios.setText(
            f"Enviar recordatorios de este evento ({total})"
            if total else "Enviar recordatorios"
        )
        self.boton_enviar_recordatorios.setEnabled(
            total > 0 and not self._enviando_recordatorios
        )

    def enviar_recordatorios(self):
        """Pide confirmación y envía los recordatorios en un hilo."""

        if self._enviando_recordatorios:
            return

        elegido = self._evento_recordatorios_elegido()

        if elegido is None:
            QMessageBox.information(
                self,
                "Recordatorios",
                "No hay ningún evento elegido.",
            )
            return

        espacio_id, fecha = elegido
        clave = f"{espacio_id}|{fecha}"
        nombre_evento = self._nombres_eventos_recordatorios.get(
            clave, "el evento"
        )

        try:
            calculo = calcular_recordatorios(
                fecha,
                reintentar_fallidos=True,
                espacio_id=espacio_id,
            )

        except Exception as error:
            QMessageBox.warning(
                self,
                "Recordatorios",
                f"No se pudo revisar la lista: {error}",
            )
            return

        en_evento, en_pago = self._contar_recordatorios(calculo)
        total = en_evento + en_pago

        if total == 0:
            QMessageBox.information(
                self,
                "Recordatorios",
                "No hay recordatorios por enviar para este evento. Si el "
                "día del evento ya pasó, ya no se pueden enviar.",
            )
            self.cargar_recordatorios()
            return

        listo, motivo = remitente_listo()

        if not listo:
            QMessageBox.warning(
                self,
                "Recordatorios",
                f"{motivo}\n\nConfigúralo en la pestaña Remitente.",
            )
            return

        respuesta = QMessageBox.question(
            self,
            "Enviar recordatorios",
            f"Se enviarán {total} correo(s) para el evento "
            f"«{nombre_evento}» del "
            f"{formatear_fecha(calculo['fecha_evento'])}:\n\n"
            f"- {en_evento} de aviso del evento\n"
            f"- {en_pago} de saldo pendiente\n\n"
            "¿Enviar ahora?",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if respuesta != QMessageBox.StandardButton.Yes:
            return

        self._enviando_recordatorios = True
        self.boton_enviar_recordatorios.setEnabled(False)
        self.boton_enviar_recordatorios.setText("Enviando...")

        try:
            hilo = threading.Thread(
                target=self._tarea_recordatorios,
                args=(calculo["fecha_evento"], espacio_id),
                daemon=True,
            )
            hilo.start()

            # Se recuerda el hilo para esperar a que termine si se
            # intenta cerrar la aplicación mientras se envía.
            self._hilos_envio = [
                h for h in self._hilos_envio if h.is_alive()
            ]
            self._hilos_envio.append(hilo)

        except Exception as error:
            self._enviando_recordatorios = False
            self.cargar_recordatorios()
            QMessageBox.warning(
                self,
                "Recordatorios",
                f"No se pudo iniciar el envío: {error}",
            )

    def _tarea_recordatorios(self, fecha, espacio_id):
        """Corre en un hilo aparte (no toca la interfaz directamente)."""

        try:
            resultado = enviar_recordatorios_ahora(fecha, espacio_id)

        except Exception as error:
            resultado = {
                "error": (
                    "Ocurrió un error inesperado al enviar "
                    f"({type(error).__name__})."
                )
            }

        self._senales.recordatorios.emit(resultado)

    def _al_terminar_recordatorios(self, resultado):
        """Se ejecuta en la ventana al terminar el envío."""

        self._enviando_recordatorios = False

        self.cargar_historial()
        self.cargar_recordatorios()

        if resultado.get("error"):
            QMessageBox.warning(
                self, "Recordatorios", resultado["error"]
            )
            return

        if resultado.get("sin_remitente"):
            QMessageBox.warning(
                self,
                "Recordatorios",
                f"{resultado['sin_remitente']}\n\n"
                "No se envió ningún correo.",
            )
            return

        enviados = resultado.get("enviados", [])
        fallidos = resultado.get("fallidos", [])

        if fallidos:
            lineas = [
                f"- {f['codigo']} ({f['cliente']}): {f['texto']}"
                for f in fallidos[:5]
            ]

            if len(fallidos) > 5:
                lineas.append(f"... y {len(fallidos) - 5} más.")

            QMessageBox.warning(
                self,
                "Recordatorios",
                f"Se enviaron {len(enviados)} recordatorio(s), pero "
                "estos no se pudieron enviar:\n\n"
                + "\n".join(lineas)
                + "\n\nQuedaron como Fallidos en el Historial. Corrige "
                "el problema (por ejemplo, el correo del cliente) y "
                "vuelve a pulsar «Enviar recordatorios»: solo se "
                "reenviarán los que fallaron o faltan.",
            )

        elif enviados:
            QMessageBox.information(
                self,
                "Recordatorios",
                f"Se enviaron {len(enviados)} recordatorio(s).",
            )

        else:
            QMessageBox.information(
                self,
                "Recordatorios",
                "No se envió ningún correo: la información de las "
                "reservas cambió mientras tanto (o el día del evento "
                "ya pasó).",
            )

    # --------------------------------------------------
    # PESTAÑA: HISTORIAL DE ENVÍOS
    # --------------------------------------------------

    def _crear_pestana_historial(self):
        pagina = QWidget()
        layout = QVBoxLayout(pagina)

        ayuda = QLabel(
            "Aquí aparece cada correo automático de confirmación. Si un "
            "envío falló, corrige el problema (por ejemplo, el correo "
            "del cliente en la sección Clientes) y usa «Reintentar "
            "envío seleccionado»."
        )
        ayuda.setWordWrap(True)
        layout.addWidget(ayuda)

        encabezados = [
            "Fecha", "Reserva", "Tipo de correo", "Cliente",
            "Correo del cliente", "Estado", "Detalle",
        ]

        self.tabla_historial = QTableWidget()
        self.tabla_historial.setColumnCount(len(encabezados))
        self.tabla_historial.setHorizontalHeaderLabels(encabezados)
        self.tabla_historial.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        self.tabla_historial.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.tabla_historial.setSelectionMode(
            QTableWidget.SelectionMode.SingleSelection
        )
        self.tabla_historial.setAlternatingRowColors(True)

        cabecera = self.tabla_historial.horizontalHeader()
        cabecera.setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        cabecera.setSectionResizeMode(
            len(encabezados) - 1, QHeaderView.ResizeMode.Stretch
        )

        self.tabla_historial.itemSelectionChanged.connect(
            self._actualizar_boton_reintentar
        )
        layout.addWidget(self.tabla_historial)

        self.etiqueta_historial = QLabel("")
        layout.addWidget(self.etiqueta_historial)

        fila_botones = QHBoxLayout()

        self.boton_actualizar_historial = QPushButton("Actualizar lista")
        self.boton_actualizar_historial.setMinimumHeight(40)
        self.boton_actualizar_historial.clicked.connect(
            self.cargar_historial
        )
        fila_botones.addWidget(self.boton_actualizar_historial)

        self.boton_reintentar = QPushButton(
            "Reintentar envío seleccionado"
        )
        self.boton_reintentar.setMinimumHeight(40)
        self.boton_reintentar.setEnabled(False)
        self.boton_reintentar.clicked.connect(self.reintentar_envio)
        fila_botones.addWidget(self.boton_reintentar)

        layout.addLayout(fila_botones)

        self.cargar_historial()
        return pagina

    def showEvent(self, evento):
        """Cada vez que se muestra la pantalla, la lista se actualiza."""
        super().showEvent(evento)
        self.cargar_historial()
        self.cargar_recordatorios()

    def cargar_historial(self, *_):
        try:
            # Libera envíos que quedaron "pendiente" por un cierre
            # inesperado de la aplicación.
            recuperar_envios_correo_interrumpidos()
            envios = listar_envios_correo()

        except Exception as error:
            self.etiqueta_historial.setText(
                f"No se pudo leer el historial: {error}"
            )
            return

        self.tabla_historial.setRowCount(len(envios))

        for fila, envio in enumerate(envios):
            valores = [
                envio["fecha"],
                envio["codigo_reserva"],
                envio["tipo_texto"],
                envio["cliente_nombre"],
                envio["destinatario"],
                envio["estado_texto"],
                envio["error"],
            ]

            for columna, valor in enumerate(valores):
                item = QTableWidgetItem(str(valor))
                item.setToolTip(str(valor))
                self.tabla_historial.setItem(fila, columna, item)

            self.tabla_historial.item(fila, 0).setData(
                Qt.ItemDataRole.UserRole,
                {
                    "id": envio["id"],
                    "reserva_id": envio["reserva_id"],
                    "codigo_reserva": envio["codigo_reserva"],
                    "estado": envio["estado"],
                    "tipo": envio["tipo"],
                },
            )

        if envios:
            self.etiqueta_historial.setText(
                f"Se muestran los últimos {len(envios)} envíos."
            )
        else:
            self.etiqueta_historial.setText(
                "Todavía no hay envíos registrados."
            )

        self._actualizar_boton_reintentar()

    def _envio_seleccionado(self):
        """Datos del envío elegido en la tabla, o None si no hay."""

        filas = self.tabla_historial.selectionModel().selectedRows()

        if not filas:
            return None

        item = self.tabla_historial.item(filas[0].row(), 0)

        if item is None:
            return None

        return item.data(Qt.ItemDataRole.UserRole)

    def _actualizar_boton_reintentar(self):
        envio = self._envio_seleccionado()

        self.boton_reintentar.setEnabled(
            bool(envio)
            and envio["estado"] == "fallido"
            and not self._reintentando
        )

    def reintentar_envio(self):
        if self._reintentando:
            return

        envio = self._envio_seleccionado()

        if not envio or envio["estado"] != "fallido":
            QMessageBox.information(
                self,
                "Reintentar envío",
                "Selecciona en la lista un envío con estado Fallido.",
            )
            return

        if envio["reserva_id"] is None:
            QMessageBox.information(
                self,
                "Reintentar envío",
                "Esta reserva ya no existe, así que no se puede "
                "reintentar.",
            )
            return

        if envio.get("tipo") in (
            TIPO_RECORDATORIO_EVENTO,
            TIPO_RECORDATORIO_PAGO,
        ):
            QMessageBox.information(
                self,
                "Reintentar envío",
                "Los recordatorios se reintentan desde la pestaña "
                "Recordatorios: corrige el problema y pulsa «Enviar "
                "recordatorios» otra vez (solo se reenviarán los que "
                "fallaron o faltan).",
            )
            return

        respuesta = QMessageBox.question(
            self,
            "Reintentar envío",
            "¿Reintentar el correo de confirmación de la reserva "
            f"{envio['codigo_reserva']}?\n\n"
            "Se enviará al correo que el cliente tiene registrado "
            "ahora.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )

        if respuesta != QMessageBox.StandardButton.Yes:
            return

        self._reintentando = True
        self.boton_reintentar.setEnabled(False)
        self.boton_reintentar.setText("Enviando...")

        try:
            hilo = threading.Thread(
                target=self._tarea_reintento,
                args=(envio["reserva_id"],),
                daemon=True,
            )
            hilo.start()

        except Exception as error:
            self._reintentando = False
            self.boton_reintentar.setText("Reintentar envío seleccionado")
            self._actualizar_boton_reintentar()
            QMessageBox.warning(
                self,
                "Reintentar envío",
                "No se pudo iniciar el envío "
                f"({type(error).__name__}).",
            )

    def _tarea_reintento(self, reserva_id):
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

        self._senales.reintento.emit(estado, texto)

    def _al_terminar_reintento(self, estado, texto):
        self._reintentando = False
        self.boton_reintentar.setText("Reintentar envío seleccionado")
        self.cargar_historial()

        if estado == "enviado":
            QMessageBox.information(self, "Correo enviado", texto)
        elif estado == "omitido":
            QMessageBox.information(self, "No se envió", texto)
        else:
            QMessageBox.warning(
                self, "No se pudo enviar el correo", texto
            )
