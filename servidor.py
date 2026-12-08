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
