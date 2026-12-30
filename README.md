# AgyPluginAutoentry

Plugin nativo para **Antigravity CLI (`agy`)** en **Ubuntu / Linux** que monitorea cuánto llevas consumido de tu cuota con avisos tempranos con holgura, automatiza aprobaciones con modo persistente o temporizado (`none`, `always`, `10 min`, `30 min`, `1 hora`) con notificaciones no intrusivas (`notify-send`), e integra todas las selecciones y diálogos de opciones directamente en la misma consola sin ventanas emergentes del sistema operativo.

- **Sitio web y documentación:** https://tsureapps.github.io/AgyPluginAutoentry/
- **Releases y descargas:** https://github.com/TsureAPPS/AgyPluginAutoentry/releases/latest
- **Catálogo TsureAPPS:** https://tsureapps.github.io/.github/

## Arquitectura

```text
AgyPluginAutoentry/
├── plugin.json             # Manifiesto oficial del plugin de Antigravity (agy)
├── hooks.json              # Hooks SessionStart, PreInvocation y PreToolUse
├── mcp_config.json         # Servidor MCP local (stdio, Python 3 sin dependencias)
├── rules/AGENTS.md         # Regla activa para preguntas y selecciones integradas en consola
├── skills/                 # Slash commands /autoentry y /autoentry-quota
├── scripts/                # Motor central, selector de terminal, hooks, worker de cuota, MCP y CLI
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
- **Modo `always` persistente y desactivable:** se mantiene activo en futuras sesiones y nuevas terminales hasta que decidas desactivarlo cambiando a `none` (`/autoentry none`, `agy-autoentry set none` o desde el menú en consola). Los modos temporales (`10m`, `30m`, `1h`) siguen volviendo automáticamente a `none` al expirar.
- **Selecciones y preguntas integradas en la misma consola (sin ventanas emergentes):** evita bugs del widget nativo `ask_question` y no abre ventanas popup del sistema operativo (`zenity`). Dentro de `agy`, las preguntas y el menú `/autoentry` se muestran directamente en el flujo de la consola como listas numeradas limpias; en el CLI `agy-autoentry`, incluye un selector interactivo nativo en terminal con flechas (`↑`/`↓`), `Espacio` y `Enter`.
- **Detector de conflictos de hooks:** avisa automáticamente si otro `hooks.json` global (por ejemplo `orca-status`) fuerza `"decision": "ask"` en `PreToolUse`.
- **Cero dependencias externas:** escrito en Python 3 estándar (`stdlib`) más `notify-send` opcional para avisos discretos de Ubuntu.

## Uso y controles

### Dentro de Antigravity CLI (`agy`)

| Comando / Acción | Descripción |
| :--- | :--- |
| `/agy-autoentry:autoentry` | Muestra el menú en consola de Auto-Accept (`none`, `always`, `10m`, `30m`, `1h`) y la cuota actual |
| `/agy-autoentry:autoentry always` | Activa Auto-Accept persistente en esta y futuras sesiones |
| `/agy-autoentry:autoentry none` | Desactiva Auto-Accept y vuelve a confirmaciones normales |
| `/agy-autoentry:autoentry 30m` | Activa Auto-Accept por 30 minutos (también acepta `10m`, `1h`, `quota`) |
| `/agy-autoentry:autoentry-quota` | Consulta `agy usage --json` en vivo y muestra el detalle de consumo, barras y reinicio |

### Desde cualquier terminal de Ubuntu (`agy-autoentry`)

| Comando | Descripción |
| :--- | :--- |
| `agy-autoentry` | Abre el selector interactivo integrado en la misma terminal (flechas `↑`/`↓` + `Enter`) |
| `agy-autoentry set <modo>` | Cambia el modo (`none`, `always`, `10m`, `30m`, `1h`) |
| `agy-autoentry quota` | Muestra el consumo detallado de cuota en vivo |
| `agy-autoentry status` | Muestra el modo activo, conflictos, estadísticas y última cuota |
| `agy-autoentry config --warning 65 --high 80 --critical 90` | Personaliza umbrales de alerta de cuota |
| `agy-autoentry config --desktop-notifications off` | Activa o desactiva notificaciones discretas de escritorio (`notify-send`) |
| `agy-autoentry test-ask` | Prueba el selector interactivo de opciones integrado en la terminal |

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
