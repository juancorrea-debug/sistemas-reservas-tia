# Sistema de reservas

Programa de escritorio para Windows que permite administrar clientes,
espacios, reservas y pagos de un negocio de eventos, y enviar correos a
los clientes.

Hecho con Python, PySide6 y SQLite.

## Instalación (para usar el programa)

No hace falta instalar Python ni nada más.

1. En la página del repositorio, entra a **Releases** y descarga el archivo
   `SistemaReservas_v1.0.0.zip` (o la versión más reciente).
2. Haz clic derecho sobre el `.zip` y elige **Extraer todo**. Extráelo en
   una carpeta fija, por ejemplo `C:\SistemaReservas`.
   No abras el programa desde dentro del `.zip`.
3. Abre la carpeta y haz doble clic en `SistemaReservas.exe`.
4. La primera vez, Windows puede mostrar el aviso **"Windows protegió su
   PC"**, porque el programa no está firmado digitalmente. Haz clic en
   **Más información** y luego en **Ejecutar de todas formas**.
5. Para tener un acceso directo en el escritorio: clic derecho sobre
   `SistemaReservas.exe` (en Windows 11, primero **Mostrar más opciones**)
   y luego **Enviar a → Escritorio (crear acceso directo)**.

La primera vez el programa abre vacío: crea solo su base de datos.

## Dónde se guardan los datos

Los datos (clientes, reservas, pagos) se guardan en esta carpeta:

```
%LOCALAPPDATA%\SistemaReservas
```

Para abrirla: presiona **Windows + R**, pega esa línea y presiona Enter.
Ahí está el archivo `reservas.db` y la carpeta `respaldos`.

- **Haz copias de esa carpeta con frecuencia** (pendrive o nube). Si el
  computador falla, es la única copia de los datos.
- Los datos son de cada usuario de Windows: hay que usar siempre el mismo
  usuario del computador.
- Al actualizar el programa, reemplaza solo la carpeta del programa
  (`C:\SistemaReservas`). Los datos no se tocan.
- Borrar la carpeta del programa **no** borra los datos.

## Correo

En la pantalla **Correo** se configura el correo remitente. Si usas Gmail,
necesitas una *contraseña de aplicación* de Google (no la contraseña normal
de la cuenta). La contraseña se guarda en el almacén de credenciales de
Windows de ese usuario, no en la base de datos ni en estos archivos.

Los correos se envían de verdad, por lo que se necesita conexión a internet.

## Para desarrolladores

Requisitos: Python 3.14 (el usado en el desarrollo) en Windows.

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

Mientras se programa, la base de datos queda en `database\reservas.db`
(no se sube a GitHub).

Para generar el ejecutable:

```
pip install pyinstaller
python construir_exe.py --sin-consola
```

El resultado queda en `dist\SistemaReservas\`. Sin `--sin-consola` se
genera una versión de prueba que muestra una ventana negra con los errores.

Probado en Windows 11.
