"""Planta virtual: una unidad de crudo simulada que opera desde el 1/1/2026 siguiendo el plan optimizado.

Es determinística: para una misma fecha siempre da los mismos datos, como una planta real
que va acumulando historia. Sobre esos datos se calcula el estado que ve el ingeniero."""
from datetime import date, timedelta
from functools import lru_cache

import numpy as np
import pandas as pd

from . import modelo as M
from .limpiezas import SUCIOS, UMBRALES, COSTOS, simular_politica
from .monitoreo import EQ, monitorear, entrenar_modelo_velocidad

INICIO = date(2026, 1, 1)
HORIZONTE = 1826                  # hasta el 31/12/2030
DIAS_AVISO = 30                   # se avisa cuando falta menos que esto para el umbral


@lru_cache(maxsize=1)
def historia_completa():
    """Toda la historia de la planta virtual. Las limpiezas siguen la política optimizada."""
    _, eventos, _ = simular_politica(UMBRALES, motor="real", dias=HORIZONTE, semilla=7)
    limpiezas = {eq: [d for d, e in eventos if e == eq] for eq in SUCIOS}
    med, real = M.simular(HORIZONTE, limpiezas=limpiezas, semilla=42, fecha_inicio=str(INICIO))
    return med, real, limpiezas


def _tren_limpio(med):
    """CIT y gas que tendría la unidad con el tren limpio, en las mismas condiciones medidas."""
    CIT, fuel = [], []
    for _, f in med.iterrows():
        cond_h = [(f[f"{eq}_m_h"], f[f"{eq}_T_h_in"]) for eq in EQ]
        c, _ = M.resolver_tren(f["T_crudo_in"], f["m_crudo"], np.zeros(len(EQ)), set(), cond_h)
        CIT.append(c); fuel.append(M.horno(c, f["m_crudo"])[1])
    return np.array(CIT), np.array(fuel)


def _usd_gas(kg):
    return kg * M.HORNO["PCI"] / 1e9 * COSTOS["gas_USD_GJ"]


def calcular_estado(hoy=None):
    """Estado de la planta al cierre de `hoy`. Devuelve (estado, historial, plan)."""
    hoy = hoy or date.today()
    med_full, _, limpiezas = historia_completa()
    n = int(np.clip((hoy - INICIO).days + 1, 60, HORIZONTE))
    hoy = INICIO + timedelta(days=n - 1)
    med = med_full.iloc[:n].reset_index(drop=True)

    datos = monitorear(med)
    gb = entrenar_modelo_velocidad(datos)

    # historial diario
    CIT_limpio, fuel_limpio = _tren_limpio(med)
    hist = pd.DataFrame({"fecha": med["fecha"], "CIT": med["CIT"], "CIT_limpio": CIT_limpio,
                         "gas_extra_kg": (med["fuel_kg_s"] - fuel_limpio) * 86400})
    hist["en_limpieza"] = ""
    for eq in SUCIOS:
        fuera = med[f"{eq}_en_servicio"] == 0
        hist.loc[fuera, "en_limpieza"] = eq
        d = datos[datos.equipo == eq].reset_index(drop=True)
        hist[f"{eq}_Rf"] = d["Rf"]
        hist[f"{eq}_Rf_diario"] = d["Rf_diario"]

    # equipo en limpieza ahora
    en_curso = None
    for eq in SUCIOS:
        for s in limpiezas[eq]:
            if s <= n - 1 < s + COSTOS["dias_limpieza"]:
                en_curso = (eq, s + COSTOS["dias_limpieza"] - (n - 1))

    # estado actual de cada equipo: último valor del filtro de Kalman
    Rf0 = np.zeros(len(EQ))
    equipos = {}
    for i, eq in enumerate(EQ):
        d = datos[(datos.equipo == eq) & datos.Rf.notna()]
        ult = d.iloc[-1]
        Rf0[i] = ult.Rf
        equipos[eq] = dict(Rf=float(ult.Rf), vel_dia=float(ult.vel), en_servicio=bool(med[f"{eq}_en_servicio"].iloc[-1]))

    # plan para los próximos 12 meses, simulado con el modelo de ML desde el estado actual
    _, eventos, _ = simular_politica(UMBRALES, motor="ml", gb=gb, dias=365, semilla=99, Rf0=Rf0, dia0=n,
                                     limpieza_en_curso=en_curso)
    plan = pd.DataFrame([{"equipo": eq, "inicio": hoy + timedelta(days=d + 1),
                          "fin": hoy + timedelta(days=d + 1 + COSTOS["dias_limpieza"])} for d, eq in eventos])

    for eq in SUCIOS:
        e = equipos[eq]
        e["umbral"] = UMBRALES[eq]
        e["porcentaje_umbral"] = 100 * e["Rf"] / UMBRALES[eq]
        prox = plan[plan.equipo == eq]
        e["proxima_limpieza"] = str(prox.inicio.iloc[0]) if len(prox) else None
        e["dias_hasta_limpieza"] = int((prox.inicio.iloc[0] - hoy).days) if len(prox) else None
        e["fuera_de_rango_modelo"] = bool(e["Rf"] > 1.05 * gb.rango_Rf_.get(eq, np.inf))
        if en_curso and en_curso[0] == eq:
            e["situacion"] = "en_limpieza"; e["dias_para_volver"] = int(en_curso[1])
        elif e["Rf"] >= UMBRALES[eq]:
            e["situacion"] = "umbral_superado"
        elif e["dias_hasta_limpieza"] is not None and e["dias_hasta_limpieza"] <= DIAS_AVISO:
            e["situacion"] = "programar_limpieza"
        else:
            e["situacion"] = "normal"

    sem = hist.iloc[-7:]
    anio = hist[pd.to_datetime(hist.fecha).dt.year == hoy.year]
    gas_sem_kg = float(sem.gas_extra_kg.sum())
    estado = dict(
        fecha=str(hoy), dias_de_historia=n,
        semana=dict(desde=str(sem.fecha.iloc[0].date()), hasta=str(hoy),
                    CIT_medio=float(sem.CIT.mean()), CIT_limpio_medio=float(sem.CIT_limpio.mean()),
                    perdida_CIT=float((sem.CIT_limpio - sem.CIT).mean()),
                    gas_extra_t=gas_sem_kg / 1000, gas_extra_USD=_usd_gas(gas_sem_kg),
                    CO2_extra_t=gas_sem_kg * M.HORNO["kgCO2_kg"] / 1000),
        anio=dict(anio=hoy.year, gas_extra_USD=_usd_gas(float(anio.gas_extra_kg.sum())),
                  CO2_extra_t=float(anio.gas_extra_kg.sum()) * M.HORNO["kgCO2_kg"] / 1000,
                  limpiezas=int(sum(1 for eq in SUCIOS for s in limpiezas[eq]
                                    if (INICIO + timedelta(days=s)).year == hoy.year and s <= n - 1))),
        equipos=equipos,
        limpieza_en_curso=en_curso[0] if en_curso else None,
        proxima_limpieza=(dict(equipo=plan.equipo.iloc[0], inicio=str(plan.inicio.iloc[0])) if len(plan) else None),
        supuestos=dict(precio_gas_USD_GJ=COSTOS["gas_USD_GJ"], dias_limpieza=COSTOS["dias_limpieza"],
                       dias_aviso=DIAS_AVISO),
    )
    return estado, hist, plan
