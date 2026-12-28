# CLAUDE.md

Instrucciones para Claude (y cualquier asistente de código) al trabajar en este repositorio.

## Qué es este proyecto

**Radar de Identidad** es un radar de inteligencia **en español** sobre identidad digital y sobre las noticias de IA y ciberseguridad que cambian **cómo decidimos en quién o en qué confiar**. Es un proyecto personal de Hiram Morlán, construido solo con fuentes públicas.

El código parte de [flyryan/ai-news-aggregator](https://github.com/flyryan/ai-news-aggregator) (Apache 2.0), pero es un **proyecto aparte**, con otro propósito, otra marca y otras fuentes. Los cambios respecto al original están en `NOTICE` y la documentación técnica original se conserva en `docs/upstream/`.

## Reglas de trabajo

- **Idioma.** Todo lo visible (sitio, documentación, prompts editoriales) va en español. Se conservan en inglés los términos de la industria: passkey, token, OAuth, OpenID Connect, MFA, SSO, CIAM, IAM, phishing, deepfake, ransomware, account takeover, KYC. Los prompts de imagen van en inglés.
- **Fuentes públicas solamente.** Nunca uses, pidas ni supongas información interna, clientes o sistemas del empleador de Hiram.
- **Verifica antes de afirmar.** No inventes cifras, fechas ni citas. Si algo no está confirmado, dilo.
- **Revisa el código real** antes de proponer cambios; si una sugerencia contradice el código, señálalo con archivo y línea.
- **Costos.** Claude: ~US$80/mes (créditos API del plan Max). Imágenes: < US$10/mes. Antes de cualquier cambio que suba el costo, estima el impacto y pide confirmación.
- **Acciones con efecto real.** No hagas push a `main`, despliegues ni corridas del pipeline (incluidas reanudaciones y backfills) sin confirmación explícita de Hiram. Correr tests no requiere permiso.
- **Commits.** Autor `hmorlan <hmorlan@users.noreply.github.com>` para no exponer correos personales en un repo público. Sin la línea `Claude-Session:` en los mensajes (decisión de Hiram, 25 nov: el repo es público); `Co-Authored-By` sí va.

## Criterio editorial

- **Regla de entrada:** ¿la noticia cambia cómo decidimos en quién o en qué confiar? Si no, no entra.
- **Sí entran:** ransomware que empezó por credenciales robadas o fatiga de MFA; agentes de IA que actúan con nuestros accesos; deepfakes que pasan la verificación de identidad; estándares (passkeys, OAuth, OpenID); regulación de identidad; desde el 3 dic, la criptografía que firma y autentica (migración poscuántica de passkeys, tokens y certificados; criptoanálisis, incluido el hecho con IA; avisos de gobiernos con plazos), la confianza en certificados web, la regulación de biometría y la verificación de edad; también identidades no humanas y secretos, open banking, el teléfono y el correo como prueba de identidad (SIM swapping, caller ID, DMARC), trabajadores con identidad falsa, identificación digital de gobierno, prueba de humanidad, sesiones ligadas al dispositivo, procedencia de contenido (C2PA), prompt injection contra agentes con accesos y quién paga un fraude.
- **No entran:** malware genérico, vulnerabilidades sin ángulo de identidad, noticias de IA sin relación con la confianza, y notas de mercado (rondas de inversión, adquisiciones, lanzamientos de producto) salvo que cambien cómo decidimos en quién o en qué confiar.
- **Formato de cada nota:** Qué pasó (2–3 frases, con enlace a la fuente) · Por qué importa · La pregunta de fondo (solo cuando aplica) · Nivel de señal (baja, media o alta).
- **Agnóstico de proveedores (política B, 27 nov).** No se usan blogs ni comunicados de **proveedores de identidad, autenticación, fraude o verificación** como fuente; sus sitios y las tribunas que firman se filtran (`config/proveedores.txt`, sección `[identidad]`). Excepción cerrada: la **investigación** de los equipos de inteligencia de amenazas de `config/proveedores.txt` `[investigacion]` (Cisco Talos, Unit 42, Google Threat Intelligence/Mandiant, Microsoft Threat Intelligence, Amazon Threat Intelligence) puede ser fuente directa, siempre atribuida y nunca sus anuncios de producto; la lista solo se amplía con el OK de Hiram. Para el resto de proveedores de seguridad sigue la regla general: Uno de esos proveedores (incluidos competidores o el empleador de Hiram) solo aparece cuando lo cubre una fuente independiente: prensa, organismos de estándares (FIDO, OpenID, IETF, NIST) o reguladores. Tono factual, sin comparar productos ni recomendar proveedores. Las afirmaciones de una empresa se atribuyen ("según la empresa").
- **Empresas que adoptan (desde 2026-11-11).** Bancos, retailers, aerolíneas y plataformas (por ejemplo Coppel, Davivienda, Aeroméxico o Meta con Muse) sí pueden ser el **sujeto** de una nota: lo que anuncian sobre biometría, fraude, verificación o agentes de IA marca el mercado. Nunca son fuente de análisis, lo que afirman va atribuido, y entran con señal baja o media salvo que la prensa independiente lo confirme. Pasan la misma regla de entrada: un anuncio de marketing no entra; uno que cambia cómo un agente compra o paga con nuestra cuenta, sí. Se siguen por nombre en `config/empresas.txt`.
- **Plataformas que fijan reglas de acceso (desde 2026-12-03).** Google (Workspace Updates, Google Cloud Security & Identity) y Apple Developer News entran como **fuente primaria de su propio anuncio** cuando cambian cómo un agente o una persona se autentica o accede: la nota lleva solo el hecho, quién lo anuncia ("según Google") y la fecha de entrada en vigor; el efecto va como pregunta de fondo, no como predicción. Un desarrollo así puntúa alto aunque no haya incidente. Microsoft Entra y Cloudflare no entran por esta vía (proveedor de identidad y de protección contra bots): solo vía prensa.
- **Análisis de autor.** Los blogs personales de expertos independientes (p. ej. Cybersecurity Compass, Spherical Cow, self-issued.info) se tratan como opinión y se citan por nombre del autor, no como noticia. No se usan blogs ni cuentas de autores que trabajan en empresas de identidad, fraude, verificación o protección contra bots.

## Cadencia (planeada)

- **Diario:** recolección y etiquetado, sin publicar.
- **Lunes, miércoles y viernes:** ediciones publicadas.
- **Domingo:** "La semana en identidad", análisis de fondo y guion del video semanal.

Hoy el workflow `.github/workflows/daily-pipeline.yml` **no tiene horario**: solo se ejecuta a mano (`workflow_dispatch`).

## Modelos

| Rol | Modelo |
|---|---|
| Triage diario | Claude Haiku 5.5 |
| Redacción | Claude Opus 5.5 con pensamiento adaptativo |
| Verificación y edición | Segunda pasada de Claude Opus 5.5 |
| Imágenes | Gemini 3 Pro Image, `gemini-3-pro-image` en modo `native` (API `v1beta`), 2 candidatas por edición en Batch API; revisión visual de cada candidata con Haiku 5.5 |

Usar Batch API donde no se necesite respuesta inmediata. **No usar Fable en el pipeline** (costo). La revisión editorial posterior a publicar sí usa Fable 5.2, pero corre como tarea programada de Claude, fuera del pipeline y fuera de los créditos de la API; la verificación de sus hallazgos y la comparación con el Daily Brief usan Opus 5.5 en tareas programadas.

## Comandos

### Sitio (Svelte)

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173 (sirve ../web/data)
npm run build      # genera el sitio estático en ../web
npm run check      # verificación de tipos
npm run test:titles
```

Sin ediciones en `web/data/index.json`, la portada muestra "Próximamente".

### Pipeline (Python)

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp config/providers.yaml.example config/providers.yaml   # agregar API keys (no se sube)
python3 run_pipeline.py --config-dir ./config --data-dir ./data --web-dir ./web

TARGET_DATE="2026-11-04" python3 run_pipeline.py ...     # fecha específica
python3 run_pipeline.py --resume ...                       # reanudar tras una falla
python3 run_pipeline.py --resume-from 4.7 ...              # regenerar solo la imagen
```

**Semántica de fechas:** `TARGET_DATE` es la fecha de la edición; cubre las noticias del día anterior (zona horaria de la variable `TZ`, `America/Mexico_City` en el workflow).

### Tests y verificación

```bash
python3 -m unittest discover -s tests -p '*_test.py'   # tests de Python (sin red)
python3 scripts/repair_edition.py config/reparaciones/AAAA-MM-DD.json --web-dir ./web --dry-run   # simula una reparación
python3 scripts/check_feeds.py            # estado de cada fuente, sin costo
python3 scripts/check_feeds.py --pending  # incluye candidatas comentadas
python3 scripts/source_health_alert.py --dry-run   # simula la alerta de fuentes caídas
GOOGLE_API_KEY=... python3 scripts/check_image_model.py              # confirma el modelo de imagen, sin costo
GOOGLE_API_KEY=... python3 scripts/check_image_model.py --generate   # una imagen de prueba (~US$0.14)
```

`tests/admin_auth_test.py` necesita además `pip install -r admin_service/requirements.txt`.

**Red en el entorno en la nube de Claude:** npm y pip deben pasar por el proxy, por ejemplo `NO_PROXY= no_proxy= npm ci --noproxy=localhost --proxy "$HTTPS_PROXY" --https-proxy "$HTTPS_PROXY" --cafile /root/.ccr/ca-bundle.crt`.

## Configuración

| Qué | Dónde |
|---|---|
| Fuentes de noticias | `config/rss_feeds.txt` |
| Investigación y estándares | `config/research_feeds.txt` (los borradores del IETF llevan su resumen oficial del datatracker desde el 30 nov) |
| arXiv | `agents/gatherers/research_gatherer.py` (`CATEGORIES`, hoy solo `cs.CR`) |
| Reguladores sin RSS (MX, ES, CO, AR, CL, PE, CR, EE. UU., UE; desde el 30 nov también HKMA, MAS y FCA) | `config/regulators.txt` → `agents/gatherers/regulator_sources.py` (página de prensa directa o Google News; vista previa: `python3 -m agents.gatherers.regulator_sources --hours 72`) |
| Empresas e iniciativas observadas (bancos, retail, aerolíneas, plataformas, laboratorios de IA de frontera incluidos los chinos, protocolos de agentes, cartera europea; desde el 3 dic también CIRG, confianza en certificados web, migración poscuántica, NSA, Ofcom y eSafety) | `config/empresas.txt`, mismo recolector por Google News (vista previa: `python3 -m agents.gatherers.regulator_sources --empresas --hours 168`) |
| Filtro previo de identidad para fuentes ruidosas | Directiva `filtro=identidad` (título y resumen) o `filtro=titulo` (solo título, para boletines como CERT-FR) en `config/rss_feeds.txt` y `config/research_feeds.txt` → `agents/gatherers/identity_filter.py`; ahí también se descartan webinars y contenido patrocinado |
| Mastodon y Bluesky | `config/mastodon_accounts.txt`, `config/bluesky_accounts.txt` (directiva `filtro=identidad` por cuenta para las generalistas) |
| Hacker News | `config/hackernews.txt` (búsquedas en la API pública de Algolia; mínimo `HACKERNEWS_MIN_POINTS`, 20) |
| X y Reddit | Desactivados. X: API de pago por uso, en evaluación. Reddit: descartado (apagó sus RSS el 13 nov 2026 y retira su API pública; no se usan scrapers de terceros); desde el 25 nov el pipeline ni lo intenta (estado `disabled`), `REDDIT_ENABLED=1` lo reactiva |
| Prompts editoriales | `config/prompts.yaml` (en español): notas, verificación y coherencia (fase 4.4: lleva las correcciones a resúmenes y temas) |
| Reparaciones de ediciones publicadas | `config/reparaciones/<fecha>.json` → `scripts/repair_edition.py` (workflow **Reparar edición**); `notas_retiradas` quita una nota (la entrada sigue en su categoría) |
| Modelos, keys y URL base | `config/providers.yaml` (copia de `providers.yaml.example`) |
| Imagen de cada edición (v3.2) | `config/hero_prompt.yaml` (bloque fijo, referencias, grabado y umbrales de control), `config/hero_motivos.yaml` (banco de motivos), `assets/hero-ref/` (2 referencias), `config/hero_archivo.yaml` + `assets/hero-archivo/` (respaldo: nunca una edición sin imagen), `generators/hero_v32.py` y `generators/hero_postprocess.py`; memoria en `data/hero_historial.json` (viaja en R2) |
| Identidad visual del sitio | `docs/identidad-visual.md` |
| Estado de las fuentes | `docs/fuentes.md` |

**Rescates del filtro de relevancia (`agents/analyzers/news_analyzer.py`, `rescue_identity_cves`):** vuelven al ranking las entradas con un CVE y un sistema de identidad en el título o a menos de 200 caracteres (máx. 10), las de toma de cuentas o phishing kit por título aunque no traigan CVE (máx. 5) y las reglas de reguladores de Latinoamérica con fecha de entrada en vigor (máx. 5). «Banxico/CNBV/Condusef en prensa» aceptan además títulos de pagos y transferencias (SPEI, QR, banca abierta), y el log de empresas dice cuántos resultados trajo cada consulta y por qué se omitieron. Desde el 23 dic las búsquedas de Google News reintentan también 502/503/504; si falla más de la mitad, se repiten las fallidas tras 150 s (`GOOGLE_NEWS_REINTENTO_S`), y si aun así falla la mitad o más queda como degradación (`collection_status`) y el lint avisa `recoleccion_degradada`. Brasil tiene fuentes desde el 23 dic (Banco Central do Brasil, ANPD y «Pix en prensa», en portugués).

**Reglas del 23 dic (entran con la edición del 25):** un borrador con nombre individual que un grupo del IETF ya adoptó se etiqueta con el grupo (estados del datatracker, `_ietf_grupo`; una llamada de adopción no cuenta); los artículos enlazados desde Redes se leen con su fecha de publicación y se omiten si no la declaran; `.co` solo cuenta como Colombia con `.com.co`, `.gov.co` y similares o por el medio; el resumen de una entrada de regulador de solo titular lo arma el código (`resumen_solo_titular`); «El contexto» no repite lo que ya enlaza el resumen; un seguimiento confirmado apunta a la nota más reciente (`nota_mas_reciente`); y las consultas de `config/empresas.txt` que traen paréntesis no se envuelven en otros (Google News devolvía 0).

**Reglas del 28 dic (entran con la edición del 30):** el «Qué pasó» verificado admite 1.300 caracteres (`QUE_PASO_VERIFICADO`; con 900 se perdían las correcciones del verificador); los comentarios del modelo sobre su insumo se quitan oración por oración en tarjetas, resúmenes de categoría y temas; `config/proveedores.txt` `[excluidos]` lista sitios que no son fuente (contenido automático o sin autor); y en las búsquedas de `config/empresas.txt` las copias de una misma historia no gastan el tope por consulta (`misma_historia`).

Para agregar una fuente: añadirla al `.txt` correspondiente, correr `scripts/check_feeds.py` y documentarla en `docs/fuentes.md`.

**Recolección continua:** `.github/workflows/recoleccion.yml` corre `scripts/snapshot_feeds.py` cada 6 horas (sin costo) y guarda lo que muestran los feeds de `config/rss_feeds.txt` en una caché (`agents/gatherers/feed_cache.py`, viaja en `actions/cache`). La edición la restaura y junta lo guardado con lo que trae cada feed en vivo, así un feed que solo muestra sus 10 notas más recientes no pierde las del día anterior.

**Un hecho, una entrada:** el ranking de Noticias devuelve `mismo_hecho` (grupos de notas que cuentan lo mismo) y, desde el 30 nov, `agents/same_story.py` agrega los duplicados exactos (misma URL, también AMP, o mismo título); deja una entrada y las demás aparecen en el sitio como "También lo cubren".

**Cobertura amplia (desde el 3 dic):** antes del ranking de Noticias, `agents/coverage_review.py` agrupa con Haiku las notas que cuentan el mismo hecho; los grupos con 5 o más medios distintos y puntaje máximo menor a 60 los vuelve a puntuar Opus viendo todo el grupo (máx. 3 grupos, ~US$0.05–0.15 por edición; `COVERAGE_REVIEW=0` lo apaga). El grupo se pliega como "También lo cubren". Desde el 23 dic los resúmenes semanales no entran a los grupos y la entrada que queda lleva `grupo_textos`: si su texto es corto (solo la frase del RSS), el redactor y el editor reciben también el de los otros medios, con su nombre («[También lo cubre: The Register]»).

**Zona gris (desde el 4 dic):** en Noticias e Investigación, `agents/coverage_review.py` (`revisar_zona_gris`) manda a Opus, en una llamada, hasta 30 notas que Haiku puntuó entre 50 y 74; Opus solo puede subirlas (mínimo 10 puntos), nunca bajarlas. ~US$0.30–0.80 por edición; `ZONA_GRIS=0` lo apaga. Desde el 16 dic, las reglas de reguladores o empresas observadas que dicen cuándo entran en vigor pasan desde 40 puntos y van primero (`con_vigencia`), y el log dice también qué se revisó y no subió.

**Lugar fijo para Latinoamérica (desde el 16 dic):** si ninguna nota de la edición es de Latinoamérica (sin contar España) y entre los candidatos hay una entrada de la región con 70 puntos o más, `agents/edition_notes.py` (`latam_reserve`, `apply_latam_slot`) pide al redactor, en la misma llamada, la nota de una de las 3 mejores entradas de la región (elige la de más peso para un lector profesional) en `nota_reserva` y la cambia por la nota de señal baja o media con menor puntaje (nunca la principal ni una de señal alta). La región la decide el país del recolector o, si no hay, `generators/region.py` (`is_latinoamerica`). Costo extra mínimo (una nota más de salida); `LATAM_FIJO=0` lo apaga. Desde el 16 dic no usa entradas de solo titular, no saca una nota con más puntaje que la reserva y Brasil cuenta como región.

**«El contexto» (desde el 21 dic):** hasta 3 historias que cubren 3 o más medios distintos, que no son nota y que tienen un ángulo indirecto pero plausible de confianza. El código elige 6 candidatas por medios (`contexto_candidates`), el redactor escoge en la misma llamada de notas (`contexto`: una frase atribuida y una pregunta) y `apply_contexto` agrega la sección «El contexto» al resumen antes de «Qué vigilar», a tiempo para que el editor final la revise con el texto completo. `CONTEXTO=0` lo apaga. Desde el 23 dic no toma resúmenes semanales («Week in review», «In Other News»…) ni historias que ya salieron (con continuidad o pista de seguimiento).

**Repeticiones fuera de temas y resumen (desde el 21 dic):** una entrada que el curador de continuidad marca como repetición (`rehash`, `should_demote`) queda con `freshness.exclude_from_summaries` y no llega a los temas ni al resumen ejecutivo.

**«Lo principal» = titular (desde el 18 dic):** si después del editor «Lo principal» no enlaza la nota del titular, `align_principal` lo reescribe en código con esa nota y pasa el texto anterior, con sus enlaces, a la primera viñeta de «Lo que cambia».

**Editor final (fase 4.45, desde el 4 dic):** después de la coherencia, `agents/edition_notes.py` (`final_edit`) baja el texto completo de cada entrada enlazada (hasta 40, aunque su RSS sea largo) y Opus revisa titular, resumen ejecutivo, resúmenes, temas y notas contra él con el prompt `orchestration.edition_editor` (quién dijo qué, reservas que cambian el sentido, certeza, cifras, «Lo principal» = titular, seguimientos, viñetas rotas, autores). Mismo formato de ajustes que la coherencia; ~US$1–2 por edición; `EDITION_EDITOR=0` lo apaga. Hace antes de publicar lo que hacía la verificación de las 5:15 después.

**Frescura (desde el 3 dic):** `agents/staleness_checker.py` ya no topa en 55 una nota solo porque el tema salió antes: también las que la heurística marca como viejas pasan por el editor (Haiku, hasta 10 por categoría) y, si traen un hecho nuevo (otro actor, una negociación, un informe, una sanción, una fecha), entran y la continuidad las marca como seguimiento. Las señales de hecho nuevo incluyen español y se apagó la heurística de gasto de tokens del proyecto original.

**Seguimientos:** la continuidad (`agents/continuity/coordinator.py`) compara contra las últimas 3 ediciones publicadas, no contra días de calendario (30 nov: con L-M-V, el lunes no veía la edición del viernes). Desde el 2 dic, `agents/continuity/entities.py` agrega una pista sin IA (`posible_seguimiento`: nombres poco frecuentes y cifras en común con notas anteriores, p. ej. IDScan → Nexus); el redactor y la verificación de notas reciben ambas, y toda nota con seguimiento confirmado abre con «Seguimiento del D de mes:». Desde el 18 dic la pista compara también contra las entradas de las 3 ediciones anteriores (`previous_entries`): todas por misma URL o mismo CVE, y las que salieron en el resumen o los temas además por un nombre distintivo en los dos títulos (`distintivos`: con cifra, mayúscula interna, guion o de dos palabras). El lint `seguimiento_sin_marca` usa el mismo cruce para las notas y las viñetas del resumen. Desde el 23 dic también cuentan, por nombre distintivo en el título, las notas de los últimos 30 días (`previous_notes_older`; 1Password fue nota el 27 nov y volvió el 21 dic).

**Ediciones retiradas:** las fechas de `config/ediciones_retiradas.txt` (hoy, la prueba del 10 nov) no se restauran de R2 ni se publican; el workflow manual **Retirar ediciones** (`scripts/retirar_ediciones.py`) las quita del índice, los feeds y la búsqueda. El objeto en R2 se conserva como respaldo.

**Pistas de ransomware (no se publican):** tras publicar, `scripts/pistas_ransomware.py` baja de ransomware.live los reclamos de México, LatAm y España del periodo de la edición y los sube como artefacto `pistas`. Son reclamos de grupos criminales sin verificar: el revisor editorial solo busca si la prensa independiente los confirmó. Nunca se guarda la dirección .onion.

**Capturas para la revisión:** tras publicar, el pipeline toma capturas del mismo build (`scripts/capturas.py`: portada con las notas abiertas, categorías y archivo; escritorio y móvil; claro y oscuro) y las sube como artefacto `capturas`. Las usa el revisor editorial, porque el sitio está detrás de Cloudflare Access.

**Fuentes para la revisión:** tras publicar, `scripts/fuentes_notas.py` baja el texto completo de la fuente de cada nota (y de su vía) y lo sube como artefacto `fuentes` (`fuentes.json` + un .txt por enlace). Lo usan Fable y la verificación, porque en una tarea programada WebFetch no puede pedir aprobación. Los sitios que bloquean bots quedan marcados "sin texto completo".

**Revisión mecánica antes de publicar:** `scripts/lint_edicion.py` lista nombres de fuente crudos, autor genérico, inglés, comentarios internos y una nota de LatAm fuera del resumen; la corrida lo sube como artefacto `lint`. Desde el 27 nov, `enlace_roto`, `autor_generico` y (30 nov) `texto_cortado` **bloquean**: el sitio no se despliega, la corrida termina en rojo y la edición (ya en R2) se publica con **Reparar edición**; los demás tipos solo avisan. Desde el 2 dic avisa también de `cifra_dudosa` (una cifra del resumen que no está en la entrada enlazada, o un «más de» que la fuente no dice), `seguimiento_sin_marca` y fuentes crudas en los «Según X» del resumen. Desde el 30 nov también avisa de `enlace_dudoso` (el contexto del enlace no comparte palabras con la entrada) y `atribucion_dudosa` (la frase nombra a un medio que no es el de la entrada enlazada); si no dan falsos positivos, pasarán a bloquear. Los arreglos van en el código que produjo el error: `generators/source_names.py` (`display_source`), `generators/themes.py` (fusión de temas), `generators/social_filter.py` (Redes: corte 40) y los avisos de seguimiento en español de `agents/continuity/coordinator.py`.

**Correcciones (registro interno):** cada reparación guarda en `summary.json → reparaciones` las notas que cambió, un `aviso` y la lista de `cambios` (una segunda ronda en la misma edición solo registra lo nuevo: `aviso_ronda`, `motivo_ronda`). Desde el 2 dic (decisión de Hiram) el sitio **no** las muestra: son parte del proceso.

**Alerta de fuentes caídas:** `.github/workflows/source-health.yml` corre `check_feeds.py` todos los días a las 07:17 (CDMX), sin costo. Si una fuente falla dos revisiones seguidas (o la página de prensa de un regulador deja de devolver notas), la corrida termina en rojo y GitHub manda correo (con Issues activados, además abre un issue `salud-fuentes` que se cierra solo al recuperarse).

## Arquitectura

### Fases del pipeline (`run_pipeline.py` → `agents/orchestrator.py`)

| Fase | Qué hace |
|---|---|
| 0 | Contexto del ecosistema (fechas de lanzamiento de modelos, para evitar alucinaciones) |
| 1 | Recolección en paralelo: noticias (RSS), investigación (arXiv + blogs), redes (Mastodon, Bluesky) |
| 2 | Análisis por categoría |
| 3 | Temas transversales entre categorías |
| 4 | Resumen ejecutivo |
| 4.2–4.45 | Notas, verificación, coherencia y editor final con el texto completo de las fuentes |
| 4.5 | Enlaces internos en los resúmenes |
| 4.6 | Detección de lanzamientos de modelos |
| 4.7 | Imagen de la edición (21:9) |
| 5–6 | Ensamblado y JSON para el sitio (`web/data/`) |
| 6.2 | Replay de la corrida (`/replay`) |
| 6.5 | Feeds Atom (`web/data/feeds/`) |
| 7 | Corpus de búsqueda |

Las fases principales guardan checkpoints en `data/checkpoints/{fecha}/`, lo que permite `--resume` y `--resume-from N`.

### Perfiles de análisis

Los perfiles internos se traducen al `effort` del pensamiento adaptativo de Claude: QUICK → high, STANDARD → xhigh, DEEP → xhigh, ULTRATHINK → xhigh (desde el 2 dic, para que el mes quepa en US$100; `LLM_EFFORT_DEEP=max` y `LLM_EFFORT_ULTRATHINK=max` lo regresan). **Ojo:** `agents/model_roles.py` manda todo perfil ≤ STANDARD a Haiku; para que una llamada vaya a Opus usa DEEP o ULTRATHINK. El tope de salida lo fija `LLM_ADAPTIVE_MAX_TOKENS` (incluye pensamiento + respuesta).

### Directorios

| Directorio | Contenido |
|---|---|
| `agents/` | Orquestador, cliente LLM, recolectores (`gatherers/`) y analizadores (`analyzers/`) |
| `generators/` | JSON del sitio, imagen, feeds, búsqueda y replay |
| `frontend/` | Sitio en SvelteKit + Tailwind (salida estática a `web/`) |
| `config/` | Fuentes, prompts, proveedores y estilo de imagen |
| `scripts/` | Utilidades (verificación de fuentes, regenerar imagen, reparaciones) |
| `tests/` | Tests de Python |
| `docs/` | Documentación del proyecto; `docs/upstream/` es la del original |

### Sitio

- `web/_app/` y los HTML compilados no se versionan: los genera `npm run build` (y Cloudflare Pages al desplegar).
- **CSP:** la política de scripts vive solo en el `<meta>` que genera SvelteKit (`frontend/svelte.config.js`, `kit.csp`). No agregues `script-src` ni `default-src` en cabeceras del servidor, porque bloquearía los scripts con hash y dejaría la página en blanco.
- Las URLs de las notas se filtran por esquema (http, https, mailto) en `generators/json_generator.py` y en `frontend/src/lib/services/sanitize.ts`.

## Despliegue

GitHub Actions como motor y Cloudflare Pages (proyecto `radar-identidad`, Direct Upload) para el sitio estático en `radar.hirammorlan.com`. Durante la beta las ediciones no se guardan en el repo público (`commit_outputs=false`): el pipeline compila el sitio y lo sube con `scripts/deploy_site.sh` (wrangler). Para redesplegar solo el diseño: workflow manual **Publicar sitio** (incluye la última edición del pipeline). Para corregir el texto de una edición ya publicada sin volver a correr el pipeline: parche en `config/reparaciones/<fecha>.json` y workflow manual **Reparar edición** (baja R2, aplica `scripts/repair_edition.py`, valida, regenera feeds y búsqueda, sube a R2 y publica; sin costo de API). Secretos: `CLOUDFLARE_API_TOKEN` (Cloudflare Pages: Edit) y `CLOUDFLARE_ACCOUNT_ID`. El sitio va detrás de Cloudflare Access hasta el lanzamiento.

## Infraestructura heredada que no aplica

Los directorios `admin_service/`, `deploy/`, `webhook/` y `shadow/`, y los scripts asociados (`trigger_rebuild.sh`, `deploy.sh`, `verified_sync.sh`, Mullvad, Reddit, Twitter), son del servidor del proyecto original y **no se usan aquí**. Siguen en el repo porque parte del pipeline y de los tests importan módulos de ellos (por ejemplo, `agents/jev_relevance.py` usa `shadow/`). Se retirarán con cuidado, corriendo los tests en cada paso.
