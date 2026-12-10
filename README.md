# CRUD-INAHER

Sistema de pedidos, designación diaria, envíos, vulcanizado y eficiencia de INAHER, hecho con Django 5.2 y MySQL 8.

---

## 🚀 Requisitos Previos

- Python 3.14
- MySQL 8
- Pip y Git

---

## 🛠️ Instalación y Puesta en Marcha

### 1. Clonar el repositorio y entrar al proyecto
```bash
git clone <URL_DEL_REPOSITORIO>
cd CRUD/CRUD-INAHER
```

### 2. Crear y activar el entorno virtual

- **En macOS / Linux:**
  ```bash
  python3 -m venv venv
  source venv/bin/activate
  ```

- **En Windows (PowerShell):**
  ```powershell
  python -m venv venv
  .\venv\Scripts\Activate.ps1
  ```
  *(Si da error de ejecución de scripts en PowerShell, ejecuta primero: `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`)*

- **En Windows (CMD):**
  ```cmd
  python -m venv venv
  .\venv\Scripts\activate.bat
  ```

### 3. Instalar dependencias
```bash
pip install -r requirements.txt -r requirements-dev.txt
pre-commit install
```
`requirements-dev.txt` trae `ruff` y `pre-commit`: revisan el código antes de cada commit.

### 4. Base de datos MySQL 8 y archivo `.env`
1. Crea la base una sola vez, en MySQL Workbench o en la consola `mysql -u root -p`:
   ```sql
   CREATE DATABASE inaher CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
   ```
2. Copia `.env.example` como `.env` y escribe tu contraseña de MySQL. El `.env` no se sube a git.
   - En tu máquina deja `DJANGO_DEBUG=1`.
   - Sin esa línea, DEBUG queda apagado y Django pide `DJANGO_SECRET_KEY`.
3. Aplica las migraciones:
   ```bash
   python manage.py migrate
   ```
4. Solo si tenías datos en la base SQLite de antes, cópialos a MySQL. Esto borra lo que haya en MySQL; el archivo SQLite no se toca:
   ```bash
   python manage.py copiar_desde_sqlite db.sqlite3 --si
   ```

Las pruebas (`python manage.py test`) crean y borran solas una base `test_inaher`, así que el usuario de MySQL necesita permiso para crear bases.

### 5. Ejecutar el servidor
```bash
python manage.py runserver
```

