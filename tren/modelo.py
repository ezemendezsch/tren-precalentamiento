"""Modelo físico del tren de precalentamiento: crudo, intercambiadores, horno y ensuciamiento.

Los parámetros son valores típicos de bibliografía, no de una refinería real."""
import numpy as np
import pandas as pd

R_GAS = 8.314  # J/mol/K

# ---------------------------------------------------------------
# Propiedades del crudo en función de la temperatura, en °C
# ---------------------------------------------------------------
def cp_crudo(T):      # J/kg/K
    return (1.80 + 0.0035 * T) * 1000

def rho_crudo(T):     # kg/m3
    return 870 - 0.65 * T

def mu_crudo(T):      # Pa.s, ajuste tipo Andrade: 10 cP a 25 °C y 0,6 cP a 250 °C
    return np.exp(-11.149 + 1951 / (T + 273.15))

def k_crudo(T):       # W/m/K
    return 0.135 - 0.0001 * T

# ---------------------------------------------------------------
# Caso base
# ---------------------------------------------------------------
CRUDO = dict(m=80.0, T_in=22.0)   # kg/s, unos 50.000 bbl/d; °C
D_TUBO = 0.0212                    # m, diámetro interno
V_DISENO = 2.0                     # m/s, velocidad del crudo en tubos a caudal nominal

# orden en que el crudo atraviesa los equipos
INTERCAMBIADORES = pd.DataFrame([
    # nombre, corriente caliente, m_h kg/s, T_h_in °C, cp_h J/kg/K, h_h W/m2/K, área m2
    ["E-101", "Reflujo circulante de tope", 30, 170, 2500, 1200, 450],
    ["E-102", "Kerosene producto",          12, 205, 2550, 1100, 120],
    ["E-103", "Reflujo circulante de gasoil", 35, 265, 2700, 1300, 400],
    ["E-104", "Gasoil producto",            15, 285, 2650, 1100, 120],
    ["E-105", "Gasoil atmosférico pesado",   8, 330, 2800, 1000,  80],
    ["E-106", "Residuo atmosférico",        35, 345, 2750,  900, 450],
], columns=["nombre", "corriente", "m_h", "T_h_in", "cp_h", "h_h", "area"])

HORNO = dict(COT=365.0, eficiencia=0.85, PCI=47e6,   # °C, -, J/kg de fuel gas
             precio_GJ=5.0, kgCO2_kg=2.75)             # USD/GJ, kg CO2/kg fuel

# Ebert-Panchal: dRf/dt = alfa Re^-0.66 Pr^-0.33 exp(-E/(R Tfilm)) - gamma tau_w
FOULING = dict(E=48_000.0, alfa=None, gamma=None)

# ---------------------------------------------------------------
# Correlaciones del lado crudo
# ---------------------------------------------------------------
def lado_crudo(T, m, m_nom=CRUDO["m"]):
    """Re, Pr, h y tensión de corte en pared para el crudo a T °C y caudal m."""
    rho, mu, cp, k = rho_crudo(T), mu_crudo(T), cp_crudo(T), k_crudo(T)
    v = V_DISENO * (m / m_nom) * (rho_crudo(150) / rho)
    Re = rho * v * D_TUBO / mu
    Pr = cp * mu / k
    f = (0.790 * np.log(Re) - 1.64) ** -2                       # Petukhov
    Nu = (f / 8) * (Re - 1000) * Pr / (1 + 12.7 * np.sqrt(f / 8) * (Pr ** (2 / 3) - 1))  # Gnielinski
    h = Nu * k / D_TUBO
    tau = 0.0396 * rho * v ** 2 * Re ** -0.25
    return Re, Pr, h, tau

def eps_contracorriente(NTU, Cr):
    """Efectividad en contracorriente. Representa varias corazas en serie, como es habitual
    en los equipos calientes del tren, donde una sola coraza 1-2 tendría cruce de temperaturas."""
    if abs(1 - Cr) < 1e-9:
        return NTU / (1 + NTU)
    e = np.exp(-NTU * (1 - Cr))
    return (1 - e) / (1 - Cr * e)

