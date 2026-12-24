# Tren de precalentamiento de crudo: monitoreo del ensuciamiento y plan de limpiezas

Sistema de monitoreo, pronóstico y optimización de limpiezas para el tren de precalentamiento de una unidad de destilación atmosférica, con un informe semanal automático redactado por IA.

https://tren-precalentamiento.streamlit.app/ · Planta simulada: los datos salen de un modelo físico, no de una refinería real.

![Dashboard](docs/dashboard.png)

## El problema

Antes de entrar al horno, el crudo pasa por una serie de intercambiadores donde recupera calor de los productos de la torre. Con el tiempo esos equipos se ensucian del lado crudo: el crudo llega más frío al horno, se quema más gas y, si el horno no alcanza, hay que bajar la carga de la unidad.

Limpiar también cuesta. Además del costo de la limpieza, el equipo queda una semana fuera de servicio y en ese tiempo el tren recupera mucho menos calor. La pregunta es **cuándo conviene limpiar cada equipo**.

## Qué hace

| Etapa | Qué hace | Herramientas |
|---|---|---|
| 1. Modelo físico | Seis intercambiadores en serie resueltos por ε-NTU, coeficiente del lado crudo con Gnielinski y ensuciamiento con el modelo de umbral de Ebert-Panchal. Genera los datos de operación de la planta virtual. | NumPy, pandas |
| 2. Monitoreo | Estima el ensuciamiento de cada equipo solo con temperaturas y caudales medidos. Corrige por las condiciones de operación para no confundir un crudo más frío con ensuciamiento, y filtra el ruido con un filtro de Kalman que además da la velocidad de ensuciamiento. | NumPy |
| 3. Pronóstico | Un modelo de Gradient Boosting aprende cómo depende la velocidad de ensuciamiento de las condiciones de operación. | scikit-learn |
| 4. Optimización | Busca el umbral de limpieza de cada equipo que minimiza gas, costo de limpiezas y producción perdida, planificando con el modelo de ML y verificando en la planta simulada. | búsqueda por coordenadas |
| 5. Dashboard | Estado de cada equipo, tendencias, plan de limpiezas e informe semanal. | Streamlit, Plotly |
| 6. Automatización | Cada lunes recalcula todo, un modelo de lenguaje redacta el informe para el jefe de planta y un control verifica que cada número del texto esté en los cálculos. | GitHub Actions, API de Claude |

## Resultados principales

En tres años de operación simulada, contra un tren que estuviera siempre limpio:

| Política de limpieza | Costo evitable, millones de USD |
|---|---|
| No limpiar nunca | 5,67 |
| Limpiar cada equipo una vez por año | 2,79 |
| Plan optimizado | 2,60 |

- El plan optimizado reduce 54 % el costo evitable del ensuciamiento frente a no limpiar y 7 % frente a la limpieza anual.
- Lo que define cada cuánto limpiar el equipo más caliente no es el costo de la limpieza sino la **producción que se pierde** mientras está fuera de servicio, porque el horno no alcanza y hay que bajar la carga cerca de 15 % durante una semana.
- El monitoreo estima el ensuciamiento con un error menor al 2 % del rango, y el pronóstico de velocidad logra R² = 0,98 sobre un año que el modelo no vio. La primera versión, que se ve en el notebook 2, llegaba a 0,94.

## Decisiones de ingeniería que vale la pena contar

- **Intercambiadores en contracorriente.** Con una sola coraza 1-2, los equipos calientes quedaban cerca del cruce de temperaturas: el factor F se vuelve tan sensible que medio grado de ruido arruina el monitoreo. En la práctica eso se resuelve con varias corazas en serie.
- **Falso ensuciamiento estacional.** Comparar U contra el valor inicial hace parecer que un equipo limpio se ensucia en invierno, porque el crudo frío tiene peor coeficiente. Se corrige restando la resistencia del lado crudo calculada con la correlación.
- **Límites del modelo de ML.** Un modelo de árboles no extrapola. La primera versión usaba el ensuciamiento actual como variable de entrada y, como la planta siempre limpia al llegar al umbral, el modelo nunca veía valores por encima y su pronóstico se trababa justo antes de cada limpieza. Sacar esa variable resolvió el problema y además subió el R² de 0,94 a 0,98.
- **La IA redacta, pero no calcula.** El modelo de lenguaje recibe los números ya calculados y redondeados. Un control extrae cada número del texto y verifica que esté en los datos; si encuentra uno inventado, le pide que corrija y, si vuelve a fallar, usa un informe de plantilla.

## Estructura

```
├── app.py                         dashboard
├── tren/
│   ├── modelo.py                  modelo físico del tren y del ensuciamiento
│   ├── monitoreo.py               U aparente, filtro de Kalman y modelo de ML
│   ├── limpiezas.py               simulador económico y optimización de umbrales
│   └── planta_virtual.py          planta simulada desde el 1/1/2026 y estado actual
├── automatizacion/
│   └── informe_semanal.py         cálculo del estado, redacción con IA y verificación
├── .github/workflows/
│   └── informe_semanal.yml        se ejecuta cada lunes
├── notebooks/                     desarrollo paso a paso, se pueden abrir en Colab
├── informes/                      informes semanales generados
└── datos/                         estado actual que lee el dashboard
```

## Cómo correrlo

```bash
pip install -r requirements.txt
python automatizacion/informe_semanal.py      # sin clave de API usa el informe de plantilla
streamlit run app.py
```

Para que el informe lo redacte la IA, hace falta una clave de la API de Claude en la variable de entorno `ANTHROPIC_API_KEY`. Cada informe cuesta menos de un centavo de dólar.

## Alertas y asistente con n8n

Dos workflows de n8n trabajan sobre los datos que publica la automatización semanal: una alerta por mail que solo usa IA cuando hay algo que avisar, y un bot de Telegram con un agente de IA que responde preguntas sobre la planta usando los datos reales como herramientas. El detalle y la guía de instalación están en [n8n/README.md](n8n/README.md).

![Asistente por Telegram](docs/n8n_asistente_telegram.png)

Ejecución real de la alerta con los datos de la planta: semana normal, así que va por la rama sin IA y manda el resumen.

![Ejecución real de la alerta semanal](docs/n8n.png)

## Limitaciones
- Planta simulada con un solo tipo de crudo, sin cambios de alimentación, paradas ni fallas de instrumentos.
- Los parámetros de ensuciamiento están calibrados con valores típicos de bibliografía, no ajustados a datos de planta.
- La política es por umbrales. Un optimizador de fechas, por ejemplo con programación entera mixta, podría además aprovechar la época del año.

## Cómo lo desarrollé

<!-- Reescribí esta sección con tus palabras. Contá qué decidiste vos, qué aprendiste y cómo usaste la IA. -->

Desarrollé el proyecto con asistencia de IA para escribir el código. Las decisiones de modelado, la validación de los resultados y la interpretación de ingeniería las hice yo, a partir de lo aprendido en Ingeniería Química.

---

Ezequiel · Estudiante de Ingenieria Química ·(https://www.linkedin.com/in/ezequiel-schvarztein-mendez-b291503b3/)
