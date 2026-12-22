"""Dashboard del tren de precalentamiento de crudo.

Lee los datos que deja la automatización semanal en datos/ e informes/.
Si no están, los calcula en el momento con la planta virtual."""
import json
from datetime import date
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

RAIZ = Path(__file__).parent
COLOR = {"E-104": "#257de0", "E-105": "#f47230", "E-106": "#00b894"}
TINTA, TINTA_2, GRILLA = "#191919", "#666666", "#e7e7e7"
SITUACION = {
    "normal": ("Normal", ":material/check_circle:", "green"),
    "programar_limpieza": ("Programar limpieza", ":material/schedule:", "orange"),
    "umbral_superado": ("Umbral superado", ":material/error:", "red"),
    "en_limpieza": ("En limpieza", ":material/build:", "blue"),
}
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

st.set_page_config(page_title="Tren de precalentamiento", page_icon=":material/local_fire_department:", layout="wide")


def num(x, dec=0):
    return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fecha_corta(iso):
    d = date.fromisoformat(str(iso)[:10])
    return f"{d.day} {MESES[d.month - 1]} {d.year}"


@st.cache_data(show_spinner="Calculando el estado de la planta…")
def cargar():
    archivos = [RAIZ / "datos" / "estado.json", RAIZ / "datos" / "historial.csv", RAIZ / "datos" / "plan.csv"]
    if all(a.exists() for a in archivos):
        estado = json.loads(archivos[0].read_text(encoding="utf-8"))
        hist = pd.read_csv(archivos[1], parse_dates=["fecha"])
        plan = pd.read_csv(archivos[2], parse_dates=["inicio", "fin"]) if archivos[2].stat().st_size > 5 else pd.DataFrame(columns=["equipo", "inicio", "fin"])
    else:
        from tren.planta_virtual import calcular_estado
        estado, hist, plan = calcular_estado()
        estado = json.loads(json.dumps(estado, default=str))
        hist["fecha"] = pd.to_datetime(hist["fecha"])
        plan["inicio"], plan["fin"] = pd.to_datetime(plan["inicio"]), pd.to_datetime(plan["fin"])
    hist["en_limpieza"] = hist["en_limpieza"].fillna("")
    informe = (RAIZ / "informes" / "ultimo.md")
    return estado, hist, plan, informe.read_text(encoding="utf-8") if informe.exists() else None


def estilo(fig, alto=340, unidad=""):
    fig.update_layout(
        height=alto, margin=dict(l=10, r=10, t=30, b=10), plot_bgcolor="white", paper_bgcolor="white",
        font=dict(color=TINTA_2, size=13), hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, font=dict(color=TINTA)),
        hoverlabel=dict(bgcolor="white", font_color=TINTA))
    fig.update_xaxes(showgrid=False, linecolor=GRILLA, ticks="outside", tickcolor=GRILLA)
    fig.update_yaxes(gridcolor=GRILLA, zeroline=False, title_text=unidad, title_font=dict(color=TINTA_2))
    return fig


def sombrear_limpiezas(fig, h):
    """Bandas grises donde un equipo estuvo fuera de servicio."""
    fuera = h[h.en_limpieza != ""]
    if fuera.empty:
        return
    grupos = (fuera.fecha.diff().dt.days.ne(1)).cumsum()
    for _, g in fuera.groupby(grupos):
        fig.add_vrect(x0=g.fecha.iloc[0], x1=g.fecha.iloc[-1] + pd.Timedelta(days=1), fillcolor="#9c9c9c",
                      opacity=0.18, line_width=0, annotation_text=g.en_limpieza.iloc[0],
                      annotation_position="top left", annotation_font=dict(size=11, color=TINTA_2))


estado, hist, plan, informe = cargar()
sem, anio, eqs = estado["semana"], estado["anio"], estado["equipos"]
SUCIOS = [eq for eq in eqs if "umbral" in eqs[eq]]

# ---------------- encabezado ----------------
st.title("Tren de precalentamiento de crudo")
st.caption(f"Monitoreo del ensuciamiento y plan de limpiezas · Datos al {fecha_corta(estado['fecha'])} · "
           "Planta simulada con un modelo físico: los números son ilustrativos")

