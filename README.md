# ine-collector

Recolector de series estadisticas **publicas** del INE Chile (Instituto Nacional
de Estadisticas), pensado para correr **una vez al dia**: verifica si algo cambio
y, solo si cambio, guarda los datos nuevos.

## De donde salen los datos

El portal `ine.cl` redirige a `www.ine.gob.cl` (Sitefinity/IIS). Las series no
se sirven como JSON en rutas publicas: `/ine-api/*`, `/sdmx/*`, `/api/*`,
`/odata/*` devuelven todos una pagina de error HTML con **HTTP 200** (soft-404),
igual que `robots.txt`, que no existe.

El acceso programatico real esta en el **Banco de Datos** (`bancodatosene.ine.cl`),
un sitio ASP.NET WebForms cuyo cliente JavaScript habla con el servicio
`Datamart.asmx` (POST form-encoded, respuestas XML/HTML). Metodos usados:

| Metodo | Para que |
|---|---|
| `Obtener_Dimensiones` | los segmentos/cubos disponibles |
| `Obtener_Medidas` | las medidas de un cubo (`ESTIMACION TRIM`, `TASA DE DESOCUPACION CALIBRADO`, ...) |
| `Obtener_TreeView_Ejes` | el arbol de ejes; de ahi sale la dimension temporal **y las etiquetas de cada periodo** |
| `Obtener_TreeView_Filtro` | los filtros disponibles |
| `Obtener_Datos` | el grid de resultados (una fila por categoria, una columna por categoria) |

El tiempo **no es un eje**: entra por `filtro`, y cada llamada devuelve **un
periodo**. El indice del periodo (`&[67]`) se mapea a su etiqueta (`"Jul - Sep
2026"`) con el arbol de ejes, cuyo identificador cambia segun el segmento
(`A` en los cubos 3/4, `BC` en el 1, `Z` en el 2) — por eso se localiza por titulo
y no por constante.

## Como funciona

1. Por cada fuente de `sources.json` descarga el arbol de ejes (1 peticion).
2. Por cada periodo a verificar llama a `Obtener_Datos` (1 peticion por periodo).
3. Calcula el **sha256 del grid parseado** y lo compara con el ultimo guardado.
4. Si el hash cambio, escribe las observaciones; si no, no toca nada.

Por eso el job diario es barato: con `--ventana 8` son 8 periodos por fuente.

## Uso

```bash
python3 collector.py init                    # crea data/ine.sqlite y registra las fuentes
python3 collector.py run                     # verifica los periodos recientes y guarda lo que cambio
python3 collector.py run --ventana 36        # ventana mas amplia
python3 collector.py run --full              # todos los periodos (carga inicial, ~30 min)
python3 collector.py run --dry-run           # no escribe: solo informa
python3 collector.py status                  # ultimo estado por fuente
python3 collector.py export --format csv     # vuelca las observaciones
```

Variables de entorno: `INE_COLLECTOR_DB`, `INE_COLLECTOR_SOURCES`,
`INE_COLLECTOR_UA`, `INE_COLLECTOR_DELAY` (segundos entre peticiones, 1.2 por defecto).

Solo usa la biblioteca estandar: corre en Termux (Android) sin instalar nada.

## Base de datos

`data/ine.sqlite`:

- `sources` — configuracion de cada fuente.
- `observations` — valores por (fuente, periodo, fila, columna).
- `fetches` — bitacora: fecha, HTTP, bytes, sha256, si hubo cambio, licencia aplicada.
- `meta` — licencia y notas de procedencia.

## Publicar el feed en Pulso Publico

El sitio de Pulso Publico expone `POST /api/ingesta/series` con token. Este
recolector le **empuja** el feed, en vez de que el sitio lo busque: asi el
sitio es autonomo y funciona igual en la LAN que cuando se despliegue en un
VPS.

Tres ficheros, **con permisos 600 y sin versionar** (estan en el `.gitignore`):

| Fichero | Que es |
|---|---|
| `.ingest-url` | URL del endpoint: `http://<host>:<puerto>/api/ingesta/series` |
| `.ingest-token` | token de escritura (`SERIES_INGEST_TOKEN` del sitio) |
| `.api-token` | token de lectura (`SERIES_API_TOKEN`), para consultar `GET /api/series` |

```bash
printf '%s' 'http://192.168.1.5:4321/api/ingesta/series' > .ingest-url
printf '%s' '<token de escritura>' > .ingest-token
printf '%s' '<token de lectura>'    > .api-token
chmod 600 .ingest-url .ingest-token .api-token

./push-feed.sh            # exporta el feed y lo envia (con reintentos)
tail -f logs/push.log
```

El mismo script funciona en el servidor como red de seguridad, apuntando
`INE_COLLECTOR_DB` a la copia de la base:

```bash
INE_COLLECTOR_DB=~/ine-collector/data/phone-ine.sqlite ./push-feed.sh
```

Los tokens los genera el sitio (`openssl rand -hex 32`) y se distribuyen por
SSH, nunca por un canal que las guarde. Cuando el sitio se mueva al VPS hay
que cambiar `.ingest-url` a la URL publica.

## Etiqueta y buena conducta

- Una peticion cada ~1,2 s con jitter, una sola IP, sin rotacion, sin pool paralelo.
- User-Agent honesto que identifica el collector y un contacto.
- No hay `robots.txt` en el portal: eso **no** es permisoautomatico; los terminos
  del INE siguen aplicando.
- Los datos del INE estan bajo **CC BY-SA 4.0**: atribucion, enlace a la licencia
  e indicar si se hicieron cambios. `collector.py` guarda esa procedencia en cada
  fila de `fetches`.

## Donde corre

El collector esta pensado para el telefono (Termux) como caja siempre encendida y
ociosa, con el archivo en el servidor como archivo maestro. La idea:

- el telefono ejecuta la verificacion diaria (pocos KiB por dia),
- el servidor guarda el archivo (mas durable que un Android que puede matar la app).

Ver `deploy.sh` y `notas/DEPLOY.md`.
