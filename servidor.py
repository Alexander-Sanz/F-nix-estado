import hmac
import os
import platform

from flask import Flask, jsonify, request

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 4096

token = os.environ.get("API_TOKEN")
if not token:
    raise RuntimeError("Configura API_TOKEN antes de iniciar el servicio")


@app.before_request
def validar_peticion():
    if request.endpoint not in {"acciones", "webhook_dot"} or request.method != "POST":
        return
    auth = request.headers.get("Authorization", "")
    expected = f"Bearer {token}"
    if not hmac.compare_digest(auth.encode(), expected.encode()):
        return jsonify(error="Autenticación requerida"), 401
    if not request.is_json:
        return jsonify(error="Se requiere application/json"), 415


@app.post("/acciones")
def acciones():
    if request.get_json(silent=True) != {"action": "status"}:
        return jsonify(error="Se requiere la acción status"), 400
    return jsonify(action="status", estado="activo", python=platform.python_version())


@app.post("/webhook/dot")
def webhook_dot():
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict):
        return jsonify(error="Se requiere un objeto JSON"), 400
    identificador = datos.get("id")
    mensaje = datos.get("mensaje")
    if not isinstance(identificador, str) or not identificador.strip():
        return jsonify(error="Se requiere un id de mensaje"), 400
    if not isinstance(mensaje, str) or not mensaje.strip():
        return jsonify(error="Se requiere un mensaje de texto"), 400
    respuesta = "FENIX-PONG-01" if mensaje.strip() == "FENIX-PING-01" else "Recibido"
    return jsonify(id=identificador, respuesta=respuesta)


@app.errorhandler(413)
def demasiado_grande(error):
    return jsonify(error="La petición supera los 4096 bytes"), 413

import sqlite3
import time
import uuid
from contextlib import closing

CATALOGO = ("Carga 750", "Plataforma 1200")
DB = os.getenv("ORDENES_DB", "/tmp/ordenes-fenix.sqlite3")


@app.post("/v1/ordenes")
def ordenes():
    auth = request.headers.get("Authorization", "").encode()
    def autorizado(key):
        return bool(key) and hmac.compare_digest(auth, ("Bearer " + key).encode())

    agente = autorizado(os.getenv("AGENTE_TOKEN"))
    dot = autorizado(token) or autorizado(os.getenv("DOT_TOKEN"))
    if not (dot or agente):
        return jsonify(error="Autenticación requerida"), 401
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="JSON inválido"), 400
    action = body.get("accion")
    if action not in (("recoger", "devolver") if agente else ("crear", "consultar")):
        return jsonify(error="Acción no permitida"), 403
    i = body.get("id")
    if action != "recoger":
        try:
            if str(uuid.UUID(i, version=4)) != i:
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            return jsonify(error="Se requiere UUID v4"), 400

    with closing(sqlite3.connect(DB)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, producto TEXT, creada INTEGER, recogida INTEGER, completada INTEGER, stock INTEGER)")
        db.execute("BEGIN IMMEDIATE")
        now = int(time.time())
        if action == "recoger":
            row = db.execute("SELECT id,producto FROM jobs WHERE stock IS NULL AND (recogida IS NULL OR recogida<?) ORDER BY rowid LIMIT 1",(now-60,)).fetchone()
            if not row:
                return "", 204
            db.execute("UPDATE jobs SET recogida=? WHERE id=?", (now,row["id"]))
            return jsonify(dict(row))
        if action == "crear":
            product = body.get("producto")
            if product not in CATALOGO or set(body) != {"accion","id","producto"}:
                return jsonify(error="Producto o campos inválidos"), 400
            db.execute("INSERT OR IGNORE INTO jobs(id,producto,creada) VALUES(?,?,?)",(i,product,now))
        row = db.execute("SELECT * FROM jobs WHERE id=?", (i,)).fetchone()
        if not row:
            return jsonify(error="Orden desconocida"), 404
        if action == "crear" and product != row["producto"]:
            return jsonify(error="ID ya usado"), 409
        if action == "devolver":
            stock = body.get("stock")
            if type(stock) is not int or not 0 <= stock <= 10000:
                return jsonify(error="Stock inválido"), 400
            if not row["recogida"] or row["stock"] not in (None,stock):
                return jsonify(error="Estado incompatible"), 409
            db.execute("UPDATE jobs SET stock=?,completada=COALESCE(completada,?) WHERE id=?", (stock,now,i))
            return jsonify(id=i,estado="completada")
        state = "completada" if row["completada"] else "recogida" if row["recogida"] else "pendiente"
        return jsonify(**dict(row),estado=state,origen="catalogo_prueba_fenix")
