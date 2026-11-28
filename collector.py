#!/usr/bin/env python3
"""
ine-collector — recolector de series estadisticas publicas del INE Chile.

Portal: https://bancodatosene.ine.cl/ (Banco de Datos / Datamart).
Los datos se piden al servicio web `Datamart.asmx` (ASP.NET AJAX, POST
form-encoded, respuesta XML/HTML) y se guardan en SQLite con procedencia.

Reglas de convivencia con el portal:
  * una consulta cada `delay` segundos, con jitter, una sola IP, sin rotacion
  * User-Agent honesto (identifica el collector y un contacto)
  * se guardan los metadatos que exige la licencia CC BY-SA 4.0 del INE:
    URL, parametros, sha256, fecha y que se transformo

Solo biblioteca estandar: corre en Termux (Android) sin instalar nada.

Uso:
    python3 collector.py init            crea la base y registra las fuentes
    python3 collector.py run             verifica cada fuente y guarda lo que cambio
    python3 collector.py run --full      recorre todos los periodos (carga inicial)
    python3 collector.py run --dry-run   no escribe: solo informa que cambiara
    python3 collector.py status          ultimo estado por fuente
    python3 collector.py export --format csv
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser

BASE = "https://bancodatosene.ine.cl"
SERVICE = f"{BASE}/Datamart.asmx"
UA = os.environ.get("INE_COLLECTOR_UA", "ine-collector/1.0 (recoleccion de datos publicos; contacto: bramirezjofre)")
DELAY = float(os.environ.get("INE_COLLECTOR_DELAY", "1.2"))
RETRIES = 3
ROOT = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("INE_COLLECTOR_DB", os.path.join(ROOT, "data", "ine.sqlite"))
SOURCES_PATH = os.environ.get("INE_COLLECTOR_SOURCES", os.path.join(ROOT, "sources.json"))

LICENCIA = {
    "titulo": "Creative Commons Reconocimiento-CompartirIgual 4.0 (CC BY-SA 4.0)",
    "fuente": "Instituto Nacional de Estadisticas (INE) - https://www.ine.gob.cl/",
    "terminos": "https://www.ine.gob.cl/terminos-de-uso-y-licencia-de-datos-abiertos",
    "atribucion": "Datos: Instituto Nacional de Estadisticas (INE), licencia CC BY-SA 4.0.",
    "transformacion": "Los datos se descargan del Banco de Datos del INE y se almacenan sin alterar sus valores; "
                      "se agrega procedencia (URL, sha256, fecha de descarga).",
}


def log(msg: str) -> None:
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{ts}] {msg}", flush=True)


# --------------------------------------------------------------------------- HTTP

def _post(method: str, params: dict) -> tuple[int, str]:
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(
        f"{SERVICE}/{method}", data=data,
        headers={"User-Agent": UA, "X-Requested-With": "XMLHttpRequest",
                 "Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def call(method: str, params: dict | None = None, polite: bool = True) -> tuple[int, str]:
    """Llama al servicio con reintentos y espera educada entre peticiones.

    Un 500 con 'Value cannot be null' es la respuesta del servidor a "este
    cubo no tiene dato para ese periodo": es determinista, asi que no se
    reintenta (tres intentos por periodo serian puro gasto).
    """
    last = (0, "")
    for attempt in range(RETRIES):
        if polite and attempt == 0:
            time.sleep(DELAY + random.uniform(0, 0.4))
        status, body = _post(method, params or {})
        if status == 200:
            return status, body
        last = (status, body)
        if status in (400, 404):      # error del cliente: reintentar no arregla nada
            break
        if status == 500 and "Value cannot be null" in body:
            break                     # sin dato para este periodo: no es transitorio
        time.sleep(1.5 * (attempt + 1))
    return last


# --------------------------------------------------------------------------- parseo

class TableParser(HTMLParser):
    """Extrae una tabla HTML del grid del datamart (sin dependencias externas)."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._depth += 1
        elif tag == "tr" and self._depth:
            self._row = []
        elif tag in ("td", "th") and self._depth:
            self._cell = []

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            text = re.sub(r"\s+", " ", "".join(self._cell)).strip()
            if self._row is not None:
                self._row.append(text)
            self._cell = None
        elif tag == "tr" and self._depth:
            if self._row:
                self.rows.append(self._row)
            self._row = None
        elif tag == "table" and self._depth:
            self._depth -= 1


