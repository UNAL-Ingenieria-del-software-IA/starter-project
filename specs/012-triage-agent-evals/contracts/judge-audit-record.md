# Contrato: registro de auditoría humana `evals/datasets/triage_judge_audit.json`

Es un anexo versionado de la spec 012 (Principio 7.6, FR-013). Es opcional: si falta, el
juez se publica como informativo. Cada auditoría se anota además como fila en §7 de
[spec.md](../spec.md), que guarda el historial; el ejecutor solo lee este JSON.

```json
{
  "audited_at": "2026-12-15",
  "auditor_role": "líder técnico de guardia",
  "judge_model": "gemini-2.5-flash",
  "dataset_sha256": "<64 hex del contenido de triage_golden.json>",
  "ratings": 10,
  "agreements": 9
}
```

| Campo | Regla |
|---|---|
| `audited_at` | fecha ISO `YYYY-MM-DD` |
| `auditor_role` | texto no vacío; rol, nunca un nombre de persona |
| `judge_model` | igual al modelo resuelto por `resolve_judge_model()`, sin el prefijo `gemini:/` |
| `dataset_sha256` | SHA-256 en hexadecimal minúsculo de los bytes de `triage_golden.json` con los fines de línea normalizados a LF (`dataset_sha256()` de `evals/run_triage_eval.py`), para que `core.autocrlf` no invalide la auditoría |
| `ratings` | entero ≥ 10; calificaciones humanas de cualquiera de las dos corridas |
| `agreements` | entero entre 0 y `ratings`; coincidencias con el veredicto del juez |

## Cómo se audita

1. Corre la evaluación con juez.
2. Abre las trazas en MLflow o con `evals.inspect_eval --experiment
   incidentops-triage-evals`.
3. Elige al menos 10 calificaciones de `triage_rationale_quality` que incluyan casos de las
   dos corridas y de varias categorías.
4. Una persona decide `yes`/`no` sin mirar el veredicto del juez y luego cuenta las
   coincidencias.
5. Escribe el archivo, añade la fila correspondiente en §7 de la spec y haz commit de
   ambos en el mismo cambio.

La auditoría se repite al cambiar `GEMINI_JUDGE_MODEL`, las instrucciones del juez o el
dataset (el hash lo detecta), y en cada hito que use esta medida para decidir.

## Estados que publica el ejecutor

| Estado | Parámetro `judge_human_agreement` | Fila del resumen |
|---|---|---|
| `none` (falta el archivo) | `none` | «informativa: sin auditoría humana vigente» |
| `stale` (otro modelo u otro hash) | `none` | «informativa: sin auditoría humana vigente» |
| `invalid` (esquema roto) | `none` | igual, y stderr `aviso: auditoría del juez inválida (<campo>)` |
| `current` | `90.0` (porcentaje) | «acuerdo humano 90 % (2026-12-15)»; si es menor que 80 %, añade «bajo el umbral: recalibrar» |