def tasa_fouling(Re, Pr, tau, T_film):
    """dRf/dt en m2K/W por segundo."""
    dep = FOULING["alfa"] * Re ** -0.66 * Pr ** -0.33 * np.exp(-FOULING["E"] / (R_GAS * (T_film + 273.15)))
    return dep - FOULING["gamma"] * tau

def resolver_intercambiador(T_c_in, m_c, ex, Rf, m_h=None, T_h_in=None):
    """Resuelve un equipo por ε-NTU. Devuelve salidas, calor y temperatura de película."""
    m_h = ex.m_h if m_h is None else m_h
    T_h_in = ex.T_h_in if T_h_in is None else T_h_in
    T_c_out = T_c_in + 20                         # estimación inicial
    for _ in range(4):                            # las propiedades dependen de la T media
        T_c_m = 0.5 * (T_c_in + T_c_out)
        Re, Pr, h_c, tau = lado_crudo(T_c_m, m_c)
        U = 1 / (1 / h_c + 1 / ex.h_h + 1e-4 + Rf)  # 1e-4: pared + ensuciamiento lado caliente fijo
        C_c, C_h = m_c * cp_crudo(T_c_m), m_h * ex.cp_h
        C_min, C_max = min(C_c, C_h), max(C_c, C_h)
        eps = eps_contracorriente(U * ex.area / C_min, C_min / C_max)
        Q = eps * C_min * (T_h_in - T_c_in)
        T_c_out = T_c_in + Q / C_c
    T_h_out = T_h_in - Q / C_h
    T_h_m = 0.5 * (T_h_in + T_h_out)
    flujo = U * (T_h_m - T_c_m)                   # W/m2
    T_sup = T_c_m + flujo / h_c                   # superficie del depósito, lado crudo
    T_film = T_c_m + 0.55 * (T_sup - T_c_m)
    return dict(T_c_out=T_c_out, T_h_out=T_h_out, Q=Q, U=U, Re=Re, Pr=Pr, tau=tau, T_film=T_film)

def resolver_tren(T_in, m_c, Rf, fuera_de_servicio=None, cond_h=None):
    """Recorre los equipos en serie. Un equipo fuera de servicio se baipasea."""
    fuera_de_servicio = fuera_de_servicio or set()
    T = T_in
    res = []
    for i, ex in enumerate(INTERCAMBIADORES.itertuples(index=False)):
        m_h, T_h_in = (cond_h[i] if cond_h is not None else (None, None))
        if ex.nombre in fuera_de_servicio:
            res.append(dict(T_c_in=T, T_c_out=T, T_h_out=np.nan, Q=0.0, U=np.nan, Re=np.nan,
                            Pr=np.nan, tau=np.nan, T_film=np.nan))
            continue
        r = resolver_intercambiador(T, m_c, ex, Rf[i], m_h, T_h_in)
        r["T_c_in"] = T
        res.append(r)
        T = r["T_c_out"]
    return T, res

def horno(CIT, m_c):
    T_m = 0.5 * (CIT + HORNO["COT"])
    Q = m_c * cp_crudo(T_m) * (HORNO["COT"] - CIT)   # W
    fuel = Q / (HORNO["eficiencia"] * HORNO["PCI"])  # kg/s
    return Q, fuel

def calibrar_fouling(tasa_objetivo_dia=1.0e-5, T_film_umbral=160.0):
    """Ajusta alfa para que E-106 limpio se ensucie a la tasa objetivo, y gamma para que
    por debajo de T_film_umbral la remoción supere a la deposición."""
    FOULING["alfa"], FOULING["gamma"] = 1.0, 0.0
    _, res = resolver_tren(CRUDO["T_in"], CRUDO["m"], np.zeros(len(INTERCAMBIADORES)))
    r = res[-1]
    base = r["Re"] ** -0.66 * r["Pr"] ** -0.33
    dep_umbral = base * np.exp(-FOULING["E"] / (R_GAS * (T_film_umbral + 273.15)))
    dep_actual = base * np.exp(-FOULING["E"] / (R_GAS * (r["T_film"] + 273.15)))
    objetivo = tasa_objetivo_dia / 86400
    FOULING["alfa"] = objetivo / (dep_actual - dep_umbral)
    FOULING["gamma"] = FOULING["alfa"] * dep_umbral / r["tau"]