def parse_grid(body: str) -> tuple[list[str], list[tuple[str, list[str]]]]:
    """Devuelve (encabezados, [(etiqueta_fila, valores)]) del grid.

    El datamart devuelve una tabla HTML con una fila vacia al principio, luego la
    fila de encabezados (primera celda vacia) y despues una fila por categoria.
    """
    p = TableParser()
    p.feed(body)
    rows = p.rows
    header_idx = None
    for i, r in enumerate(rows):
        if r and not r[0] and any(c for c in r[1:]):
            header_idx = i
            break
    if header_idx is None:
        return [], []
    header = [c for c in rows[header_idx][1:]]
    data = []
    for r in rows[header_idx + 1:]:
        if not r or not r[0]:
            continue
        data.append((r[0], r[1:]))
    return header, data


def to_number(text: str):
    t = (text or "").strip().replace(".", "").replace(",", ".")
    if not t or t in {"-", "--", "..", "..."}:
        return None
    try:
        return float(t)
    except ValueError:
        return None


def period_map(dim: int) -> dict[int, str]:
    """Mapea indice de periodo -> etiqueta (p.ej. 1 -> 'Ene - Mar 2010').

    Ojo: el identificador del eje temporal cambia segun el segmento (A en el
    cubo 3/4, BC en el 1, Z en el 2), asi que se localiza por su titulo y se
    toma su prefijo, no una constante.
    """
    status, body = call("Obtener_TreeView_Ejes", {"Dimensionelegida": str(dim)})
    if status != 200:
        raise RuntimeError(f"Obtener_TreeView_Ejes(dim={dim}) -> HTTP {status}")
    prefijo = None
    for m in re.finditer(r'<a id="([A-Za-z]+)" href="" title="([^"]*)"', body):
        if "trimestre" in m.group(2).lower():
            prefijo = m.group(1)
            break
    if not prefijo:
        raise RuntimeError("no se encontro el eje temporal en el arbol")
    out: dict[int, str] = {}
    for m in re.finditer(rf'<a id="{re.escape(prefijo)}\.(\d+)" href="" title="([^"]*)"', body):
        out[int(m.group(1))] = m.group(2).strip()
    if not out:
        raise RuntimeError("el arbol de ejes no devolvio periodos")
    return out


def grid_hash(header: list[str], rows: list[tuple[str, list[str]]]) -> str:
    h = hashlib.sha256()
    h.update("\x1f".join(header).encode())
    for label, values in rows:
        h.update(b"\x1e")
        h.update(label.encode())
        h.update(b"\x1f")
        h.update("\x1f".join(values).encode())
    return h.hexdigest()


# --------------------------------------------------------------------------- base

DDL = """
CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    dim INTEGER NOT NULL,
    medida TEXT NOT NULL,
    filas TEXT NOT NULL,
    columnas TEXT NOT NULL,
    cubo TEXT NOT NULL,
    notas TEXT,
    creado_en TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS observations (
    source_id TEXT NOT NULL,
    periodo_idx INTEGER NOT NULL,
    periodo TEXT,
    fila TEXT NOT NULL,
    columna TEXT NOT NULL,
    valor REAL,
    descargado_en TEXT NOT NULL,
    PRIMARY KEY (source_id, periodo_idx, fila, columna)
);
CREATE TABLE IF NOT EXISTS fetches (
    id INTEGER PRIMARY KEY,
    source_id TEXT NOT NULL,
    periodo_idx INTEGER,
    fetched_at TEXT NOT NULL,
    http_status INTEGER,
    bytes INTEGER,
    sha256 TEXT,
    cambio INTEGER,
    filas INTEGER,
    nota TEXT
);
CREATE TABLE IF NOT EXISTS meta (
    clave TEXT PRIMARY KEY,
    valor TEXT
);
"""


