"""Monitoreo del ensuciamiento a partir de datos de planta y modelo de ML de su velocidad.

Solo usa lo que mide la planta: temperaturas, caudales y equipos en servicio."""
import numpy as np
import pandas as pd

from .modelo import INTERCAMBIADORES, cp_crudo, lado_crudo

EQ = list(INTERCAMBIADORES.nombre)
# El ensuciamiento actual no se usa como variable: la planta limpia al llegar al umbral, así que
# el modelo nunca ve valores por encima y cerca del umbral su predicción se vuelve errática.
X_COLS = ["T_c_media", "T_h_ent", "m_crudo"]
ESCALA = 1e6


def filtro_kalman(z, en_servicio, q_rf=1e-13, q_vel=1e-16):
    """Estado: ensuciamiento y su velocidad. Al volver de una limpieza se reinicia el ensuciamiento."""
    r = np.nanvar(np.diff(z[:60])) / 2
    F = np.array([[1.0, 1.0], [0.0, 1.0]]); H = np.array([[1.0, 0.0]]); Qp = np.diag([q_rf, q_vel])
    x, P = np.zeros(2), np.diag([1e-8, 1e-10])
    salida = np.full((len(z), 2), np.nan); venia = True
    for t in range(len(z)):
        if not en_servicio[t]:
            venia = False; continue
        if not venia:
            x = np.array([0.0 if np.isnan(z[t]) else z[t], x[1]]); P = np.diag([r, P[1, 1] + 1e-11]); venia = True
        else:
            x = F @ x; P = F @ P @ F.T + Qp
        if not np.isnan(z[t]):
            K = P @ H.T / (H @ P @ H.T + r)
            x = x + (K * (z[t] - H @ x)).ravel(); P = (np.eye(2) - K @ H) @ P
        salida[t] = x
    return salida


def pendiente_local(z, en_servicio, ventana=15):
    n = len(z); salida = np.full(n, np.nan)
    for t in range(n):
        a, b = max(0, t - ventana), min(n, t + ventana + 1)
        if not en_servicio[a:b].all():
            continue
        y, x = z[a:b], np.arange(a, b); ok = ~np.isnan(y)
        if ok.sum() > 10:
            salida[t] = np.polyfit(x[ok], y[ok], 1)[0]
    return salida


def monitorear(med):
    """U aparente, ensuciamiento corregido por condiciones de operación y filtro de Kalman.
    Devuelve una tabla larga: una fila por equipo y por día."""
    filas, T_ent = [], med["T_crudo_in"]
    for i, eq in enumerate(EQ):
        ex = INTERCAMBIADORES.iloc[i]
        Tci, Tco, Thi, Tho = T_ent, med[f"{eq}_T_c_out"], med[f"{eq}_T_h_in"], med[f"{eq}_T_h_out"]
        Tcm = 0.5 * (Tci + Tco)
        Q = 0.5 * (med["m_crudo"] * cp_crudo(Tcm) * (Tco - Tci) + med[f"{eq}_m_h"] * ex.cp_h * (Thi - Tho))
        d1, d2 = Thi - Tco, Tho - Tci
        U = Q / (ex.area * (d1 - d2) / np.log(d1 / d2))
        serv = (med[f"{eq}_en_servicio"] == 1).values
        U[~serv] = np.nan
        h_c = np.array([lado_crudo(T, m)[2] for T, m in zip(Tcm, med["m_crudo"])])
        Rn = (1 / U - 1 / h_c).values
        Rn = Rn - np.polyfit(np.arange(14), Rn[:14], 1)[1]
        k = filtro_kalman(Rn, serv)
        filas.append(pd.DataFrame({"fecha": med["fecha"].values, "dia": np.arange(len(med)), "equipo": eq,
                                   "T_c_media": Tcm.values, "T_h_ent": Thi.values, "m_crudo": med["m_crudo"].values,
                                   "Rf_diario": Rn, "Rf": k[:, 0], "vel": k[:, 1],
                                   "y": pendiente_local(Rn, serv), "en_servicio": serv}))
        T_ent = Tco
    return pd.concat(filas, ignore_index=True)


def entrenar_modelo_velocidad(datos):
    """Gradient Boosting que predice la velocidad de ensuciamiento según las condiciones de operación."""
    from sklearn.ensemble import GradientBoostingRegressor
    d = datos[datos.y.notna()]
    gb = GradientBoostingRegressor(n_estimators=300, max_depth=3, learning_rate=0.05, subsample=0.8, random_state=0)
    gb.fit(d[X_COLS].values, d.y.values * ESCALA)
    gb.rango_Rf_ = d.groupby("equipo").Rf.max().to_dict()   # rango visto en el entrenamiento
    return gb