c1, c2, c3, c4 = st.columns(4)
c1.metric("Temperatura de entrada al horno", f"{num(sem['CIT_medio'], 1)} °C",
          f"-{num(sem['perdida_CIT'], 1)} °C contra tren limpio", delta_color="normal",
          help="Promedio de los últimos 7 días. La comparación es contra la temperatura que tendría el tren sin ensuciamiento, en las mismas condiciones.")
c2.metric("Costo del gas extra, semana", f"{num(sem['gas_extra_USD'])} USD")
c2.caption(f"{num(sem['gas_extra_t'], 1)} t de gas quemadas de más por el ensuciamiento")
c3.metric("CO₂ extra, semana", f"{num(sem['CO2_extra_t'], 1)} t")
prox = estado.get("proxima_limpieza")
if estado.get("limpieza_en_curso"):
    c4.metric("Limpieza en curso", estado["limpieza_en_curso"])
elif prox:
    c4.metric(f"Próxima limpieza · {prox['equipo']}", fecha_corta(prox["inicio"]))
st.caption(f"Costo del gas extra por ensuciamiento en {anio['anio']}: **{num(anio['gas_extra_USD'])} USD** · "
           f"{num(anio['CO2_extra_t'])} t de CO₂ · {anio['limpiezas']} limpiezas en el año")

# ---------------- estado de los equipos ----------------
st.subheader("Estado de los intercambiadores")
cols = st.columns(len(SUCIOS))
for col, eq in zip(cols, SUCIOS):
    e = eqs[eq]
    etiqueta, icono, color = SITUACION[e["situacion"]]
    with col.container(border=True):
        a, b = st.columns([1, 1.4])
        a.markdown(f"### {eq}")
        b.badge(etiqueta, icon=icono, color=color)
        st.progress(min(e["porcentaje_umbral"] / 100, 1.0), text=f"{num(e['porcentaje_umbral'])} % del umbral de limpieza")
        st.markdown(
            f"Ensuciamiento: **{num(e['Rf'] * 1e3, 2)}** × 10⁻³ m²K/W  \n"
            f"Umbral: {num(e['umbral'] * 1e3, 1)} × 10⁻³ m²K/W  \n"
            f"Velocidad: {num(e['vel_dia'] * 1e6, 1)} × 10⁻⁶ m²K/W por día")
        if e["situacion"] == "en_limpieza":
            st.markdown(f"Vuelve a servicio en **{e['dias_para_volver']} días**")
        elif e["proxima_limpieza"]:
            st.markdown(f"Próxima limpieza: **{fecha_corta(e['proxima_limpieza'])}**, en {e['dias_hasta_limpieza']} días")
        if e.get("fuera_de_rango_modelo"):
            st.warning("El ensuciamiento supera el rango con el que se entrenó el pronóstico.", icon=":material/warning:")
otros = [eq for eq in eqs if eq not in SUCIOS]
st.caption(f"{', '.join(otros)}: sin ensuciamiento significativo. Se monitorean igual, por si cambia el crudo.")

# ---------------- pestañas ----------------
t1, t2, t3, t4 = st.tabs(["Tendencias", "Plan de limpiezas", "Informe semanal", "Cómo funciona"])

with t1:
    rango = st.segmented_control("Período", ["3 meses", "1 año", "Todo"], default="1 año", label_visibility="collapsed")
    dias = {"3 meses": 90, "1 año": 365, "Todo": len(hist)}[rango or "1 año"]
    h = hist.iloc[-dias:]

    st.markdown("**Temperatura de entrada al horno**, media móvil de 7 días. En gris, equipos fuera de servicio por limpieza.")
    fig = go.Figure()
    sombrear_limpiezas(fig, h)
    fig.add_scatter(x=h.fecha, y=h.CIT_limpio.rolling(7, min_periods=1).mean(), name="Con el tren limpio",
                    line=dict(color=TINTA_2, width=2, dash="dot"), hovertemplate="%{y:.1f} °C")
    fig.add_scatter(x=h.fecha, y=h.CIT.rolling(7, min_periods=1).mean(), name="Medida",
                    line=dict(color=COLOR["E-104"], width=2), hovertemplate="%{y:.1f} °C")
    st.plotly_chart(estilo(fig, unidad="°C"), width="stretch", config={"displayModeBar": False})

    st.markdown("**Ensuciamiento estimado por el filtro de Kalman** y umbral de limpieza de cada equipo")
    fig = go.Figure()
    sombrear_limpiezas(fig, h)
    for eq in SUCIOS:
        fig.add_scatter(x=h.fecha, y=h[f"{eq}_Rf"] * 1e3, name=eq, line=dict(color=COLOR[eq], width=2),
                        hovertemplate="%{y:.2f}", connectgaps=False)
        fig.add_hline(y=eqs[eq]["umbral"] * 1e3, line=dict(color=COLOR[eq], width=1, dash="dot"),
                      annotation_text=f"umbral {eq}", annotation_position="top left",
                      annotation_font=dict(size=11, color=TINTA_2))
    st.plotly_chart(estilo(fig, unidad="Rf, 10⁻³ m²K/W"), width="stretch", config={"displayModeBar": False})

    st.markdown("**Gas extra quemado por ensuciamiento**, por semana")
    semanal = h.set_index("fecha").gas_extra_kg.resample("W-MON").sum() / 1000
    fig = go.Figure(go.Bar(x=semanal.index, y=semanal.values, marker=dict(color=COLOR["E-104"], cornerradius=4),
                           hovertemplate="%{y:.1f} t<extra></extra>", name="Gas extra"))
    fig.update_layout(showlegend=False, bargap=0.25)
    st.plotly_chart(estilo(fig, alto=280, unidad="t"), width="stretch", config={"displayModeBar": False})