def db() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def load_sources() -> list[dict]:
    with open(SOURCES_PATH, encoding="utf-8") as fh:
        data = json.load(fh)
    return data["fuentes"]


def sync_sources(conn: sqlite3.Connection) -> list[dict]:
    """Deja la tabla `sources` igual que sources.json (upsert + borra las retiradas)."""
    fuentes = load_sources()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    ids = []
    for src in fuentes:
        ids.append(src["id"])
        conn.execute(
            """INSERT INTO sources (id,name,dim,medida,filas,columnas,cubo,notas,creado_en)
               VALUES (?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET name=excluded.name, dim=excluded.dim,
                 medida=excluded.medida, filas=excluded.filas, columnas=excluded.columnas,
                 cubo=excluded.cubo, notas=excluded.notas""",
            (src["id"], src["nombre"], int(src["dim"]), src["medida"], src["filas"],
             src["columnas"], src["cubo"], src.get("notas", ""), now))
    if ids:
        marcadores = ",".join("?" * len(ids))
        conn.execute(f"DELETE FROM sources WHERE id NOT IN ({marcadores})", ids)
    return fuentes


def cmd_init(conn: sqlite3.Connection) -> int:
    conn.executescript(DDL)
    fuentes = sync_sources(conn)
    conn.execute("INSERT OR REPLACE INTO meta (clave,valor) VALUES ('licencia',?)", (json.dumps(LICENCIA, ensure_ascii=False),))
    conn.commit()
    print(f"base lista: {DB_PATH}  ({len(fuentes)} fuentes)")
    return 0


# --------------------------------------------------------------------------- run