El proyecto estará disponible en: [http://127.0.0.1:8000/](http://127.0.0.1:8000/)

---

## 🔄 Después de cada `git pull`
Corre el script de actualización. Hace `git pull`, instala dependencias, saca un respaldo, corre `migrate` y luego `check`:
```powershell
.\scripts\actualizar.ps1
```
Si se te olvida `migrate`, las pantallas truenan con «columna desconocida».

## 🌿 Cómo trabajamos en equipo
- **Una rama por cambio:** `git switch -c envios/fotos-galeria`. Nada directo a `main`.
- **Pull Request con un revisor** del equipo antes de unir a `main`.
- **GitHub Actions** corre `ruff`, `makemigrations --check` y todas las pruebas en cada push. No se une un PR en rojo.
- **Mensajes de commit** con el módulo y qué cambió, por ejemplo:
  - `Envíos: la foto se puede subir de la galería`
  - `Designación: Pasar a mañana respeta las ✓`
- **Nunca se suben:** `.env`, bases `*.sqlite3`, respaldos, `.zip` ni volcados `.sql`. El `.gitignore` ya los excluye.

## 🔐 Roles
Quién puede qué está en una sola tabla: `core/permisos.py`, y los permisos de cada rol en `core/usuarios.py`.

| Rol | Puede |
|---|---|
| Administrador | Todo: incluye eliminar y archivar pedidos, Catálogos, Configuración, Designación y usuarios. |
| Captura | Ve todo, imprime y exporta. Registra y edita pedidos, estatus, entregas, notas y adjuntos. No borra ni archiva. |
| Trabajador | Solo sus pantallas de celular: Mi lista, y Envíos o Vulcanizado si se le dio el permiso. |

`core/test_permisos.py` recorre todas las URL: si agregas una pantalla o acción nueva, clasifícala ahí.

## 💾 Respaldos
```bash
python manage.py respaldar            # base (.sql.gz) + fotos (.zip)
python manage.py respaldar --sin-fotos
```
- Guarda en `RESPALDOS_DIR` del `.env`. Si no se define, usa `respaldos/` dentro del proyecto.
- Conviene que `RESPALDOS_DIR` sea una carpeta sincronizada fuera de la laptop, como OneDrive.
- Borra los respaldos de más de `RESPALDOS_DIAS` días; si no se define, 30.

Para que corra solo cada día a las 14:30, ejecuta esto una vez en PowerShell desde la carpeta del proyecto:
```powershell
schtasks /Create /SC DAILY /ST 14:30 /TN "INAHER respaldo" /TR "powershell -NoProfile -ExecutionPolicy Bypass -File \"$PWD\scripts\respaldar.ps1\""
```

Para restaurar, crea la base vacía (paso 4.1) y luego:
```bash
gzip -dc respaldos/inaher-AAAAMMDD-HHMM.sql.gz | mysql -u root -p inaher
```

## 🖥️ Producción en cPanel
El servidor usa `requirements-cpanel.txt` (conector PyMySQL, no se compila) y `passenger_wsgi.py`.
Funciona con Python 3.11 o más nuevo.

### Primera vez
1. **Base de datos** (cPanel › MySQL Databases):
   1. Crea la base `inaher` y un usuario con contraseña larga. cPanel les antepone tu usuario: `usuario_inaher`.
   2. Dale al usuario **ALL PRIVILEGES** sobre esa base.
2. **Código** (cPanel › Git Version Control): clona el repositorio en `/home/USUARIO/inaher`.
   No lo pongas dentro de `public_html`.
3. **Aplicación** (cPanel › Setup Python App › Create Application):
   - Python version: 3.12 (o 3.11).
   - Application root: `inaher`.
   - Application URL: el dominio o subdominio.
   - Application startup file: `passenger_wsgi.py`.
   - Application Entry point: `application`.
4. **`.env`** (cPanel › File Manager, dentro de `inaher/`): cópialo de `.env.example`, sección «Servidor en cPanel».
   - Genera una `DJANGO_SECRET_KEY` nueva solo para el servidor.
   - Pon `DJANGO_DEBUG=0`.
5. **Instalar y preparar** (cPanel › Terminal). El primer comando lo copias de la parte de arriba de Setup Python App:
   ```bash
   source /home/USUARIO/virtualenv/inaher/3.12/bin/activate && cd ~/inaher
   pip install -r requirements-cpanel.txt
   python manage.py migrate
   python manage.py collectstatic --noinput
   python manage.py createsuperuser
   python manage.py check --deploy
   ```
   Luego **Restart** en Setup Python App.
6. **Datos de la base local** (si se suben los que ya hay):
   1. En tu máquina: `python manage.py respaldar --sin-fotos`.
   2. Importa el `.sql.gz` en cPanel › phpMyAdmin › Importar.
   3. Sube el `.zip` de fotos y descomprímelo en `inaher/media/`.
7. **HTTPS** (cPanel › SSL/TLS Status): activa AutoSSL para el dominio.
   - Sin HTTPS el sistema no deja entrar, porque las cookies de sesión van solo por HTTPS.

### Tareas programadas (cPanel › Cron Jobs)
Cambia `USUARIO` y la versión de Python por las tuyas:
```
30 14 * * *  cd ~/inaher && ~/virtualenv/inaher/3.12/bin/python manage.py respaldar
0 3 * * *    cd ~/inaher && ~/virtualenv/inaher/3.12/bin/python manage.py clearsessions
```
Los respaldos quedan en `inaher/respaldos/`. Bájalos de vez en cuando, o usa además los respaldos de cPanel.

### Cada actualización
Desde la Terminal de cPanel, con el entorno activado (paso 5):
```bash
bash scripts/desplegar_cpanel.sh
```
El script hace lo siguiente:
1. `git pull`.
2. Instala dependencias.
3. Saca un respaldo.
4. Corre `migrate`, `clearsessions` y `collectstatic`.
5. Corre `check --deploy`.
6. Reinicia la aplicación.

Si un paso falla, se detiene y el sistema sigue con la versión anterior.

### Si algo falla
- **Error 500 o no arranca:**
  - Revisa `inaher/stderr.log` (lo escribe Passenger) y `inaher/errores.log`.
- **«DisallowedHost»:**
  - Falta el dominio en `DJANGO_ALLOWED_HOSTS`.
- **«CSRF verification failed» al entrar:**
  - Falta `https://dominio` en `DJANGO_CSRF_TRUSTED_ORIGINS`.
- **La página se redirige sola sin parar:**
  - Pasa cuando el dominio va por Cloudflare u otro proxy. Pon `DJANGO_DETRAS_DE_HTTPS=1` y `DJANGO_PROXIES=1`.
- **`pip` falla con Pillow:**
  - El servidor es viejo (CloudLinux 7). En `requirements-comun.txt` usa `pillow==12.1.0`.

### Lo que ya está listo para varios usuarios a la vez
- **Varios procesos:** Passenger abre varios procesos.
  - La caché (bloqueo de intentos de entrada) está en `.cache/` y la comparten todos.
  - La conexión a MySQL se revisa antes de usarse; así no sale «MySQL server has gone away».
- **Archivos estáticos:** WhiteNoise los sirve con huella en el nombre, comprimidos y con caché de un año en el navegador.
- **Consultas:** ninguna pantalla consulta MySQL una vez por pedido. Lo revisa `core/test_carga.py`.
- **Pantallas que se actualizan solas** (Designación cada 15 s, Vulcanizado cada 20 s):
  - Se pausan con la pestaña oculta.
  - Solo mandan la tabla si algo cambió.
- **Fotos:** se reducen a 1,600 px antes de guardarse.
  - Se rechazan las de más de 60 megapíxeles y los archivos disfrazados.

Con un devtunnel o un proxy delante, pon `DJANGO_PROXIES=1`: así el bloqueo de intentos de entrada usa la IP real.

## 🗂️ Organización del código
- `*/servicios.py`: lo que cambia datos, sin pantallas (por ejemplo `designaciones/servicios.py` con Nuevo día y Cargar ruta).
- `*/views/`: Pedidos y Designación van partidos por tema. Las vistas leen la petición, llaman al servicio y responden.
- `core/`: lo que usan todos los módulos:
  - permisos, roles
  - rangos de fechas, paginación
  - números, seguridad
- Las apps de abajo no importan vistas de otras apps.
  - Orden de capas: `core` → `pedidos` → `designaciones` → `envios`, `eficiencia`, `archivo`, `borrados`.

---

## 🛑 Detener el entorno virtual
Para salir del entorno virtual, ejecuta:
```bash
deactivate
```
