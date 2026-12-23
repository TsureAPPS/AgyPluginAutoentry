# AgyPluginAutoentry

Plugin nativo para **Antigravity CLI (`agy`)** en **Ubuntu / Linux** que monitorea cuánto llevas consumido de tu cuota con avisos tempranos con holgura, automatiza aprobaciones con temporizador o por sesión (`none`, `always`, `10 min`, `30 min`, `1 hora`) con notificaciones no intrusivas (`notify-send`), y reemplaza el widget `ask_question` en terminal por un diálogo nativo con `zenity`.

- **Sitio web y documentación:** https://tsureapps.github.io/AgyPluginAutoentry/
- **Releases y descargas:** https://github.com/TsureAPPS/AgyPluginAutoentry/releases/latest
- **Catálogo TsureAPPS:** https://tsureapps.github.io/.github/

## Arquitectura

```text
AgyPluginAutoentry/
├── plugin.json             # Manifiesto oficial del plugin de Antigravity (agy)
├── hooks.json              # Hooks SessionStart, PreInvocation y PreToolUse
├── mcp_config.json         # Servidor MCP local (stdio, Python 3 sin dependencias)
├── rules/AGENTS.md         # Regla activa para usar autoentry_ask en lugar de ask_question
├── skills/                 # Slash commands /autoentry y /autoentry-quota
├── scripts/                # Motor central, hooks, worker de cuota, MCP server y CLI/GUI
├── docs/                   # Sitio web Fluent 2, instalador Ubuntu (install.sh) y catalog.json
└── tests/                  # Pruebas unitarias e integración (unittest)
```

## Instalación rápida

### Opción 1: Instalador rápido para Ubuntu / Linux (plugin + comando `agy-autoentry`)

```bash
curl -fsSL https://tsureapps.github.io/AgyPluginAutoentry/install.sh | bash
```

### Opción 2: Instalación directa desde `agy` CLI

```bash
agy plugin install https://github.com/TsureAPPS/AgyPluginAutoentry
```

### Desinstalar

```bash
curl -fsSL https://tsureapps.github.io/AgyPluginAutoentry/install.sh | bash -s -- --uninstall
```

## Características principales

- **Monitor de cuota en vivo con avisos con holgura:** consulta `agy usage --json` en segundo plano sin añadir latencia al agente, muestra porcentaje consumido y restante (ventanas de 5 horas y semanal) con barras de progreso y hora local de reinicio, y envía alertas escalonadas antes de agotar el límite (**70%**, **85%** y **92%** por defecto, configurables).
- **Auto-Accept configurable (`none`, `always`, `10 min`, `30 min`, `1 hora`):** mediante el hook `PreToolUse` (`decision: "auto_approve"`), aprueba automáticamente comandos, ediciones y herramientas respetando tus reglas explícitas de `Deny` y enviando alertas livianas en Ubuntu (`notify-send`) sin interrumpir el trabajo ni robar foco.
- **Modo `always` seguro por sesión:** queda vinculado al PID + tiempo de arranque del proceso `agy` (`/proc/<pid>/stat`) y al `conversationId`. Si cierras la terminal o sales del agente y vuelves a abrir (incluso con `agy --continue`), vuelve automáticamente a `none`.
- **Reemplazo propio de `ask_question` (`autoentry_ask`):** evita bugs del TUI en terminal redirigiendo las preguntas del agente a un diálogo nativo de Ubuntu (`zenity` con selección única, multi-selección, texto libre y *"Otra respuesta"*), con fallback automático a opciones numeradas en texto plano (`chat_text`) en entornos sin interfaz gráfica.
- **Detector de conflictos de hooks:** avisa automáticamente si otro `hooks.json` global (por ejemplo `orca-status`) fuerza `"decision": "ask"` en `PreToolUse`.
- **Cero dependencias externas:** escrito en Python 3 estándar (`stdlib`) más utilidades nativas de Ubuntu (`notify-send`, `zenity`).

## Uso y controles

### Dentro de Antigravity CLI (`agy`)

| Comando / Acción | Descripción |
| :--- | :--- |
| `/agy-autoentry:autoentry` | Abre el menú interactivo de Auto-Accept (`none`, `always`, `10m`, `30m`, `1h`) y muestra la cuota actual |
| `/agy-autoentry:autoentry 30m` | Activa Auto-Accept por 30 minutos (también acepta `10m`, `1h`, `always`, `none`, `gui`, `quota`) |
| `/agy-autoentry:autoentry-quota` | Consulta `agy usage --json` en vivo y muestra el detalle de consumo, barras y reinicio |

### Desde cualquier terminal de Ubuntu (`agy-autoentry`)

| Comando | Descripción |
| :--- | :--- |
| `agy-autoentry` | Abre el menú interactivo en terminal |
| `agy-autoentry gui` | Abre el menú gráfico nativo de Ubuntu (`zenity`) |
| `agy-autoentry set <modo>` | Cambia el modo (`none`, `always`, `10m`, `30m`, `1h`) |
| `agy-autoentry quota` | Muestra el consumo detallado de cuota en vivo |
| `agy-autoentry status` | Muestra el modo activo, conflictos, estadísticas y última cuota |
| `agy-autoentry config --warning 65 --high 80 --critical 90` | Personaliza umbrales de alerta de cuota |
| `agy-autoentry config --replace-ask on --ask-ui zenity` | Configura el reemplazo de `ask_question` (`zenity` o `chat_text`) |
| `agy-autoentry test-ask` | Prueba el diálogo nativo `autoentry_ask` en Ubuntu |

## Desarrollo y pruebas locales

Requiere `python3` (`>= 3.10`) y `agy` CLI (`>= 1.5.22`).

```bash
git clone https://github.com/TsureAPPS/AgyPluginAutoentry.git
cd AgyPluginAutoentry

# Ejecutar suite de pruebas
python3 -m unittest discover -s tests -v

# Validar manifiesto y componentes del plugin
agy plugin validate --strict .

# Instalar desde carpeta local
agy plugin install .
python3 scripts/autoentry_ctl.py install-cli
```

## Licencia

[MIT](./LICENSE)