def run(conn: sqlite3.Connection, only: str | None, full: bool, dry: bool, ventana: int) -> int:
    conn.executescript(DDL)
    fuentes = sync_sources(conn)
    conn.commit()
    if only:
        fuentes = [s for s in fuentes if s["id"] == only]
        if not fuentes:
            print(f"fuente desconocida: {only}", file=sys.stderr)
            return 2

    cambios = 0
    for src in fuentes:
        sid = src["id"]
        log(f"== {src['nombre']} ({sid})")
        try:
            periodos = period_map(int(src["dim"]))
        except Exception as exc:
            log(f"   ERROR obteniendo periodos: {exc}")
            continue
        idxs = sorted(periodos)
        if not full:
            idxs = idxs[-ventana:]
        log(f"   periodos a verificar: {len(idxs)} (de {len(periodos)} disponibles)")

        for idx in idxs:
            etiqueta = periodos[idx]
            filtro = f"{src['dim_periodo']}.&[{idx}]"
            params = {
                "nombreconsmedida": src["medida"],
                "columnas": src["columnas"],
                "filas": src["filas"],
                "cubo": src["cubo"],
                "filtro": filtro,
            }
            status, body = call("Obtener_Datos", params)
            if status != 200 or len(body) < 200:
                nota = re.sub(r"\s+", " ", body)[:140]
                log(f"   [{etiqueta}] HTTP {status} - sin dato ({nota})")
                if not dry:
                    conn.execute("""INSERT INTO fetches (source_id,periodo_idx,fetched_at,http_status,
                                   bytes,sha256,cambio,filas,nota) VALUES (?,?,?,?,?,?,?,?,?)""",
                                 (sid, idx, datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                  status, len(body), None, 0, 0, nota))
                continue

            header, rows = parse_grid(body)
            valores = [to_number(v) for _, vs in rows for v in vs]
            grid_en_ceros = bool(valores) and all(v == 0 for v in valores if v is not None)
            if not rows or grid_en_ceros:
                # Dos formas de "sin dato": tabla vacia, o todos los valores en cero
                # (el cubo devuelve ceros cuando esa calibracion no aplica al
                # periodo, p.ej. la serie censo 2002 en los periodos recientes).
                # Ninguna de las dos es un cambio.
                motivo = "grid vacio" if not rows else "todos los valores en cero"
                log(f"   [{etiqueta}] sin dato ({motivo})")
                if not dry:
                    conn.execute("""INSERT INTO fetches (source_id,periodo_idx,fetched_at,http_status,
                                   bytes,sha256,cambio,filas,nota) VALUES (?,?,?,?,?,?,?,?,?)""",
                                 (sid, idx, datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                  status, len(body), None, 0, 0,
                                  f"sin dato: {motivo}"))
                continue
            digest = grid_hash(header, rows)
            previo = conn.execute(
                """SELECT sha256 FROM fetches WHERE source_id=? AND periodo_idx=? AND cambio=1
                   ORDER BY id DESC LIMIT 1""", (sid, idx)).fetchone()
            anterior = previo["sha256"] if previo else None
            cambio = 1 if (anterior is None or anterior != digest) else 0

            if cambio:
                cambios += 1
                log(f"   [{etiqueta}] CAMBIO detectado ({len(rows)} filas)")
            else:
                log(f"   [{etiqueta}] sin cambios")

            if dry:
                continue

            conn.execute("""INSERT INTO fetches (source_id,periodo_idx,fetched_at,http_status,bytes,
                           sha256,cambio,filas,nota) VALUES (?,?,?,?,?,?,?,?,?)""",
                         (sid, idx, datetime.now(timezone.utc).isoformat(timespec="seconds"),
                          status, len(body), digest, cambio, len(rows),
                          f"licencia={LICENCIA['titulo']}; {LICENCIA['transformacion']}"))
            if cambio:
                for fila, valores in rows:
                    for j, col in enumerate(header):
                        if j >= len(valores):
                            continue
                        conn.execute(
                            """INSERT INTO observations (source_id,periodo_idx,periodo,fila,columna,valor,descargado_en)
                               VALUES (?,?,?,?,?,?,?)
                               ON CONFLICT(source_id,periodo_idx,fila,columna)
                               DO UPDATE SET valor=excluded.valor, periodo=excluded.periodo,
                                            descargado_en=excluded.descargado_en""",
                            (sid, idx, etiqueta, fila, col, to_number(valores[j]),
                             datetime.now(timezone.utc).isoformat(timespec="seconds")))
                conn.commit()
        conn.commit()

    log(f"terminado: {cambios} periodo(s) con cambios")
    return 0


def cmd_status(conn: sqlite3.Connection) -> int:
    conn.executescript(DDL)
    for row in conn.execute("SELECT id, name FROM sources ORDER BY id"):
        sid = row["id"]
        ult = conn.execute(
            """SELECT periodo_idx, fetched_at, sha256, cambio, filas FROM fetches
               WHERE source_id=? ORDER BY id DESC LIMIT 1""", (sid,)).fetchone()
        etiqueta = conn.execute(
            """SELECT periodo FROM observations WHERE source_id=? AND periodo_idx=?
               LIMIT 1""", (sid, ult["periodo_idx"] if ult else -1)).fetchone()
        n = conn.execute("SELECT COUNT(*) c FROM observations WHERE source_id=?", (sid,)).fetchone()["c"]
        fallos = conn.execute(
            "SELECT COUNT(*) c FROM fetches WHERE source_id=? AND cambio=0 AND sha256 IS NULL",
            (sid,)).fetchone()["c"]
        if ult is None:
            print(f"   {sid}: sin datos")
            continue
        print(f"   {sid}: {n} observaciones | ultimo '{etiqueta['periodo'] if etiqueta else ult['periodo_idx']}' "
              f"({ult['fetched_at']}) | sha={ult['sha256'][:12] if ult['sha256'] else '-'} "
              f"| cambio={ult['cambio']} | periodos sin dato={fallos}")
    return 0


