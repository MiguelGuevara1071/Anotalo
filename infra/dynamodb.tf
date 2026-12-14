# Anótalo — DynamoDB.
# TODO (paso 2): tabla `notas` (partición usuario_id, orden nota_id) con GSI
# (partición fecha_vencimiento, orden usuario_id), TTL habilitado con el
# atributo expira_en (borradores y ítems job# a 24 h) y tabla `contadores`
# (partición contador_id; ítems usuario#, global# y preguntas#),
# ambas PAY_PER_REQUEST.
# Contadores: UpdateItem ADD valor :uno con condition
# attribute_not_exists(valor) OR valor < :tope (crea el ítem del día y
# nunca deja pasar el tope). Ítems job#: al completar Transcribe se fija
# nota_id con condition attribute_not_exists(nota_id) (idempotencia).
