# Probar la app contra una rama de prueba de Neon

Esta guía explica cómo levantar SIMEF en tu máquina conectado a una **rama de prueba**
de la base de Neon. Sirve, por ejemplo, para revisar en las pantallas que un arreglo de
datos quedó bien antes de aplicarlo en producción.

Una rama de Neon es una copia de la base hecha en un momento dado. Lo que se cambie en
la rama no toca producción, y producción no se entera de que la rama existe.

> **Importante:** una rama creada desde producción tiene **datos personales reales** de
> estudiantes y docentes (Ley 25.326). Se usa solo para probar, en tu máquina, y se borra
> al terminar. Nunca se copian datos de la rama a tarjetas, PR, capturas públicas ni chats.

## Quién hace qué

| Paso | Quién |
|---|---|
| Crear la rama y entregar la cadena de conexión | Responsable de la base |
| Levantar la app y revisar | Desarrollador o QA |
| Borrar la rama al terminar | Responsable de la base |

Si no tenés acceso a la consola de Neon, pedile al responsable de la base que haga los
pasos 1 y 2 y te pase la cadena **por un canal privado**, nunca por el repo ni por una
tarjeta.

## 1. Crear la rama (responsable de la base)

1. Si la prueba va a modificar datos, hacer antes un respaldo de producción (OP-02 en
   [MOP.md](MOP.md)).
2. En la consola de Neon: **Branches → Create branch**, con padre `production`. Ponerle un
   nombre que diga para qué es, por ejemplo `prueba-<número de tarjeta>`.
3. Si la rama se usa para ensayar un script, correrlo sobre la rama, nunca sobre
   `production`.

## 2. Obtener la cadena de conexión

Con la CLI de Neon (`npm i -g neonctl`; el comando es `neon` o `neonctl`):

```bash
neon auth          # abre el navegador para iniciar sesión, una sola vez
neon connection-string <nombre-de-la-rama> \
  --project-id <id-del-proyecto> \
  --role-name neondb_owner --database-name neondb
```

El id del proyecto lo da el responsable de la base. También se puede copiar desde la
consola: en la rama, **Connect**, con la opción *Connection pooling* apagada.

La cadena incluye la contraseña: no se pega en ningún archivo que se suba al repo.

## 3. Elegir cómo levantarla

Hay dos formas. Las dos dan el mismo resultado; elegí la que ya uses para desarrollar.

- **A. Con Python en tu máquina** (pasos 4A y 5A): necesita Python y el entorno virtual.
- **B. Con Docker** (pasos 4B y 5B): solo necesita Docker.

En las dos, primero:

```bash
git clone https://github.com/ISFDYT-210/Simef.git
cd Simef
git switch develop            # o la rama del arreglo que se quiere revisar
cp .env.example .env
```

El `.env` está en `.gitignore`, así que no se sube.

En las dos, **nunca se corre `migrate`**: cambiaría el esquema de la rama y la prueba
dejaría de parecerse a producción. Si la app falla porque a la rama le falta una
migración, avisar al responsable de la base en vez de aplicarla.

## 4A. Con Python: preparar el entorno y el `.env`

Si es la primera vez, ver [INSTALACION_MANUAL.md](INSTALACION_MANUAL.md). En resumen:

```bash
python3 -m venv env
source env/bin/activate       # en Windows: env\Scripts\activate
pip install -r requirements.txt
```

En el `.env`, dejar estas líneas:

```ini
DEBUG=True
SECRET_KEY=<cualquier texto largo, solo para tu máquina>
ALLOWED_HOSTS=localhost,127.0.0.1
DATABASE_URL=<la cadena del paso 2>
EMAIL_HOST_USER=
EMAIL_HOST_PASSWORD=
```

Las credenciales de correo quedan **vacías a propósito**: la rama tiene correos reales, y
así la app no puede mandarles nada (recuperar contraseña, avisos) mientras probás.

## 5A. Con Python: levantar la app

```bash
python manage.py runserver
```

Abrir <http://127.0.0.1:8000>. Si el puerto está ocupado: `python manage.py runserver 8001`.

## 4B. Con Docker: preparar la imagen

