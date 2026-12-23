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

# Consulta bajo demanda. La versión 1 sigue disponible para agentes externos.
import json
import hashlib

STOCK_PRUEBA = dict(zip(CATALOGO, (3, 2)))


def firma(datos):
    key = os.environ["AGENTE_TOKEN"].encode()
    payload = json.dumps(datos, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(key, b"fenix-recibo-v2:"+payload, hashlib.sha256).hexdigest()


def agente_catalogo(identificador, producto):
    return dict(id=identificador, producto=producto, stock=STOCK_PRUEBA[producto],
                origen="catalogo_prueba_fenix", estado="completada")


@app.post("/v2/ordenes")
def ordenes_v2():
    key = os.getenv("DOT_TOKEN")
    auth = request.headers.get("Authorization", "").encode()
    if not (key and hmac.compare_digest(auth, ("Bearer "+key).encode())) and not identidad_actions(auth):
        return jsonify(error="Autenticación requerida"), 401
    if not os.getenv("AGENTE_TOKEN"):
        return jsonify(error="Agente no configurado"), 503
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="JSON inválido"), 400
    i = data.get("id")
    try:
        if str(uuid.UUID(i, version=4)) != i:
            raise ValueError
    except (TypeError, ValueError, AttributeError):
        return jsonify(error="UUID v4 inválido"), 400
    op = data.get("accion")
    if op == "crear" and set(data)=={"accion","id","producto"} and data["producto"] in CATALOGO:
        product = data["producto"]
    elif op == "consultar" and set(data)=={"accion","id"}:
        product = None
    elif op == "restaurar" and set(data)=={"accion","id","recibo"}:
        receipt = data["recibo"]
        if not isinstance(receipt,dict) or not isinstance(receipt.get("datos"),dict):
            return jsonify(error="Recibo inválido"), 400
        result = receipt["datos"]
        if result.get("id") != i or not hmac.compare_digest(firma(result).encode(),str(receipt.get("firma")).encode()):
            return jsonify(error="Recibo rechazado"), 403
        product = result["producto"]
    else:
        return jsonify(error="Orden no admitida"), 400

    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS catalog_jobs(id TEXT PRIMARY KEY, producto TEXT, recibo TEXT)")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT producto,recibo FROM catalog_jobs WHERE id=?", (i,)).fetchone()
        if row:
            if product and product != row[0]:
                return jsonify(error="ID ocupado"), 409
            receipt = json.loads(row[1])
            if op=="restaurar" and receipt!=data["recibo"]:
                return jsonify(error="Recibo distinto"), 409
        elif op=="consultar":
            return jsonify(error="Sin registro local"), 404
        else:
            db.execute("INSERT INTO catalog_jobs VALUES(?,?,NULL)", (i,product))
            if op=="crear":
                start = time.time_ns()
                result = agente_catalogo(i,product)
                result.update(registrada_ns=start, completada_ns=time.time_ns())
                receipt = dict(datos=result, firma=firma(result))
            db.execute("UPDATE catalog_jobs SET recibo=? WHERE id=?", (json.dumps(receipt),i))
        response = jsonify(recibo=receipt)
        response.headers["Cache-Control"]="no-store"
        return response


import jwt

ISSUER = "https://token.actions.githubusercontent.com"
JWKS = jwt.PyJWKClient(ISSUER+"/.well-known/jwks", timeout=6)
WORKFLOW = "Alexander-Sanz/F-nix-Prueba-eender/.github/workflows/fenix.yml@refs/heads/main"


def identidad_actions(auth):
    if not auth.startswith(b"GitHubOIDC ") or len(auth)>10000:
        return False
    try:
        raw = auth.split(b" ",1)[1].decode("ascii")
        signing = JWKS.get_signing_key_from_jwt(raw)
        claims = jwt.decode(raw, signing.key, algorithms=["RS256"], issuer=ISSUER,
            audience="https://f-nix-estado.onrender.com/v2/ordenes",
            options={"require":["exp","iat","nbf","sub"]})
        required = {"repository_id":"1490571480", "repository_visibility":"private",
                    "actor_id":"180722048", "event_name":"issue_comment",
                    "workflow_ref":WORKFLOW, "ref":"refs/heads/main"}
        return all(claims.get(k)==v for k,v in required.items())
    except (jwt.PyJWTError,ValueError,TypeError,KeyError):
        return False
