# Automatización con n8n

Dos workflows de n8n que trabajan sobre los datos que la automatización de GitHub publica cada lunes en este repositorio.

## 1. Alerta semanal por mail

![Alerta semanal](../docs/n8n_alerta_semanal.png)

Los lunes a las 9:00 lee `datos/estado.json` y decide si hace falta avisar.

- **Semana normal:** manda un resumen corto armado sin IA.
- **Hay alerta:** un equipo necesita limpieza o los datos tienen más de 8 días, señal de que la automatización de GitHub dejó de correr. Gemini redacta el mail, un nodo de código verifica que cada número del texto esté en los datos y, si encuentra uno inventado o la IA no responde, manda el texto de respaldo.

## 2. Asistente del tren por Telegram

![Asistente por Telegram](../docs/n8n_asistente_telegram.png)

Un bot de Telegram al que se le pregunta en lenguaje natural, por ejemplo *"¿cómo está E-106?"* o *"¿cuándo es la próxima limpieza?"*. Un agente de IA decide qué consultar con tres herramientas, que leen el estado actual, el plan de limpiezas y el último informe, y responde con los datos reales. Recuerda los últimos mensajes de cada conversación.

## Decisiones de diseño

- **La IA solo se usa cuando aporta.** En una semana normal el mail sale de una plantilla: no gasta cuota ni puede equivocarse.
- **La IA redacta, pero no calcula.** Recibe los números ya formateados y un control rechaza cualquier número que no esté en los datos.
- **Si algo falla, el aviso igual llega.** Si Gemini no responde, el mail sale con el texto de respaldo.
- **Vigila su propia fuente.** Si los datos dejan de actualizarse, eso mismo se convierte en la alerta.
- **Las claves no están en el repositorio.** Viven en las credenciales de n8n de cada uno; los JSON solo tienen la estructura.

## Cómo instalarlo en tu compu

### 1. Instalar Node.js

La versión actual de n8n necesita **Node.js 24 o más nuevo**. Descargalo de nodejs.org, versión LTS, e instalalo con las opciones por defecto.

### 2. Abrir n8n

En la carpeta `n8n` de este repositorio, hacé clic derecho en `iniciar_n8n.ps1` y elegí **Ejecutar con PowerShell**. Si Windows no lo deja, abrí PowerShell en esa carpeta y corré:

```powershell
powershell -ExecutionPolicy Bypass -File iniciar_n8n.ps1
```

Cuando pregunte por ngrok, apretá Enter por ahora. La primera vez tarda varios minutos porque descarga n8n. Después entrá a http://localhost:5678 y creá tu usuario local.

### 3. Importar los workflows

En n8n, creá un workflow nuevo, abrí el menú de los tres puntos de arriba y elegí **Import from File**. Importá `1_alerta_semanal.json`. Repetí con `2_asistente_telegram.json`.

### 4. Cargar las credenciales

**Gemini, gratis:** entrá a aistudio.google.com, generá una API key y, en el nodo **Gemini** de cada workflow, creá una credencial nueva pegando esa clave. En el mismo nodo podés elegir el modelo de la lista; conviene uno de la línea *flash*.

**Mail, con Gmail:** activá la verificación en dos pasos de tu cuenta de Google y creá una contraseña de aplicación en myaccount.google.com/apppasswords. En los nodos **Enviar alerta** y **Enviar resumen semanal**, creá una credencial SMTP:

| Campo | Valor |
|---|---|
| User | tu dirección de Gmail |
| Password | la contraseña de aplicación de 16 letras |
| Host | smtp.gmail.com |
| Port | 465 |
| SSL/TLS | activado |

En esos dos nodos, reemplazá `TU_MAIL@gmail.com` por tu dirección en **From Email** y **To Email**.

**Telegram:** en Telegram, escribile a **@BotFather**, mandá `/newbot` y seguí los pasos. Te da un token: en los nodos **Mensaje de Telegram** y **Responder en Telegram**, creá una credencial de Telegram con ese token. Para que el bot solo te responda a vos, escribile a **@userinfobot**, copiá tu ID y cargalo en **Mensaje de Telegram > Add Field > Restrict to User IDs**.

### 5. Abrir el túnel para Telegram

Telegram solo manda mensajes a direcciones públicas con HTTPS, así que el bot necesita un túnel hacia tu compu.

1. Creá una cuenta gratis en ngrok.com, descargalo y seguí sus instrucciones para cargar tu token.
2. En una ventana de terminal, corré `ngrok http 5678` y copiá la dirección `https://…` que aparece en *Forwarding*.
3. Cerrá n8n y volvé a abrirlo con `iniciar_n8n.ps1`, esta vez pegando esa dirección.

Si ngrok te da una dirección nueva cada vez, repetí el paso 3 cada vez que lo abras.

### 6. Probar y activar

- **Alerta:** abrí el workflow y tocá **Execute**. Te tiene que llegar el mail de la semana. Para que corra solo los lunes, tocá **Publish**.
- **Bot:** tocá **Publish** y escribile a tu bot desde el celular.

Los dos funcionan mientras tu compu esté prendida con n8n abierto. Para que corran siempre, n8n se puede instalar en un servidor.
