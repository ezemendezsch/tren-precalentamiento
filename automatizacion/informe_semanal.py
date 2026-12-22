"""Informe semanal automático del tren de precalentamiento.

1. Calcula el estado de la planta con los modelos del proyecto.
2. Le pide a Claude que redacte el informe para el jefe de planta, usando solo esos números.
3. Verifica que cada número del texto esté en los datos calculados. Si no, reintenta una vez
   y, si sigue fallando, usa un informe de plantilla. Sin clave de API usa directamente la plantilla.
4. Guarda el informe y los datos que lee el dashboard.

Uso:  python automatizacion/informe_semanal.py [--fecha AAAA-MM-DD] [--sin-ia]
"""
import argparse
import json
import os
import re
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tren.planta_virtual import calcular_estado  # noqa: E402

MODELO = "claude-haiku-5-5"
NOMBRES = {"normal": "Normal", "programar_limpieza": "Programar limpieza",
           "umbral_superado": "Umbral superado", "en_limpieza": "En limpieza"}
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]


# ---------- formato de números y fechas en castellano ----------
def num(x, dec=0):
    s = f"{x:,.{dec}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def fecha_larga(iso):
    d = date.fromisoformat(iso)
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def valores_formateados(estado):
    """Lo único que ve el modelo de lenguaje: los números ya redondeados y con unidades."""
    s, a = estado["semana"], estado["anio"]
    eqs = {}
    for eq, e in estado["equipos"].items():
        if "umbral" not in e:
            continue
        eqs[eq] = {
            "situacion": NOMBRES[e["situacion"]],
            "ensuciamiento": f"{num(e['Rf'] * 1e3, 2)} × 10⁻³ m²K/W",
            "umbral_de_limpieza": f"{num(e['umbral'] * 1e3, 1)} × 10⁻³ m²K/W",
            "porcentaje_del_umbral": f"{num(e['porcentaje_umbral'])} %",
            "velocidad_de_ensuciamiento": f"{num(e['vel_dia'] * 1e6, 1)} × 10⁻⁶ m²K/W por día",
            "proxima_limpieza_prevista": fecha_larga(e["proxima_limpieza"]) if e["proxima_limpieza"] else "no prevista en los próximos 12 meses",
            "dias_hasta_la_proxima_limpieza": num(e["dias_hasta_limpieza"]) if e["dias_hasta_limpieza"] is not None else "más de 365",
        }
        if e["situacion"] == "en_limpieza":
            eqs[eq]["dias_para_volver_a_servicio"] = num(e["dias_para_volver"])
        if e["fuera_de_rango_modelo"]:
            eqs[eq]["advertencia"] = "el ensuciamiento supera el rango con el que se entrenó el modelo de pronóstico"
    otros = [eq for eq, e in estado["equipos"].items() if "umbral" not in e]
    return {
        "semana": f"del {fecha_larga(s['desde'])} al {fecha_larga(s['hasta'])}",
        "temperatura_media_entrada_horno": f"{num(s['CIT_medio'], 1)} °C",
        "temperatura_con_tren_limpio": f"{num(s['CIT_limpio_medio'], 1)} °C",
        "perdida_de_temperatura_por_ensuciamiento": f"{num(s['perdida_CIT'], 1)} °C",
        "gas_extra_semana": f"{num(s['gas_extra_t'], 1)} t",
        "costo_gas_extra_semana": f"{num(s['gas_extra_USD'])} USD",
        "CO2_extra_semana": f"{num(s['CO2_extra_t'], 1)} t",
        "costo_gas_extra_en_el_año": f"{num(a['gas_extra_USD'])} USD en {a['anio']}",
        "limpiezas_realizadas_en_el_año": num(a["limpiezas"]),
        "equipo_en_limpieza_ahora": estado["limpieza_en_curso"] or "ninguno",
        "intercambiadores": eqs,
        "equipos_sin_ensuciamiento_significativo": ", ".join(otros),
        "precio_del_gas": f"{num(estado['supuestos']['precio_gas_USD_GJ'])} USD/GJ",
        "aviso_con_anticipacion": f"{num(estado['supuestos']['dias_aviso'])} días",
    }