# ---------------------------------------------------------------
# Simulación diaria de la operación
# ---------------------------------------------------------------
def simular(dias=730, limpiezas=None, dias_limpieza=7, Rf0=None, ruido=True, semilla=42,
            fecha_inicio="2025-01-01"):
    """limpiezas: dict {nombre_equipo: [día de inicio de cada limpieza, ...]}.
    Devuelve dos DataFrames: lo que mediría la planta y el estado real que no se mide."""
    rng = np.random.default_rng(semilla)
    limpiezas = limpiezas or {}
    n = len(INTERCAMBIADORES)
    Rf = np.zeros(n) if Rf0 is None else np.array(Rf0, float)
    fechas = pd.date_range(fecha_inicio, periods=dias, freq="D")
    medido, real = [], []
    for d, fecha in enumerate(fechas):
        # perturbaciones de operación
        T_in = 22 + 7 * np.cos(2 * np.pi * d / 365) + (rng.normal(0, 1.0) if ruido else 0)
        m_c = CRUDO["m"] * (1 + (rng.normal(0, 0.03) if ruido else 0))
        cond_h = [(m_h * (1 + (rng.normal(0, 0.03) if ruido else 0)),
                   T_h + (rng.normal(0, 2.0) if ruido else 0))
                  for m_h, T_h in zip(INTERCAMBIADORES.m_h, INTERCAMBIADORES.T_h_in)]
        fuera = {eq for eq, inicios in limpiezas.items()
                 for s in inicios if s <= d < s + dias_limpieza}
        # al terminar la limpieza el equipo vuelve casi limpio
        for i, eq in enumerate(INTERCAMBIADORES.nombre):
            if any(d == s + dias_limpieza for s in limpiezas.get(eq, [])):
                Rf[i] = 0.05 * Rf[i]
        CIT, res = resolver_tren(T_in, m_c, Rf, fuera, cond_h)
        Q_h, fuel = horno(CIT, m_c)

        fila_m = dict(fecha=fecha, m_crudo=m_c, T_crudo_in=T_in, CIT=CIT,
                      fuel_kg_s=fuel, Q_horno_MW=Q_h / 1e6)
        fila_r = dict(fecha=fecha)
        for i, (eq, r) in enumerate(zip(INTERCAMBIADORES.nombre, res)):
            fila_m[f"{eq}_T_c_out"] = r["T_c_out"]
            fila_m[f"{eq}_T_h_in"] = cond_h[i][1]
            fila_m[f"{eq}_T_h_out"] = r["T_h_out"]
            fila_m[f"{eq}_m_h"] = cond_h[i][0]
            fila_m[f"{eq}_en_servicio"] = int(eq not in fuera)
            fila_r[f"{eq}_Rf"] = Rf[i]
            fila_r[f"{eq}_T_film"] = r["T_film"]
            fila_r[f"{eq}_Q_MW"] = r["Q"] / 1e6
            # el ensuciamiento avanza solo si el equipo está en servicio
            if eq not in fuera:
                Rf[i] = max(0.0, Rf[i] + tasa_fouling(r["Re"], r["Pr"], r["tau"], r["T_film"]) * 86400)
        medido.append(fila_m)
        real.append(fila_r)

    medido, real = pd.DataFrame(medido), pd.DataFrame(real)
    if ruido:  # ruido de instrumentos
        for c in medido.columns:
            if c.endswith(("T_c_out", "T_h_in", "T_h_out")) or c in ("CIT", "T_crudo_in"):
                medido[c] = medido[c] + rng.normal(0, 0.5, len(medido))
            elif c.endswith("m_h") or c == "m_crudo":
                medido[c] = medido[c] * (1 + rng.normal(0, 0.01, len(medido)))
    return medido, real


calibrar_fouling()
