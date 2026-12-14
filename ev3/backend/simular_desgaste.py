"""
Simulador de desgaste para probar el módulo de Machine Learning sin Wokwi.

Envía mediciones por la API REST (POST /api/mediciones) imitando un polín que
se desgasta: la velocidad parte cerca de 1,00 m/s y baja de a poco, con ruido.

Uso (con el backend corriendo en otra terminal):
    python simular_desgaste.py                 # 40 mediciones, una cada 5 s
    python simular_desgaste.py --intervalo 1   # más rápido, para una demo
"""
import argparse
import json
import random
import time
import urllib.request

p = argparse.ArgumentParser()
p.add_argument("--url", default="http://localhost:5000")
p.add_argument("--n", type=int, default=40)
p.add_argument("--intervalo", type=float, default=5.0)
p.add_argument("--caida", type=float, default=0.0018, help="m/s que baja en cada medición")
p.add_argument("--sesion", type=int, default=99)
a = p.parse_args()

random.seed(7)
for i in range(1, a.n + 1):
    v = round(max(0.80, 1.005 - a.caida * i + random.uniform(-0.004, 0.004)), 3)
    cuerpo = {"id": f"S{a.sesion}-M{i}", "sesion": a.sesion, "medicion": i,
              "nominal": 1.0, "actual": v, "umbral": 5}
    req = urllib.request.Request(a.url + "/api/mediciones", data=json.dumps(cuerpo).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req) as r:
        m = json.loads(r.read())
    with urllib.request.urlopen(a.url + "/api/prediccion?ventana=30") as r:
        pr = json.loads(r.read())
    extra = (f"tendencia={pr['tendencia']:<20} riesgo={pr['riesgo']:<5} "
             f"min_hasta_umbral={pr['minutos_hasta_umbral']}") if pr.get("listo") else pr.get("motivo")
    print(f"{m['id_medicion']:>7}  v={v:.3f}  {m['estado']:<6}  | ML: {extra}")
    time.sleep(a.intervalo)
