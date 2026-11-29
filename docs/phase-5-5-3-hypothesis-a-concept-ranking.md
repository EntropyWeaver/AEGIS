# AEGIS 5.5.3 · Hipótesis A sobre candidatos de concepto

La prueba aísla la generación de candidatos. Mantiene las 107
preguntas e instantáneas de 5.4, los campos inferidos y los
paquetes BGE congelados de D.2. Se limita a los casos donde
`concept` es el único campo pendiente. Las propuestas se registran
para diagnóstico. D.2 proporciona las decisiones de referencia.

## Diseño

1. **D.2 por solapamiento.** Ordenación retrospectiva de los candidatos
   registrados en D.2 por número de términos compartidos. D.2 exige
   además sus condiciones de selección e intención para emitir una
   propuesta utilizable. Esta ordenación mide disponibilidad de
   candidatos y se calcula en el evaluador.
2. **BM25 sobre el paquete.** Ordenación local de las etiquetas de
   concepto que aparecen en citas válidas del paquete congelado.
3. **BM25 sobre el catálogo.** Misma puntuación, ampliando los
   candidatos a las etiquetas del documento cuyos otros cinco
   campos coinciden exactamente con el alcance inferido.

Los dos brazos BM25 comparten un índice, con una entrada por
etiqueta canónica distinta del documento. Usan los términos de D.2
y retiran de la consulta los términos de los campos ya conocidos.
La pertenencia al paquete se registra sin afectar la puntuación.
Las cifras de las celdas y las anotaciones de referencia quedan
fuera del índice. La propuesta de investigación admite registrar
candidatos incluso donde D.2 conserva un veto. Una posición en el
ranking no equivale a resolver el alcance ni activa el verificador.

La cohorte principal son los 11 fallos respondibles de D.2 cuyo
único desajuste de alcance fue el concepto. El análisis incluye
también todos los casos elegibles y los controles de aclaración
y abstención. El evaluador mide Recall@1 y Recall@3, con empates
en su última posición posible. Un líder de diagnóstico tiene al
menos dos términos en común y una puntuación al menos 1,5 veces
la del segundo, si hay un segundo. Es una señal heurística.

El criterio para avanzar con este método es aumentar Recall@3
frente al BM25 restringido al paquete en la cohorte principal,
sin perder aciertos a ese corte ni crear nuevos líderes en los
controles de aclaración. La cobertura se compara también con el
inventario ya registrado en D.2. Se mide el tiempo de ranking
por separado de la construcción del índice.

## Resultados

| Ranking | Recall@1 en los 11 fallos | Recall@3 en los 11 fallos | Recall@3 en las 13 respondibles elegibles |
| --- | ---: | ---: | ---: |
| Solapamiento reconstruido de D.2 | 2/11 | 4/11 | 5/13 |
| BM25 sobre el paquete | 3/11 | 4/11 | 5/13 |
| BM25 sobre el catálogo | **4/11** | **5/11** | **6/13** |

Las 107 consultas se incluyeron en la auditoría y 17 cumplieron
la condición de elegibilidad. Los dos brazos BM25 asignaron los
mismos puntajes a los conceptos compartidos en todos los casos.
El catálogo ganó un caso a ambos cortes frente al brazo de paquete
y conservó sus aciertos. La mejora de BM25 sobre el paquete frente
al solapamiento de D.2 en Recall@1 correspondió a la masa del protón.

El caso ganado por el catálogo fue la **constante de estructura
fina**. Su etiqueta pasó al primer lugar y la de su inversa quedó
segunda. La cita correcta estaba fuera del paquete BGE. Ambas
etiquetas coincidían con «constant» y la primera carecía de un
liderazgo según la regla predefinida. El hallazgo habilita estudiar
una búsqueda focalizada a partir de un candidato sin evidencia
en el paquete. Todavía queda por demostrar que resuelve la consulta.

Entre los ocho fallos de la cohorte principal cuya cita ya estaba
en BGE, ambos brazos colocaron cuatro conceptos en el top 3.
Los cuatro restantes carecían de términos informativos compartidos
con la etiqueta de referencia y quedaron fuera del ranking. La
ampliación del catálogo aislada deja al descubierto esa brecha
léxica en esta muestra.

Hubo un líder fuerte en **1/2** controles elegibles de aclaración y
en **1/2** de abstención en cada brazo. Fueron los mismos casos de
CODATA observados en D.2, donde «alpha particle mass» lideró por
«particle» y «mass». Las decisiones heredadas de D.2 fueron
aclaración y abstención, respectivamente. El ranking cumple
el criterio de avance sobre candidatos, con un acierto adicional
en Recall@3 y cero pérdidas o líderes nuevos en aclaración. El
margen de puntuación por sí solo sigue siendo una señal insuficiente
para aceptar una respuesta. De los 44 controles, cuatro eran
elegibles en este ensayo.

| Medición local | n | p50 | p95 |
| --- | ---: | ---: | ---: |
| BM25 sobre el paquete | 17 | 0,048 ms | 0,154 ms |
| BM25 sobre el catálogo | 17 | 0,065 ms | 0,142 ms |
| Construcción del índice por documento | 10 | 0,277 ms | 3,622 ms |

Los tiempos corresponden a una corrida con el brazo de paquete
primero. El ranking excluye validar el paquete, cargar las
instantáneas e inferir el alcance. El coste fue **0 USD de API**
y cero llamadas. Se aprobaron 84 pruebas. Se omitió una integración
opcional que requiere los pesos locales de BGE. El replay consume
los paquetes ya generados. El tamaño de las cohortes y la selección
en desarrollo limitan lo que podemos inferir sobre generalización.

## Reproducción

```bash
python -m pip install -e ".[graph,openai]"
export LANGSMITH_TRACING=false
python -m unittest discover -s tests -v
python -m examples.run_concept_hypothesis_a runs/AEGIS-5.5.3-A-recuperacion-local.jsonl \
  runs/AEGIS-5.5.3-D2-intencion.jsonl > runs/AEGIS-5.5.3-hipotesis-A-ranking.jsonl
python -m examples.evaluate_concept_hypothesis_a runs/AEGIS-5.5.3-hipotesis-A-ranking.jsonl \
  runs/AEGIS-5.5.3-D2-auditoria.jsonl --output runs/AEGIS-5.5.3-hipotesis-A-auditoria.jsonl \
  > runs/scope553-hypothesis-a-summary.json
```

Las entradas congeladas se describen en el
[informe de D.2](phase-5-5-3-d2-intent-grounding.md). La auditoría
incluye por caso los rankings, la decisión histórica, la referencia
y los aciertos en cada corte.

- SHA-256 del ranking `e196882d58f4727150eba3acd74dfa29addda6e8a355e0242825a02063ee88e1`
- SHA-256 de la auditoría `027117c1a17144d7b3abfc55b7aacf55c2329af81262fb5b87f510328e1d7714`
