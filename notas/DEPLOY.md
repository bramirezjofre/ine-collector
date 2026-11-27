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
