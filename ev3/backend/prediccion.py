"""
Kairós - Módulo de Machine Learning (mantención predictiva)
===========================================================
Modelo de regresión lineal (aprendizaje supervisado) que se reentrena con cada
consulta sobre la ventana de mediciones más recientes.

Idea: el desgaste de un polín no detiene la correa de golpe; la velocidad baja
de a poco (ver 5 porqués). Si la tendencia es clara, el modelo estima cuánto
falta para que la velocidad salga de la banda permitida (nominal ± umbral) y
avisa ANTES de que se genere la alerta.

Salida:
  tendencia   BAJANDO | SUBIENDO | ESTABLE | SIN_TENDENCIA_CLARA
  riesgo      ALTO (< 10 min o ya fuera) | MEDIO (< 60 min) | BAJO
  minutos_hasta_umbral   estimación del cruce del límite
  anomalia    True si la última medición se aleja > 3 desviaciones del modelo

Implementado en Python puro (mínimos cuadrados) para no agregar dependencias;
es el mismo modelo que sklearn.linear_model.LinearRegression con una variable.
"""

from math import sqrt

MIN_MUESTRAS = 8
R2_MINIMO = 0.5            # bajo esto, la tendencia no es confiable
PENDIENTE_ESTABLE = 0.02   # m/s por hora; bajo esto se considera estable


def ajustar(xs, ys):
    """Regresión lineal por mínimos cuadrados. Devuelve (intercepto, pendiente, r2)."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    if sxx == 0:
        return my, 0.0, 0.0
    b = sxy / sxx
    a = my - b * mx
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (a + b * x)) ** 2 for x, y in zip(xs, ys))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    return a, b, r2


def predecir(muestras, nominal, umbral):
    """
    muestras: lista cronológica de (segundos, velocidad_m_s).
    nominal: velocidad nominal (m/s). umbral: desviación permitida (%).
    """
    if len(muestras) < MIN_MUESTRAS:
        return {"modelo": "regresion_lineal", "listo": False,
                "motivo": f"se necesitan al menos {MIN_MUESTRAS} mediciones", "muestras": len(muestras)}

    t0 = muestras[0][0]
    xs = [t - t0 for t, _ in muestras]
    ys = [v for _, v in muestras]
    a, b, r2 = ajustar(xs, ys)

    lim_inf = nominal * (1 - umbral / 100.0)
    lim_sup = nominal * (1 + umbral / 100.0)
    x_ult = xs[-1]
    v_modelo = a + b * x_ult
    pendiente_h = b * 3600.0

    # anomalía: residuo de la última medición frente a la dispersión del modelo
    residuos = [y - (a + b * x) for x, y in zip(xs, ys)]
    sd = sqrt(sum(r * r for r in residuos[:-1]) / max(len(residuos) - 2, 1))
    anomalia = bool(sd > 0 and abs(residuos[-1]) > 3 * sd)

    if r2 < R2_MINIMO or abs(pendiente_h) < PENDIENTE_ESTABLE:
        tendencia = "ESTABLE" if abs(pendiente_h) < PENDIENTE_ESTABLE else "SIN_TENDENCIA_CLARA"
        minutos = None
    else:
        tendencia = "BAJANDO" if b < 0 else "SUBIENDO"
        limite = lim_inf if b < 0 else lim_sup
        x_cruce = (limite - a) / b
        minutos = max(0.0, (x_cruce - x_ult) / 60.0)

    fuera = not (lim_inf <= ys[-1] <= lim_sup)
    if fuera or (minutos is not None and minutos < 10):
        riesgo = "ALTO"
    elif minutos is not None and minutos < 60:
        riesgo = "MEDIO"
    else:
        riesgo = "BAJO"

    return {
        "modelo": "regresion_lineal",
        "listo": True,
        "muestras": len(muestras),
        "pendiente_m_s_por_hora": round(pendiente_h, 4),
        "r2": round(r2, 3),
        "velocidad_modelo": round(v_modelo, 3),
        "limite_inferior": round(lim_inf, 3),
        "limite_superior": round(lim_sup, 3),
        "tendencia": tendencia,
        "minutos_hasta_umbral": round(minutos, 1) if minutos is not None else None,
        "riesgo": riesgo,
        "anomalia": anomalia,
    }
