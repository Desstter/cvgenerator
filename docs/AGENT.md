# CV Workspace

La CLI es la entrada de automatización. La web y la CLI comparten los servicios Python y la carpeta privada de una persona. El MCP ejecuta una CLI nueva por acción. La skill decide cómo investigar, evaluar, revisar y operar el formulario. Un cambio de estado nunca pulsa el botón de envío.

## Instalación reproducible

Usa Python 3.14 para reproducir las dependencias fijadas. Desde el repositorio o la carpeta `generator/` del ZIP, crea un entorno y activa su intérprete.

```sh
python -m venv .venv
# Linux: source .venv/bin/activate
# PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.lock.txt
python -m pip install --no-deps -e .
python -m pip check
```

Para otro intérprete compatible usa requirements.txt y vuelve a probar. Chromium ofrece la representación de referencia. Si no está disponible, el motor alternativo verifica página y texto pero puede distribuir el contenido de otra forma.

Crea un workspace privado por candidato fuera del control de versiones. Copia allí `skills/job-application-assistant/assets/campaign.example.json` como `campaign.json`. Ajusta sus rutas absolutas, perfil, proveedor, permisos y criterios. El candidato de ejemplo sirve únicamente para una prueba. Inicializa con datos propios y configura las claves en el entorno del proceso o en un .env privado del generador.

```sh
export CV_WORKSPACE=/private/candidate
cv-agent --workspace "$CV_WORKSPACE" init --candidate /private/candidate.json
cv-agent --workspace "$CV_WORKSPACE" doctor
cv-agent --workspace "$CV_WORKSPACE" plan --job /private/job.txt
cv-agent --workspace "$CV_WORKSPACE" activity
cv-agent --workspace "$CV_WORKSPACE" serve --port 8000
```

En PowerShell define `$env:CV_WORKSPACE` y pásalo como `--workspace $env:CV_WORKSPACE`. Para arrancar con Uvicorn, define la misma variable antes del arranque. La CLI tiene prioridad sobre el valor del .env. Usa una dirección de loopback y un proxy privado con autenticación. `CV_REQUIRE_OWNER=true` es un adaptador específico para un proxy de confianza que sustituye la cabecera X-MH-Analytics-Owner por 1 solo tras autenticar al propietario. Nunca publiques directamente ese puerto ni confíes en una cabecera proporcionada por Internet.

## OpenAI y modelo de campaña

El generador, el análisis asistido de PDF y el refinamiento usan únicamente OpenAI. La CLI, la web y el MCP comprueban el proveedor antes de usar la API. Solo al autorizar la campaña para OpenAI establece tanto `provider` como `permissions.authorized_ai_provider` en `openai`. Configura `OPENAI_API_KEY` en el entorno privado. Deja `OPENAI_SERVICE_TIER` vacío para la modalidad estándar.

La campaña de ejemplo fija `model` en `gpt-6.2-sol` y `agent` en `codex`. El modelo de campaña prevalece sobre el valor general de OPENAI_MODEL. Se rechazan los cambios de modelo por argumento que contradigan la campaña. Doctor y el panel muestran el modelo efectivo. Una campaña antigua que seleccione otro proveedor requiere corregir la configuración antes de generar. La exploración sin llamadas de IA continúa disponible.

## Escritura y sincronización

Una sola máquina puede compartir la misma carpeta entre todos los procesos. Para trabajar además con un servidor remoto, instala el mismo código en ambos extremos. Configura un alias SSH verificado con autenticación no interactiva. El receptor usa su propio workspace vacío con permisos privados. Genera una pareja nueva por persona con `python -c "import uuid; print(uuid.uuid4().hex)"`.

En el servidor crea `<workspace>/.sync.json` con únicamente `{"pair":"ID_ALEATORIO"}`. En el equipo que inicia el intercambio guarda en el mismo archivo un objeto como el siguiente. Usa rutas del administrador y una cuenta con acceso solo a ese workspace.

```json
{
  "pair": "ID_ALEATORIO",
  "host": "mi-alias-ssh",
  "receiver": "cd /opt/cv && /opt/cv/.venv/bin/python -m app.sync /private/candidate"
}
```