El `.env` queda como lo usás para desarrollar con Docker (ver [DOCKER.md](DOCKER.md)). La
cadena de la rama **no** se pone en el `.env`: se pasa solo en el comando del paso 5B.

Construir la imagen (una vez, y de nuevo si cambia `requirements.txt` o el `Dockerfile`):

```bash
docker build -t simef-web .
```

**No usar `docker compose up`** para esta prueba, por dos motivos:
- `entrypoint.sh` corre `migrate` cada vez que arranca el contenedor;
- `docker-compose.override.yml` reemplaza el `DATABASE_URL` por el de la base local
  `db`, así que la app nunca vería la rama.

## 5B. Con Docker: levantar la app

En una terminal de Linux, macOS o WSL:

```bash
read -rs DATABASE_URL && export DATABASE_URL   # pegar la cadena del paso 2 y Enter; no se muestra

docker run --rm -it --name simef-prueba \
  -v "$PWD":/app -w /app \
  --env-file .env \
  -e DATABASE_URL -e DEBUG=True -e ALLOWED_HOSTS=localhost,127.0.0.1 \
  -e EMAIL_HOST_USER= -e EMAIL_HOST_PASSWORD= \
  -p 127.0.0.1:8000:8000 \
  --entrypoint python simef-web manage.py runserver 0.0.0.0:8000
```

Qué hace cada parte:
- `--entrypoint python … runserver` saltea `entrypoint.sh`, así no se corre `migrate`;
- `-e DATABASE_URL` pasa la cadena desde la terminal, sin escribirla en ningún archivo ni
  dejarla en el historial;
- los `-e` pisan lo que diga el `.env`: el correo queda vacío a propósito, igual que en 4A;
- `-v "$PWD":/app` monta el código, así se prueba la rama de git en la que estés parado;
- `-p 127.0.0.1:8000:8000` publica la app solo en tu máquina, no en la red.

Abrir <http://127.0.0.1:8000>. Si el puerto está ocupado, cambiar el primer número:
`-p 127.0.0.1:8001:8000`. Para parar: `Ctrl+C` (el `--rm` borra el contenedor).

Si ya tenés levantado el compose de desarrollo en el 8000, frenarlo antes con
`docker compose stop web` o usar otro puerto.

## Entrar a la app

Para entrar se usa una cuenta real de la rama (por ejemplo, la de un administrativo de
prueba que te indique el responsable). No se cambian contraseñas de usuarios reales.

## 6. Qué revisar

Depende de la tarjeta. Lo habitual:

- que los datos que el arreglo debía cargar se vean en las pantallas (materias, mesas,
  cursadas, inscripciones);
- que no haya duplicados (la misma materia o mesa dos veces);
- que lo que ya existía no haya cambiado.

Anotá el resultado en la tarjeta **sin datos personales**: cantidades y nombres de
materias sí; nombres, DNI o correos de personas, no.

## 7. Al terminar

1. Parar el servidor (`Ctrl+C`).
2. Sacar la cadena:
   - con Python: del `.env` (volver a `DATABASE_URL=postgres://simef:simef@db:5432/simef`
     o borrar la línea);
   - con Docker: cerrar la terminal o correr `unset DATABASE_URL`.
3. Avisar al responsable de la base para que **borre la rama** en Neon (**Branches →
   ⋯ → Delete**). Una rama olvidada es una copia más de los datos personales.

## Si algo falla

| Síntoma | Causa probable |
|---|---|
| `could not translate host name` | La cadena está mal copiada o la rama fue borrada. |
| `password authentication failed` | Se reseteó la contraseña del rol: pedir la cadena nueva. |
| La primera carga tarda unos segundos | La rama estaba suspendida y Neon la está despertando. |
| `relation ... does not exist` / `column ... does not exist` | La rama tiene un esquema más viejo que el código. Ver el paso 3: no migrar, avisar. |
| `DisallowedHost` | Falta `localhost` o `127.0.0.1` en `ALLOWED_HOSTS`. |
| Docker: `port is already allocated` | El puerto está en uso (por ejemplo, por el compose de desarrollo): usar otro. |
| Docker: la app muestra datos de la base local | Se levantó con `docker compose up`. Usar el comando del paso 5B. |
| Docker: `Unable to find image 'simef-web'` | Falta el `docker build` del paso 4B. |