# ---------- verificación de números ----------
PATRON_NUM = re.compile(r"\d+(?:[.,]\d+)*")


def numeros_permitidos(valores):
    texto = json.dumps(valores, ensure_ascii=False)
    perm = set(PATRON_NUM.findall(texto))
    perm |= {n.lstrip("0") or "0" for n in perm}
    perm |= {str(i) for i in range(0, 11)}            # conteos y ordinales chicos
    perm |= {"101", "102", "103", "104", "105", "106", "2", "3", "10"}   # nombres de equipos, CO2, 10⁻³
    return perm


def numeros_no_verificados(texto, valores):
    texto = texto.replace("10⁻³", "").replace("10⁻⁶", "").replace("CO₂", "").replace("m²", "")
    perm = numeros_permitidos(valores)
    return sorted({n for n in PATRON_NUM.findall(texto) if n not in perm})


# ---------- redacción ----------
SISTEMA = """Sos ingeniero de procesos en una refinería y redactás el informe semanal del tren de precalentamiento de crudo para el jefe de planta.

Reglas:
- Usá solo los datos del JSON que te paso. No agregues causas, recomendaciones técnicas ni datos que no estén ahí.
- Copiá cada número exactamente como aparece, con sus unidades. No redondees, no conviertas y no hagas cuentas nuevas.
- Escribí en castellano claro y profesional, en oraciones cortas. No uses paréntesis para aclaraciones.
- Formato Markdown con estas secciones y en este orden, sin título principal:
  ## Resumen: dos o tres oraciones con lo más importante de la semana.
  ## Estado de los intercambiadores: una viñeta por cada equipo de "intercambiadores", con su situación, ensuciamiento, porcentaje del umbral y próxima limpieza prevista. Agregá una línea para los equipos sin ensuciamiento significativo.
  ## Pérdidas por ensuciamiento: temperatura, gas, costo y CO₂ de la semana, y el costo acumulado del año.
  ## Acciones: viñetas. Si algún equipo está en "Programar limpieza" o "Umbral superado", pedí coordinar su limpieza. Si alguno está "En limpieza", decí cuándo vuelve. Si todo está "Normal", decí que no hace falta ninguna acción inmediata y cuál es la próxima limpieza prevista.
- Máximo 250 palabras."""


def redactar_con_claude(valores, intentos=2):
    import anthropic
    cliente = anthropic.Anthropic()
    mensajes = [{"role": "user", "content": "Datos de la semana:\n```json\n"
                 + json.dumps(valores, ensure_ascii=False, indent=2) + "\n```"}]
    for intento in range(intentos):
        resp = cliente.messages.create(model=MODELO, max_tokens=1500, system=SISTEMA, messages=mensajes)
        texto = "".join(b.text for b in resp.content if b.type == "text").strip()
        malos = numeros_no_verificados(texto, valores)
        if not malos:
            return texto, intento + 1
        print(f"Intento {intento + 1}: números que no están en los datos: {malos}")
        mensajes += [{"role": "assistant", "content": texto},
                     {"role": "user", "content": f"Estos números no están en los datos: {', '.join(malos)}. "
                      "Reescribí el informe completo usando solo los números del JSON, copiados tal cual."}]
    return None, intentos