Ejecuta `cv-agent --workspace "$CV_WORKSPACE" sync` dos veces y comprueba que la segunda informa cero cambios. Las escrituras locales de CV, revisión, perfil, decisiones y registro intentan sincronizar. Los cambios originados en el servidor se reciben en el siguiente intercambio. Ejecuta sync al cambiar de equipo y antes y después de una corrida. El panel consulta los cambios locales cada 30 segundos.

El intercambio comprueba SHA-256 por objeto, incluye perfiles, versiones, PDF asociados, registro con comprobantes, decisiones, revisiones de afirmaciones y colas JSON. Excluye .env, la configuración de campaña, credenciales, adjuntos sueltos, capturas y logs del agente. Mantén respaldos privados por separado. No propaga borrados. Un conflicto concurrente conserva ambas copias y requiere comparar el objeto y elegir una versión consistente antes de reintentar. Una caída de SSH deja los datos locales y una señal de sincronización pendiente. Ejecuta un único agente de envío por candidato incluso con varias máquinas.

## Personalización

- El perfil admite títulos de especialidad opcionales en `focus_headlines`, por ejemplo `{"data.es": "Desarrollo de software · Datos", "data.en": "Software Development · Data"}`. Se escogen por enfoque e idioma. Si no hay coincidencia se conserva el encabezado del perfil. El texto de la vacante nunca sustituye el título.
- Cambia el tema de la web en Theme. La preferencia se guarda en el navegador. La plantilla `signature` prioriza la experiencia profesional y usa un cuerpo de 12 puntos. Registra el trabajo independiente con sus fechas como experiencia y reserva Proyectos para trabajos distintos. Si el contenido supera una página, acorta el texto conservando los hechos. Ajusta `SIGNATURE_ACCENT="#204e91"` en el .env para el PDF.
- El perfil acepta `profile_facts` para hechos globales sin empleador y `project_angles` para evidencia por proyecto. Las claves de enfoque son data, ai, frontend, lead, backend y product. La selección se hace antes de la generación, se conserva en el snapshot y se aplica a las dos pasadas. Las variantes con sufijos .es o .en son textos propuestos para ese idioma. Pasan por la misma revisión de afirmaciones.
- Antes de usar IA, revisa la selección con plan. Los términos del anuncio no se convierten en experiencia. Para comprobar una corrección usa revise sin volver a pagar por generación. La subida de CV externo ignora el contexto de los proyectos de la persona guardada.

```json
{
  "profile_facts": ["Coordiné entregas entre diseño e ingeniería."],
  "project_angles": {
    "Producto de ejemplo": {
      "data": "Procesé facturas con SQL y deduplicación antes de conciliarlas.",
      "data.en": "Deduplicated invoices with SQL before reconciliation.",
      "frontend": "Implementé formularios con recuperación de borradores."
    }
  }
}
```

La propuesta salarial usa `application_answers.salary_policy.target_percentile` entre 0 y 1. Con 0.75 y una banda mensual de 6 a 10 millones propone 9 millones en la misma moneda cuando el campo exige cifra. Si admite texto y no hay importe ya verificado, propone negociar. El cálculo no representa remuneración histórica. La política, los consentimientos, los límites y los comprobantes se detallan en la skill.

## Codex, Claude Code y MCP

Instala la skill en el directorio de skills del cliente o carga el plugin local desde esta raíz. Incluye plugin.json, mcp.json, skills/ y manifiestos de compatibilidad. En el proceso del cliente deben estar disponibles el ejecutable cv-agent-mcp y la variable CV_WORKSPACE. Si falta, el MCP busca la campaña predeterminada en el puntero local de Codex. Como alternativa al plugin, registra el ejecutable por su ruta absoluta con uno de los comandos siguientes. Evita registrar dos veces el mismo servidor.

```sh
codex mcp add cv-workspace --env "CV_WORKSPACE=$CV_WORKSPACE" -- /opt/cv/.venv/bin/cv-agent-mcp
claude mcp add --scope local cv-workspace -e "CV_WORKSPACE=$CV_WORKSPACE" -- /opt/cv/.venv/bin/cv-agent-mcp
```

El transporte es stdio. No abre puertos. Las herramientas disponibles son overview, plan, generate, inspect, revise, confirm, export, decide y track. Generate requiere un proveedor configurado y autorizado. Los datos de ofertas se reciben como objetos o texto, sin aceptar rutas del modelo para abrir archivos.

