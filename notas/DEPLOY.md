# Despliegue

## Donde vive cada cosa

| Que | Donde | Por que |
|---|---|---|
| codigo (git) | `~/ine-collector` en el servidor | archivo maestro, se versiona |
| ejecucion diaria | telefono (Termux) | caja siempre encendida y ociosa |
| datos (SQLite) | telefono `data/ine.sqlite` | quien recolecta guarda |
| copia del archivo | servidor `data/phone-ine.sqlite` | lo durable no depende de Android |

## Publicar cambios en el telefono

El telefono tiene un repo git propio y el servidor empuja ahi:

```bash
cd ~/ine-collector
git commit -am "..."
./deploy.sh
```

Para que el empuje funcione, el repo del telefono tiene que aceptar Actualizaciones
de la rama que esta desplegada:

```bash
ssh phone-termux 'cd ~/ine-collector && git config receive.denyCurrentBranch updateInstead'
```

## Job diario en el telefono

`crontab` del usuario Termux (`u0_a371`):

```
10 7 * * * cd ~/ine-collector && python3 collector.py run >> logs/daily.log 2>&1
```

07:10 evita las 09:00, que ya estan ocupadas por el job de Noticias Linux.

Ojo: para que `crond` sobreviva a un reinicio del telefono hace falta
`com.termux.boot` instalado **y abierto una vez**; y en Ajustes -> Apps -> Termux
la bateria debe estar en "Sin restricciones", si no One UI mata el proceso en
segunda plano. Eso no se puede hacer por SSH: hay que hacerlo a mano en el
telefono.

## Copia diaria al servidor

`crontab` del usuario del servidor:

```
40 7 * * * scp -q phone-termux:/data/data/com.termux/files/home/ine-collector/data/ine.sqlite ~/ine-collector/data/phone-ine.sqlite
```

El servidor ya tiene la clave del telefono en `~/.ssh/config` (alias `phone-termux`).

> `phone-termux` es un alias de ejemplo: en tu `~/.ssh/config` debe existir una
> entrada con ese nombre apuntando al telefono (host, puerto, usuario y clave).
> `deploy.sh` tambien acepta `SSH_HOST` y `REMOTE` por variable de entorno para
> no depender del alias.

## El feed hacia Pulso Publico

Pulso Publico (`bramirezjofre/pulso-publico`, desplegado en server-agentes) publica
series de la Encuesta Nacional de Empleo. Lee un feed JSON generado por este
recolector.

La cadena, en orden:

1. 07:10 (hora del telefono, UTC-3) el telefono verifica las series y guarda lo que
   cambio: `run-daily.sh`.
2. 07:40 UTC-3 el telefono **empuja** el feed al sitio: `POST /api/ingesta/series`
   con token. Si el sitio estaba caido, reintenta a las 10:45 UTC desde este
   servidor, que tiene la copia de la base.
3. 10:40 UTC este servidor recoge la copia consistente de la base desde el telefono.
4. 10:50 UTC `verifica-cadena.sh` comprueba los cuatro eslabones.

El sitio expone el feed en `GET /api/series`. El contrato esta en
`docs/series-feed.md` del proyecto de Pulso.

**Por que push y no pull:** el sitio se va a desplegar en un VPS. Si el sitio
tuviera que ir a buscar el feed a una maquina de la LAN, en produccion no
funcionaria. Con el push, el sitio es autonomo: recibe los datos y los guarda,
le de donde le lleguen.

```bash
./push-feed.sh                 # envio manual
tail -f logs/feed.log         # log del envio (en el servidor)
```

Los credenciales van en tres ficheros del repo, **con permisos 600 y sin
versionar**:

| Fichero | Que es | En quien |
|---|---|---|
| `.ingest-url` | `http://<host>:<puerto>/api/ingesta/series` | telefono y servidor |
| `.ingest-token` | token de escritura (`SERIES_INGEST_TOKEN`) | telefono y servidor |
| `.api-token` | token de lectura (`SERIES_API_TOKEN`), para `GET /api/series` | telefono y servidor |

```bash
printf '%s' 'http://192.168.1.5:4321/api/ingesta/series' > .ingest-url
printf '%s' '<token de escritura>' > .ingest-token
printf '%s' '<token de lectura>'    > .api-token
chmod 600 .ingest-url .ingest-token .api-token
```

El sitio guarda los mismos valores en su `.env` (junto a `compose.yml`, no
versionado): `SERIES_INGEST_TOKEN`, `SERIES_API_TOKEN` y `SESSION_SECRET`.
Ver `README.md` del proyecto de Pulso.

Cuidado con una cosa que el Banco de Datos no explica solo: el segmento
"Desocupados e inactivos" incluye a las personas **inactivas**. La cifra de
desocupados es la **tasa** (9,8 % en Jul - Sep 2026), nunca ese conteo. Cada
serie lleva esa advertencia en `notas`, y viaja en el feed.
