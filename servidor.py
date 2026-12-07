import hmac
import os
import platform

from flask import Flask, jsonify, request

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 4096
@app.route("/")
def index():
    return "OK"
    
import urllib.request
import json

@app.route("/enviar", methods=["POST"])
def enviar():
    datos = request.get_json(silent=True) or {}
    destino = datos.get("url")
    mensaje = datos.get("mensaje", "")

    if not destino:
        return jsonify({"error": "Falta la 'url' de destino"}), 400

    cuerpo = json.dumps({"mensaje": mensaje}).encode("utf-8")
    peticion = urllib.request.Request(
        destino,
        data=cuerpo,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    try:
        with urllib.request.urlopen(peticion, timeout=10) as respuesta:
            return jsonify({
                "estado": "enviado",
                "codigo_http": respuesta.status
            })
    except Exception as e:
        return jsonify({"error": str(e)}), 500
token = os.environ.get("API_TOKEN")
if not token:
    raise RuntimeError("Configura API_TOKEN antes de iniciar el servicio")


@app.post("/acciones")
def acciones():
    auth = request.headers.get("Authorization", "")
    expected = f"Bearer {token}"
    if not hmac.compare_digest(auth.encode(), expected.encode()):
        return jsonify(error="Autenticación requerida"), 401
    if not request.is_json:
        return jsonify(error="Se requiere application/json"), 415
    if request.get_json(silent=True) != {"action": "status"}:
        return jsonify(error="Se requiere la acción status"), 400
    return jsonify(action="status", estado="activo", python=platform.python_version())


@app.errorhandler(413)
def demasiado_grande(error):
    return jsonify(error="La petición supera los 4096 bytes"), 413
