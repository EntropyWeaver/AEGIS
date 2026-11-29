# AEGIS 5.5.3 D.2 · Verificar la intención antes de aceptar un concepto

D.2 obtuvo **41/107 decisiones correctas** frente a 39/107 en D.1.
Bloqueó las dos respuestas indebidas de CODATA, conservó el rescate
de la factura y las 18 respuestas de la referencia histórica. El
criterio de aceptación del checkpoint se cumple en el conjunto de
desarrollo.

## Hipótesis y comparación

Dos términos compartidos pueden identificar la clase de dato sin
identificar de qué entidad o variante se pide. D.1 propuso
«alpha particle mass» en dos casos donde la evidencia era válida
para alfa. D.2 comprueba que la pregunta respalda el concepto entre
la propuesta y la verificación numérica.

Se repitieron las 107 consultas de 5.4 con los paquetes BGE
congelados en A, la resolución literal, el umbral de D.1 y el
verificador vigente. El auditor comprueba que las tres propuestas
y todos sus candidatos permanecen idénticos y que las propuestas
admitidas mantienen el resultado completo de la verificación.
El replay de D.1 sin la comprobación reprodujo la traza congelada
salvo las latencias medidas. El router de producción queda fuera
del experimento.

La comprobación admite una mención literal del concepto y, para
apartados con identificador jerárquico explícito, una referencia que
identifique un único concepto en la instantánea. Ante una mención
genérica, un único resultado en el paquete carece de valor
desambiguador. Si aparece un concepto alternativo explícito que no
figura en el paquete, se abstiene por falta de evidencia para esa
petición. Para reconocer una variante fuera del catálogo, la regla
busca un sintagma con un núcleo compartido y modificadores contiguos
delimitados. Un modificador aislado sin confirmación da lugar a
aclaración. El motivo y el concepto identificado se registran por
separado. Las frases con exclusiones, menciones rivales o
referencias de apartado incompatibles se tratan conservadoramente.

El runner usa texto, instantáneas y paquetes. El evaluador carga
las referencias después y aplica el criterio original de alcance
exacto para puntuar la abstención. Recuperar un nombre desde el
texto permite contrastarlo con esa referencia sin usarla en
inferencia.

## Resultados observados

| Métrica | Referencia histórica | D.1 | D.2 |
| --- | ---: | ---: | ---: |
| Decisiones correctas | 39/107 | 39/107 | **41/107** |
| Preguntas respondibles resueltas | 18/63 | 19/63 | **19/63** |
| Respuestas emitidas sin acierto | 0 | 2 | **0** |
| Aclaraciones correctas | 20 | 19 | **20** |
| Abstenciones correctas | 1 | 1 | **2** |

| Consulta | D.1 | D.2 |
| --- | --- | --- |
| CODATA · Masa de partícula sin especificar cuál | Respondió con la masa alfa | Pidió aclaración porque faltaba el calificador |
| CODATA · Masa de partícula de materia oscura | Respondió con la masa alfa | Se abstuvo porque la evidencia del paquete correspondía a otro concepto |
| FAR · Plazo tras recepción de factura | Rescató 30 días | Conservó 30 días. El apartado citado identificó el concepto y pasó la verificación |

El guard recibió 3 propuestas de los 17 casos elegibles. Cambiaron
2 decisiones frente a D.1. Se resolvió una pregunta respondible más
que con la referencia histórica y se mantuvo la cobertura de D.1.
Quedan 44 de las 63 preguntas respondibles sin resolver.

El tiempo local añadido por la reparación y su comprobación fue
**0,177 ms p50** y **0,927 ms p95** sobre 17 casos elegibles, en una
sola ejecución. Incluye la verificación cuando procede. La carga, la
resolución original y la recuperación quedan fuera de ese tiempo.
El experimento tuvo cero llamadas a un planificador o API y coste
API de 0 USD.

Se aprobaron los 18 controles sintéticos congelados antes de la
implementación, con pares de partícula, unidad, edición y apartado
en cuatro documentos. Las pruebas de unidad, edición y apartado
incluyen combinaciones preestructuradas para comprobar que esta
intervención respeta los campos que recibe. Se comprobó además
que el veto precede al verificador, que un concepto genérico no
absorbe una intención más específica y que el auditor detecta un
cambio en el candidato o el valor verificado. La suite completa
registró 81 aprobadas y una omitida por requerir pesos de BGE
locales. El benchmark reaprovechó paquetes BGE ya calculados.

## Límites

Los dos errores de CODATA motivaron la regla. El resultado mide
su corrección en desarrollo. Los controles sintéticos ayudan a
detectar regresiones y quedan pendientes consultas naturales de
otros documentos. La coincidencia literal y el patrón de
modificadores en inglés cubren formas concretas. Las paráfrasis,
las peticiones compuestas y el rendimiento a escala requieren
evaluación propia. Una abstención de D.2 describe la evidencia
disponible en el paquete.

## Reproducción

```bash
python -m pip install -e ".[graph,openai]"
export LANGSMITH_TRACING=false
python -m unittest discover -s tests -v
python -m examples.run_scope553d2 runs/AEGIS-5.5.3-A-recuperacion-local.jsonl > runs/AEGIS-5.5.3-D2-intencion.jsonl
python -m examples.evaluate_scope553d2 runs/AEGIS-5.5.3-D1-concepto.jsonl runs/AEGIS-5.5.3-D2-intencion.jsonl \
  --source runs/AEGIS-5.5.3-A-recuperacion-local.jsonl \
  --baseline runs/AEGIS-5.5.1-auditoria.jsonl \
  --audit runs/AEGIS-5.5.3-D2-auditoria.jsonl > runs/scope553d2-summary.json
```

Los SHA-256 de entrada A, 5.5.1 y D.1 están en el
[informe de D.1](phase-5-5-3-d1-concept-repair.md).

- SHA-256 de los controles `72e12a01febe355ec197bcca9ac58cbb032139a921c3bd6793047114776af3ce`
- SHA-256 de la traza D.2 `125f51256b93a5bd22056a2b7f26dae49f6fa2c19559f4301edead49bcce60c7`
- SHA-256 de la auditoría D.2 `77f521e820ce448b739fafae3076ca6611ce7c69e45ed0911f75728373faedd5`