with t2:
    st.markdown("Fechas en que cada equipo llegaría a su umbral, pronosticadas con el modelo de machine learning "
                "desde el estado actual, con una sola limpieza por vez y 7 días fuera de servicio.")
    if plan.empty:
        st.info("No hay limpiezas previstas en los próximos 12 meses.")
    else:
        fig = go.Figure()
        for eq in SUCIOS:
            p = plan[plan.equipo == eq]
            if p.empty:
                continue
            fig.add_bar(y=[eq] * len(p), x=(p.fin - p.inicio).dt.days * 86400000, base=p.inicio, orientation="h",
                        name=eq, marker=dict(color=COLOR[eq], cornerradius=4), width=0.5,
                        customdata=[[fecha_corta(i), fecha_corta(f)] for i, f in zip(p.inicio, p.fin)],
                        hovertemplate="%{y}: del %{customdata[0]} al %{customdata[1]}<extra></extra>")
        fig.update_layout(showlegend=False, hovermode="closest", xaxis_type="date")
        fig.update_yaxes(categoryorder="array", categoryarray=SUCIOS[::-1], gridcolor="white")
        st.plotly_chart(estilo(fig, alto=220), width="stretch", config={"displayModeBar": False})
        tabla = pd.DataFrame({"Equipo": plan.equipo, "Sale de servicio": plan.inicio.map(fecha_corta),
                              "Vuelve": plan.fin.map(fecha_corta)})
        st.dataframe(tabla, hide_index=True, width="stretch")

with t3:
    if informe:
        st.markdown(informe.replace("# Informe semanal", "#### Informe semanal", 1))
        st.caption("Lo genera cada lunes una automatización en GitHub Actions: calcula el estado de la planta, "
                   "un modelo de lenguaje redacta el texto y un control verifica que cada número esté en los cálculos.")
    else:
        st.info("Todavía no se generó ningún informe. Corré `python automatizacion/informe_semanal.py`.")

with t4:
    st.markdown("""
**El problema.** Los intercambiadores que precalientan el crudo antes del horno de la unidad de destilación se ensucian.
El crudo llega más frío, el horno quema más gas y, si no alcanza, hay que bajar la carga. Limpiar también cuesta:
la limpieza en sí y la semana que el equipo queda fuera de servicio.

**Qué hace este proyecto.**
1. **Modelo físico** del tren: seis intercambiadores resueltos por ε-NTU y ensuciamiento de Ebert-Panchal. Genera los datos de la planta virtual.
2. **Monitoreo**: estima el ensuciamiento de cada equipo con balances de energía, corregido por las condiciones de operación, y lo filtra con un filtro de Kalman.
3. **Pronóstico**: un modelo de Gradient Boosting predice la velocidad de ensuciamiento según las condiciones de operación.
4. **Optimización**: busca los umbrales de limpieza que minimizan gas, costo de limpiezas y producción perdida, y los verifica en la planta simulada.
5. **Automatización**: cada lunes recalcula todo, un modelo de lenguaje redacta el informe para el jefe de planta y se verifica cada número.

El detalle está en los notebooks de la carpeta `notebooks` del repositorio.
""")
