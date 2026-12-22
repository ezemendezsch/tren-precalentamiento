"""Simulación económica de políticas de limpieza y optimización de umbrales."""
import numpy as np
import pandas as pd

from . import modelo as M
from .monitoreo import EQ, ESCALA, X_COLS

SUCIOS = ["E-104", "E-105", "E-106"]
IDX = {eq: i for i, eq in enumerate(EQ)}
BBL_DIA = M.CRUDO["m"] * 86400 / (870 * 0.159)     # unos 50.000 bbl/d

COSTOS = dict(gas_USD_GJ=5.0,
              limpieza_USD={"E-104": 30_000, "E-105": 30_000, "E-106": 60_000},
              dias_limpieza=7, eficacia=0.95,
              Q_horno_max_MW=32.0, margen_USD_bbl=6.0, CO2_USD_t=0.0)

# Resultado de la optimización de la parte 3, en m2K/W
UMBRALES = {"E-104": 0.7e-3, "E-105": 1.2e-3, "E-106": 2.4e-3}

GRILLA = {"E-104": [0.4e-3, 0.7e-3, 1.0e-3, 1.2e-3],
          "E-105": [0.6e-3, 0.9e-3, 1.2e-3, 1.5e-3],
          "E-106": [0.8e-3, 1.2e-3, 1.6e-3, 2.0e-3, 2.4e-3]}


def simular_politica(umbrales=None, motor="real", gb=None, dias=1095, semilla=7, costos=COSTOS,
                     calendario=None, registrar=False, Rf0=None, dia0=0, limpieza_en_curso=None):
    """Simula la unidad día por día con una política de limpieza.

    umbrales: limpiar un equipo cuando su ensuciamiento supera su umbral, de a una limpieza por vez.
    calendario: alternativa con fechas fijas, {equipo: [días]}.
    motor 'real': ensuciamiento de Ebert-Panchal, hace de planta. Motor 'ml': modelo de ML, para planificar.
    Rf0, dia0 y limpieza_en_curso permiten arrancar desde el estado actual de la planta."""
    rng = np.random.default_rng(semilla)
    Rf = np.zeros(len(EQ)) if Rf0 is None else np.array(Rf0, float)
    en_limpieza, fin_limpieza = (None, -1) if limpieza_en_curso is None else limpieza_en_curso
    tot = dict(gas=0.0, limpiezas=0.0, produccion=0.0, co2_t=0.0, n_limpiezas=0)
    eventos, reg = [], []

    def iniciar(eq, d):
        tot["limpiezas"] += costos["limpieza_USD"][eq]; tot["n_limpiezas"] += 1
        eventos.append((d, eq))
        return eq, d + costos["dias_limpieza"]

    for d in range(dias):
        T_in = 22 + 7 * np.cos(2 * np.pi * (d + dia0) / 365) + rng.normal(0, 1.0)
        m_c = M.CRUDO["m"] * (1 + rng.normal(0, 0.03))
        cond_h = [(mh * (1 + rng.normal(0, 0.03)), Th + rng.normal(0, 2.0))
                  for mh, Th in zip(M.INTERCAMBIADORES.m_h, M.INTERCAMBIADORES.T_h_in)]

        if en_limpieza is not None and d >= fin_limpieza:
            Rf[IDX[en_limpieza]] *= 1 - costos["eficacia"]; en_limpieza = None

        if en_limpieza is None and calendario is not None:
            hoy = [eq for eq, fechas in calendario.items() if d in fechas]
            if hoy:
                en_limpieza, fin_limpieza = iniciar(hoy[0], d)
        elif en_limpieza is None and umbrales is not None:
            pasados = {eq: Rf[IDX[eq]] / umbrales[eq] for eq in SUCIOS if Rf[IDX[eq]] >= umbrales[eq]}
            if pasados:
                en_limpieza, fin_limpieza = iniciar(max(pasados, key=pasados.get), d)

        fuera = {en_limpieza} if en_limpieza else set()
        CIT, res = M.resolver_tren(T_in, m_c, Rf, fuera, cond_h)
        Q, fuel = M.horno(CIT, m_c)
        carga = 1.0
        if Q > costos["Q_horno_max_MW"] * 1e6:
            carga = costos["Q_horno_max_MW"] * 1e6 / Q
            fuel *= carga
        fuel_kg = fuel * 86400
        tot["gas"] += fuel_kg * M.HORNO["PCI"] / 1e9 * costos["gas_USD_GJ"]
        tot["co2_t"] += fuel_kg * M.HORNO["kgCO2_kg"] / 1000
        tot["produccion"] += (1 - carga) * BBL_DIA * (m_c / M.CRUDO["m"]) * costos["margen_USD_bbl"]

        activos = [eq for eq in SUCIOS if eq not in fuera]
        if motor == "real":
            for eq in activos:
                r = res[IDX[eq]]
                Rf[IDX[eq]] = max(0.0, Rf[IDX[eq]] + M.tasa_fouling(r["Re"], r["Pr"], r["tau"], r["T_film"]) * 86400)
        elif activos:
            filas = [{"T_c_media": 0.5 * (res[IDX[eq]]["T_c_in"] + res[IDX[eq]]["T_c_out"]),
                      "T_h_ent": cond_h[IDX[eq]][1], "m_crudo": m_c, "Rf": Rf[IDX[eq]]} for eq in activos]
            X = np.array([[f[c] for c in X_COLS] for f in filas])
            for eq, v in zip(activos, gb.predict(X) / ESCALA):
                Rf[IDX[eq]] = max(0.0, Rf[IDX[eq]] + v)

        if registrar:
            reg.append(dict(dia=d, CIT=CIT, Q_MW=Q / 1e6, carga=carga, en_limpieza=en_limpieza,
                            **{f"{eq}_Rf": Rf[IDX[eq]] for eq in SUCIOS}))

    tot["co2"] = tot["co2_t"] * costos["CO2_USD_t"]
    tot["total"] = tot["gas"] + tot["limpiezas"] + tot["produccion"] + tot["co2"]
    return tot, eventos, (pd.DataFrame(reg) if registrar else None)


def optimizar(gb, costos=COSTOS, grilla=GRILLA, semilla=99):
    """Búsqueda por coordenadas de los umbrales, usando el modelo de ML para simular."""
    memo = {}

    def costo(u):
        clave = tuple(u[eq] for eq in SUCIOS)
        if clave not in memo:
            memo[clave] = simular_politica(u, motor="ml", gb=gb, semilla=semilla, costos=costos)[0]["total"]
        return memo[clave]

    u = {eq: grilla[eq][len(grilla[eq]) // 2] for eq in SUCIOS}
    mejor = costo(u)
    for _ in range(5):
        mejoro = False
        for eq in SUCIOS:
            for v in grilla[eq]:
                c = costo({**u, eq: v})
                if c < mejor - 1:
                    mejor, u, mejoro = c, {**u, eq: v}, True
        if not mejoro:
            break
    return u
