# Anótalo — DynamoDB.
# TODO (paso 2): tabla `notas` (partición usuario_id, orden nota_id) con GSI
# (partición fecha_vencimiento, orden usuario_id), TTL habilitado con el
# atributo expira_en (borradores a 24 h) y tabla `contadores`
# (partición contador_id; ítems usuario#, global# y preguntas#),
# ambas PAY_PER_REQUEST.