def build_export(conn: sqlite3.Connection) -> dict:
    """Payload autocontenido para consumidores externos (ver docs/series-feed.md).

    Cada serie lleva su procedencia: periodo de referencia, sha256 de la ultima
    descarga con cambios y la licencia con la que el INE publica el dato.
    """
    config = {s["id"]: s for s in load_sources()}
    series = []
    for row in conn.execute("SELECT id, name FROM sources ORDER BY id"):
        sid = row["id"]
        obs = conn.execute(
            """SELECT periodo_idx, periodo, fila, columna, valor FROM observations
               WHERE source_id=? ORDER BY periodo_idx, fila, columna""", (sid,)).fetchall()
        if not obs:
            continue
        ultimo = conn.execute(
            """SELECT periodo FROM observations WHERE source_id=?
               ORDER BY periodo_idx DESC LIMIT 1""", (sid,)).fetchone()
        sha = conn.execute(
            """SELECT sha256 FROM fetches WHERE source_id=? AND cambio=1
               ORDER BY id DESC LIMIT 1""", (sid,)).fetchone()
        src = config.get(sid, {})
        series.append({
            "fuente": sid,
            "titulo": row["name"],
            "ejes": {"fila": src.get("fila_nombre", ""), "columna": src.get("columna_nombre", "")},
            "notas": src.get("notas", ""),
            "periodo": ultimo["periodo"] if ultimo else None,
            "sha256": sha["sha256"] if sha else None,
            "observaciones": [
                {"periodo_idx": o["periodo_idx"], "periodo": o["periodo"], "fila": o["fila"],
                 "columna": o["columna"], "valor": o["valor"]}
                for o in obs
            ],
        })
    return {
        "generado_en": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "licencia": LICENCIA,
        "series": series,
    }


def cmd_export(conn: sqlite3.Connection, fmt: str, out: str | None = None) -> int:
    if fmt == "json":
        sync_sources(conn)
        conn.commit()
        payload = build_export(conn)
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        if out:
            os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
            with open(out, "w", encoding="utf-8") as fh:
                fh.write(text + "\n")
            print(f"export escrito: {out} ({len(text)} bytes, {len(payload['series'])} series)")
        else:
            print(text)
        return 0
    rows = conn.execute(
        """SELECT s.name, o.periodo, o.fila, o.columna, o.valor, o.descargado_en
           FROM observations o JOIN sources s ON s.id = o.source_id
           ORDER BY s.id, o.periodo_idx, o.fila, o.columna""").fetchall()
    if fmt == "csv":
        w = csv.writer(sys.stdout)
        w.writerow(["fuente", "periodo", "fila", "columna", "valor", "descargado_en"])
        for r in rows:
            w.writerow([r["name"], r["periodo"], r["fila"], r["columna"], r["valor"], r["descargado_en"]])
    else:
        for r in rows:
            print(f"{r['name']}\t{r['periodo']}\t{r['fila']}\t{r['columna']}\t{r['valor']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Recolector de series del INE (Banco de Datos)")
    ap.add_argument("accion", choices=["init", "run", "status", "export"])
    ap.add_argument("--full", action="store_true", help="recorrer todos los periodos, no solo los recientes")
    ap.add_argument("--dry-run", action="store_true", help="no escribir nada, solo informar")
    ap.add_argument("--source", help="limitar a una fuente")
    ap.add_argument("--ventana", type=int, default=8, help="cuantos periodos recientes verificar (por defecto 8)")
    ap.add_argument("--format", default="csv", choices=["csv", "tsv", "json"])
    ap.add_argument("--out", help="fichero de salida (solo con --format json)")
    args = ap.parse_args()

    conn = db()
    if args.accion == "init":
        return cmd_init(conn)
    if args.accion == "run":
        return run(conn, args.source, args.full, args.dry_run, args.ventana)
    if args.accion == "status":
        return cmd_status(conn)
    if args.accion == "export":
        return cmd_export(conn, args.format, args.out)
    return 1


if __name__ == "__main__":
    sys.exit(main())