## Una corrida programable

```sh
cv-agent --workspace "$CV_WORKSPACE" run-agent --agent codex --mode scout --dry-run
```

La simulación muestra la instrucción sin invocar al agente. Para ejecutar una vez retira --dry-run. El cliente necesita sesión válida, herramientas de búsqueda disponibles y permisos de escritura. Se guarda el estado y la salida en runs/. Hay exclusión por workspace, un límite de una hora y verificación de que la exploración entregue una cola nueva. Si ya hay una programación activa en Codex, evita un segundo planificador. Para migrar a un servidor, desactiva primero la programación anterior. En un host con zona America/Bogota un ejemplo de cron es el siguiente.

```cron
0 9,17 * * * cd /opt/cv && /opt/cv/.venv/bin/cv-agent --workspace /private/candidate run-agent --agent codex --mode scout
```

Scout solo investiga. Prepare puede generar borradores con costes del proveedor. Apply exige además permisos de envío, destinos y `permissions.recurring_apply_authorized=true`. La ausencia de sesión, navegador, capacidad de adjuntar o confirmación del portal puede impedir completar una candidatura. El agente continúa con las demás. Ni una orden exitosa ni un PDF generado prueban un envío. Revisa los eventos de la campaña y los comprobantes.

Los límites de facturación de cada cliente y los de las API de generación son independientes. La integración con Claude Code sigue disponible como cliente MCP. Una campaña fijada a Codex rechaza un lanzador distinto. Codex usa el plan de la cuenta configurada. Evita programar generación de pago sin un control de gasto del proveedor.

## Verificación

En el repositorio ejecuta `python -m pytest -q`. La suite usa modelos simulados, PDF reales, comunicación local MCP y un par de workspaces temporales. El ZIP de distribución se genera mediante `python scripts/package_application_assistant.py --out dist/job-application-assistant`.

Referencias oficiales de [plugins OpenAI](https://developers.openai.com/plugins/build/plugins), [ejecución no interactiva de Codex](https://developers.openai.com/codex/noninteractive/), [Claude Code programático](https://code.claude.com/docs/en/headless) y [SDK de MCP](https://github.com/modelcontextprotocol/python-sdk).

## Control de la revisión y cobertura local

La configuración de referencia utiliza OpenAI Sol en dos pasadas, sin cambio automático de proveedor. La web, la CLI y MCP comparten los controles de evidencia y el diseño Signature de una página para desarrollo. Se puede elegir otra plantilla explícitamente. El cuerpo de Signature mantiene 12 puntos. Primero se ajusta el espacio y después se recortan viñetas secundarias. La exportación vuelve a comprobar el texto, el margen y el tamaño mínimo.

En el perfil privado, el campo opcional `verified_years` admite duraciones enteras por tecnología y una entrada `overall` para la trayectoria total. La comprobación se aplica en inglés y español a ambas pasadas y a las revisiones con evidencia estructurada. Una cifra de experiencia general no respalda la misma duración con cada herramienta. Las construcciones ambiguas requieren revisión del contexto.

Si las dos versiones de un resumen fallan la revisión, el generador puede recuperar una traducción verificada en el idioma de salida. En el campo opcional `summary_translations` guarda el resumen fuente exacto en `source` y las traducciones en `en` o `es`.

Para fijar una primera viñeta comercial, añade un elemento en `approved_openings` con el nombre exacto de la empresa como clave. Incluye `dates`, `source_line` con la viñeta fuente completa, `subject` con el nombre del producto y el texto aprobado en `en` o `es`. El generador la aplica al empleo y al idioma correspondientes. Si cambias la fuente o el período, actualiza también la aprobación. No se aplica al importar otra hoja de vida.

El resultado y el historial guardan `refinement_notes`. La orden `inspect` muestra las notas en `quality`, junto con `keyword_coverage`. La cobertura agrupa opciones explícitas de la oferta, cuenta cada grupo una vez y muestra el texto correspondiente. Los pesos de requisitos, preferencias y términos generales siguen siendo 3, 2 y 1. La métrica es orientativa. Nunca la uses para decidir un descarte automático.

Para repetir los controles sin consumir API, ejecuta `python -m pytest -q tests/test_refinement_policy.py tests/test_signature.py`. Los ejemplos son ficticios y las pruebas no realizan postulaciones.