def redactar_plantilla(v):
    eqs = v["intercambiadores"]
    alertas = [eq for eq, e in eqs.items() if e["situacion"] in ("Programar limpieza", "Umbral superado")]
    en_limp = [eq for eq, e in eqs.items() if e["situacion"] == "En limpieza"]
    lineas = ["## Resumen", ""]
    lineas.append(f"La temperatura media de entrada al horno fue {v['temperatura_media_entrada_horno']}, "
                  f"{v['perdida_de_temperatura_por_ensuciamiento']} por debajo de la que tendría el tren limpio. "
                  f"El ensuciamiento costó {v['costo_gas_extra_semana']} de gas en la semana.")
    if alertas:
        lineas.append(f"Hay que coordinar la limpieza de {', '.join(alertas)}.")
    elif en_limp:
        lineas.append(f"{en_limp[0]} está en limpieza.")
    else:
        lineas.append("Todos los equipos están dentro de lo normal.")
    lineas += ["", "## Estado de los intercambiadores", ""]
    for eq, e in eqs.items():
        lineas.append(f"- **{eq}**: {e['situacion']}. Ensuciamiento {e['ensuciamiento']}, "
                      f"{e['porcentaje_del_umbral']} del umbral. Próxima limpieza prevista: {e['proxima_limpieza_prevista']}.")
    lineas.append(f"- {v['equipos_sin_ensuciamiento_significativo']}: sin ensuciamiento significativo.")
    lineas += ["", "## Pérdidas por ensuciamiento", "",
               f"- Temperatura de entrada al horno: {v['perdida_de_temperatura_por_ensuciamiento']} menos que con el tren limpio.",
               f"- Gas extra: {v['gas_extra_semana']}, {v['costo_gas_extra_semana']}.",
               f"- CO₂ extra: {v['CO2_extra_semana']}.",
               f"- Acumulado: {v['costo_gas_extra_en_el_año']}.", "", "## Acciones", ""]
    if alertas:
        lineas += [f"- Coordinar la limpieza de {eq}, prevista para el {eqs[eq]['proxima_limpieza_prevista']}." for eq in alertas]
    for eq in en_limp:
        lineas.append(f"- {eq} vuelve a servicio en {eqs[eq].get('dias_para_volver_a_servicio', '?')} días.")
    if not alertas and not en_limp:
        prox = min(eqs.items(), key=lambda kv: float(kv[1]["dias_hasta_la_proxima_limpieza"].replace(".", "")
                                                        if kv[1]["dias_hasta_la_proxima_limpieza"][0].isdigit() else 9999))
        lineas.append(f"- No hace falta ninguna acción inmediata. La próxima limpieza prevista es la de {prox[0]}, "
                      f"el {prox[1]['proxima_limpieza_prevista']}.")
    return "\n".join(lineas)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fecha", help="fecha de cierre, AAAA-MM-DD. Por defecto, hoy")
    ap.add_argument("--sin-ia", action="store_true", help="usar solo la plantilla")
    args = ap.parse_args()
    hoy = date.fromisoformat(args.fecha) if args.fecha else date.today()

    estado, hist, plan = calcular_estado(hoy)
    valores = valores_formateados(estado)

    texto, origen = None, "plantilla"
    if not args.sin_ia and os.environ.get("ANTHROPIC_API_KEY"):
        try:
            texto, intentos = redactar_con_claude(valores)
            if texto:
                origen = f"Claude Haiku 5.5, {intentos} intento{'s' if intentos > 1 else ''}"
        except Exception as e:                       # sin conexión, clave inválida, etc.
            print(f"No se pudo usar la API: {e}")
    if texto is None:
        texto = redactar_plantilla(valores)

    encabezado = f"# Informe semanal · Tren de precalentamiento\n\n**Semana {valores['semana']}**\n\n"
    pie = (f"\n\n---\n*Generado automáticamente el {datetime.now(ZoneInfo('America/Argentina/Buenos_Aires')):%d/%m/%Y %H:%M} · Redacción: {origen} · "
           "Todos los números fueron verificados contra los cálculos del modelo · Planta simulada.*\n")
    informe = encabezado + texto + pie

    (RAIZ / "informes").mkdir(exist_ok=True); (RAIZ / "datos").mkdir(exist_ok=True)
    (RAIZ / "informes" / f"{estado['fecha']}.md").write_text(informe, encoding="utf-8")
    (RAIZ / "informes" / "ultimo.md").write_text(informe, encoding="utf-8")
    estado["informe"] = dict(origen=origen, archivo=f"informes/{estado['fecha']}.md")
    (RAIZ / "datos" / "estado.json").write_text(json.dumps(estado, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    hist.round({c: 6 for c in hist.columns if hist[c].dtype.kind == "f"}).to_csv(RAIZ / "datos" / "historial.csv", index=False)
    plan.to_csv(RAIZ / "datos" / "plan.csv", index=False)
    print(f"Informe del {estado['fecha']} guardado. Redacción: {origen}")


if __name__ == "__main__":
    main()
