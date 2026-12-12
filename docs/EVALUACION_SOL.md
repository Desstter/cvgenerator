# Evaluación de Sol y controles de experiencia

11 de diciembre de 2026

La referencia de generación sigue siendo OpenAI GPT-6.2 Sol en nivel estándar y dos pasadas. La segunda pasada conserva el texto respaldado de la primera cuando pierde información de experiencia o incorpora afirmaciones sin evidencia. El historial conserva el borrador, el resultado, las notas y la cobertura. El agente puede revisar las decisiones con la orden de inspección.

## Comparación

| Prueba | Resultado observado |
|---|---|
| Ensayo inicial | 10 ofertas, 4 modelos de OpenAI, 18 configuraciones y 180 PDF |
| Contraste de la frase comercial | 36 preferencias por la versión completa en 9 contextos en inglés, 2 lectores y 2 órdenes |
| Ofertas adicionales del archivo privado | 30 empresas distintas, 22 hojas de vida en inglés y 8 en español |
| Nuevas llamadas de Sol | 30 adaptaciones y 7 refinamientos con la API |
| Regresión intencional en los 30 borradores | En los 30 se recuperó texto respaldado después de alterar la duración, la tecnología y la descripción comercial |
| Revisión histórica de 114 pares | 90 pares del ensayo inicial y 24 sintéticos. Los controles señalaron 26 versiones antes de la recuperación. Las 114 salidas pasaron la comprobación de afirmaciones bloqueantes después de la recuperación |
| Cobertura local en las 30 ofertas adicionales | Media de 25,63 a 26,09 sobre el mismo texto. Se detectaron grupos de alternativas en 13 ofertas |
| Cobertura local en las 10 ofertas originales | Media de 18,94 a 20,18 sobre el mismo texto |
| PDF | 40 casos renderizados en Windows y en Linux con el motor del servidor. Una página en todas las muestras |

El umbral de gasto limitó los refinamientos nuevos. Las pruebas de regresión controladas no se cuentan como llamadas del modelo. Las alternativas de redacción se evaluaron mediante lectores automáticos. Su discrepancia y la selección de vacantes de archivo limitan las conclusiones. La evaluación no mide respuestas de empresas. Las muestras con texto reescrito siguen sujetas al control de evidencia de la campaña.

## Reproducción de los controles

Ejecuta `python -m pytest -q` en el entorno de desarrollo. Las pruebas de regresión usan datos ficticios. El conjunto real de ofertas, los perfiles, los PDF, las respuestas de modelos y el gasto por llamada permanecen fuera del repositorio. Para comparar cambios de cobertura utiliza exactamente el mismo texto y plantilla con ambos algoritmos. Para comparar una revisión conserva el borrador y separa el costo de generación del costo de evaluación.

La lógica de coincidencia admite plurales revisados y grupos de opciones expresas. Evita derivar una habilidad por semejanza textual y registra la evidencia visible. Las expresiones que no se puedan interpretar sin ambigüedad requieren revisión. La puntuación solo ayuda a inspeccionar el texto.
