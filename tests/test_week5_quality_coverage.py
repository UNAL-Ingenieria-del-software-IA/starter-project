"""Semana 5 — casos borde guiados por contrato (skill `qa-test-auditor`).

Cubre, sin red ni base de datos:

- `sla_calculator`: tiempo hábil (P2/P3, lun–vie 08:00–18:00, festivos colombianos) frente a
  calendario 24x7 (P0/P1); fronteras de incumplimiento (`>`) y de escalamiento (75 %, `>=`),
  y reconstrucción en el instante de referencia (Art. 1.8 enmendado).
- `triage_rules`: cada rama de `decide_severity`, `route_component`, `decide_action`,
  `group_key_for`/`group_key_for_impact` y la correlación de lote (duplicado exacto,
  recurrencia, relacionados, rendimiento compartido), con sus umbrales.
- `IncidentService`: `ValidationError`, `IncidentNotFoundError`, servicio sin generador de
  ids ni índice semántico, creación con duplicados y `search_similar_incidents`.

Cada aserción compara con el valor exacto del contrato; los únicos dobles son puertos
(repositorio, reloj, índice semántico, detector), nunca la lógica bajo prueba.

Nota: `RepositoryNotConfiguredError` no existe en `src/` ni en ninguna spec. Lo que el
contrato sí define para un servicio sin dependencia configurada es `RuntimeError` sin
generador de ids (spec 003) y `SemanticSearchDisabledError` sin índice (spec 007 FR-011);
eso es lo que se prueba aquí.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

import pytest

from src.adapters.outbound.clock import FixedClock
from src.application.ports import (
    DuplicateDetectionResult,
    IncidentIdConflictError,
    SemanticSearchDisabledError,
    SimilarIncidentMatch,
)
from src.application.services import (
    CreateIncidentInput,
    IncidentNotFoundError,
    IncidentService,
    ReportInput,
    ValidationError,
    parse_instant,
)
from src.domain.models import Incident, IncidentReport, SeverityLevel
from src.domain.sla_calculator import SLA_POLICY_TABLE, evaluate_sla_status, get_sla_rule_for_severity
from src.domain.triage_rules import (
    PERFORMANCE_GROUP_KEY,
    RuleBasedTriageClassifier,
    classify_incident,
    classify_incident_batch,
    extract_signals,
    group_key_for_impact,
    normalize_component,
)
from src.domain.working_time_calculator import BOGOTA_TZ, calculate_working_minutes
from tests.doubles import (
    CountingIncidentRepository,
    FailingSemanticSearch,
    InMemoryIncidentRepository,
    InMemorySemanticSearch,
    RecordingSemanticSearch,
    SequenceIdGenerator,
)

# Calendario de referencia (verificado con `colombian_holidays(2026)`):
# 2026-11-13 viernes · 2026-11-14/15 fin de semana · 2026-11-16 lunes FESTIVO ·
# 2026-11-17 martes hábil · 2026-12-07 lunes hábil · 2026-12-08 martes FESTIVO.


def _at(text: str) -> datetime:
    """Instante en hora de Bogotá a partir de `YYYY-MM-DD HH:MM[:SS]`."""
    return datetime.fromisoformat(text).replace(tzinfo=BOGOTA_TZ)


def _incident(
    severity: SeverityLevel,
    created_at: str,
    resolved_at: Optional[str] = None,
    *,
    incident_id: str = "INC-T1",
    status: str = "OPEN",
    duplicate_group_key: Optional[str] = None,
) -> Incident:
    return Incident(
        incident_id=incident_id,
        title="t",
        component="payment-gateway",
        severity=severity,
        status=status,  # type: ignore[arg-type]
        created_at=_at(created_at),
        resolved_at=_at(resolved_at) if resolved_at else None,
        duplicate_group_key=duplicate_group_key,
    )


# ======================================================================================
# 1. SLA: tiempo hábil frente a 24x7
# ======================================================================================


@pytest.mark.parametrize(
    ("severity", "allowed", "is_24x7"),
    [("P0", 60, True), ("P1", 240, True), ("P2", 480, False), ("P3", 1440, False)],
)
def test_tabla_sla_por_severidad(severity, allowed, is_24x7):
    rule = get_sla_rule_for_severity(severity)
    assert (rule.max_resolution_minutes, rule.operates_24x7, rule.escalation_threshold_ratio) == (
        allowed,
        is_24x7,
        0.75,
    )


@pytest.mark.parametrize("severity", ["P4", "p0", "", "CRITICAL"])
def test_severidad_fuera_de_la_tabla_se_rechaza(severity):
    with pytest.raises(ValueError, match="Severidad no válida"):
        get_sla_rule_for_severity(severity)
    assert severity not in SLA_POLICY_TABLE


def test_mismo_intervalo_cuenta_distinto_en_habil_y_en_24x7():
    """Viernes 17:00 → martes 09:00 cruzando fin de semana y el festivo del lunes 16."""
    created, reference = "2026-11-13 17:00", _at("2026-11-17 09:00")

    p2 = evaluate_sla_status(_incident("P2", created), reference)
    p1 = evaluate_sla_status(_incident("P1", created), reference)

    # Hábil: viernes 17–18 (60) + martes 08–09 (60). Sábado, domingo y festivo valen 0.
    assert (p2.elapsed_minutes, p2.remaining_minutes, p2.is_breached) == (120, 360, False)
    # 24x7: 3 días + 16 h = 88 h.
    assert (p1.elapsed_minutes, p1.remaining_minutes, p1.is_breached) == (5280, 240 - 5280, True)


def test_festivo_entre_semana_no_cuenta_en_habil_pero_si_en_24x7():
    created, reference = "2026-12-07 17:00", _at("2026-12-09 09:00")  # martes 8 es festivo

    assert evaluate_sla_status(_incident("P3", created), reference).elapsed_minutes == 120
    assert evaluate_sla_status(_incident("P0", created), reference).elapsed_minutes == 40 * 60


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        ("2026-11-17 07:00", "2026-11-17 08:30", 30),     # empieza antes de la jornada
        ("2026-11-17 17:30", "2026-11-17 19:00", 30),     # termina después de la jornada
        ("2026-11-17 18:30", "2026-11-18 07:59", 0),      # noche entera fuera de jornada
        ("2026-11-14 10:00", "2026-11-14 20:00", 0),      # sábado
        ("2026-11-16 09:00", "2026-11-16 17:00", 0),      # lunes festivo
        ("2026-11-17 08:00", "2026-11-17 18:00", 600),    # jornada completa
        ("2026-11-17 08:00", "2026-11-17 08:00:59", 0),   # menos de un minuto se trunca
        ("2026-11-17 10:00", "2026-11-17 10:00", 0),      # intervalo vacío
    ],
)
def test_minutos_habiles_en_los_bordes_de_la_jornada(start, end, expected):
    assert calculate_working_minutes(_at(start), _at(end)) == expected


def test_minutos_habiles_rechazan_intervalo_invertido():
    with pytest.raises(ValueError):
        calculate_working_minutes(_at("2026-11-17 10:00"), _at("2026-11-17 09:59"))


@pytest.mark.parametrize(
    ("severity", "created", "reference", "elapsed", "breached", "escalation"),
    [
        # P0 24x7: límite 60, escalamiento desde int(60 * 0.75) = 45.
        ("P0", "2026-11-14 23:00", "2026-11-14 23:44", 44, False, False),
        ("P0", "2026-11-14 23:00", "2026-11-14 23:45", 45, False, True),
        ("P0", "2026-11-14 23:00", "2026-11-15 00:00", 60, False, True),     # = límite: no incumple
        ("P0", "2026-11-14 23:00", "2026-11-15 00:00:59", 60, False, True),  # segundos se truncan
        ("P0", "2026-11-14 23:00", "2026-11-15 00:01", 61, True, False),     # incumplido no escala
        # P2 hábil: límite 480, escalamiento desde 360.
        ("P2", "2026-11-17 08:00", "2026-11-17 13:59", 359, False, False),
        ("P2", "2026-11-17 08:00", "2026-11-17 14:00", 360, False, True),
        ("P2", "2026-11-17 08:00", "2026-11-17 16:00", 480, False, True),
        ("P2", "2026-11-17 08:00", "2026-11-17 16:01", 481, True, False),
    ],
)
def test_fronteras_de_incumplimiento_y_escalamiento(severity, created, reference, elapsed, breached, escalation):
    result = evaluate_sla_status(_incident(severity, created), _at(reference))

    assert (result.elapsed_minutes, result.is_breached, result.requires_escalation) == (
        elapsed,
        breached,
        escalation,
    )
    assert result.remaining_minutes == SLA_POLICY_TABLE[severity].max_resolution_minutes - elapsed
    assert result.resolved_at_reference is False


def test_incidente_resuelto_antes_de_la_referencia_congela_el_tiempo_y_no_escala():
    # Resuelto a los 210 min (> 180 de escalamiento P1): resuelto no escala.
    incident = _incident("P1", "2026-11-17 08:00", "2026-11-17 11:30", status="RESOLVED")

    result = evaluate_sla_status(incident, _at("2026-11-18 20:00"))

    assert (result.elapsed_minutes, result.resolved_at_reference, result.requires_escalation) == (210, True, False)


def test_resolucion_exactamente_en_la_referencia_cuenta_como_resuelto():
    incident = _incident("P1", "2026-11-17 08:00", "2026-11-17 11:30", status="RESOLVED")

    result = evaluate_sla_status(incident, _at("2026-11-17 11:30"))

    assert (result.resolved_at_reference, result.requires_escalation) == (True, False)


def test_resolucion_posterior_a_la_referencia_se_reconstruye_como_abierto():
    incident = _incident("P1", "2026-11-17 08:00", "2026-11-17 21:00", status="RESOLVED")

    result = evaluate_sla_status(incident, _at("2026-11-17 11:30"))

    assert (result.elapsed_minutes, result.resolved_at_reference, result.requires_escalation) == (210, False, True)


def test_naive_y_aware_se_normalizan_a_bogota():
    """13:00Z = 08:00 Bogotá; la referencia naive se interpreta como hora de Bogotá."""
    incident = replace(
        _incident("P2", "2026-11-17 08:00"), created_at=datetime(2026, 11, 17, 13, 0, tzinfo=timezone.utc)
    )

    assert evaluate_sla_status(incident, datetime(2026, 11, 17, 9, 0)).elapsed_minutes == 60


def test_referencia_anterior_a_la_creacion_se_rechaza():
    with pytest.raises(ValueError, match="referencia"):
        evaluate_sla_status(_incident("P0", "2026-11-17 08:00"), _at("2026-11-17 07:59:59"))


def test_resolucion_anterior_a_la_creacion_se_rechaza():
    incident = _incident("P0", "2026-11-17 08:00", "2026-11-17 07:00", status="RESOLVED")

    with pytest.raises(ValueError, match="resolución"):
        evaluate_sla_status(incident, _at("2026-11-17 09:00"))


# ======================================================================================
# 2. Triage: todas las rutas del pipeline de reglas
# ======================================================================================


def _classify(text: str):
    return classify_incident(IncidentReport("R1", text))


@pytest.mark.parametrize(
    ("text", "severity", "component", "team", "action", "group_key"),
    [
        # P0 aislamiento multi-tenant: gana a cualquier otra señal.
        (
            "Desde mi usuario puedo ver las facturas de otra organizacion",
            "P0", "security-tenant-isolation", "Security-IAM", "contain_security_breach", None,
        ),
        # P0 caída global de servicio crítico.
        (
            "La pasarela de pagos cayó: ningún comercio puede cobrar",
            "P0", "payment-gateway", "Backend-Core", "escalate_24x7", "payment-availability",
        ),
        # P1 saturación compartida con porcentaje (>= 90 %).
        (
            "El pool de conexiones de postgres está al 95 % de uso",
            "P1", "database-cluster", "Data-DBA", "mitigate_capacity_risk", PERFORMANCE_GROUP_KEY,
        ),
        # P1 saturación por timeouts sin porcentaje.
        (
            "Timeouts constantes en el cluster de base de datos",
            "P1", "database-cluster", "Data-DBA", "mitigate_capacity_risk", PERFORMANCE_GROUP_KEY,
        ),
        # P1 caída global de un servicio no crítico y sin componente: sin clave.
        (
            "El portal de reportes está caído para todos los clientes",
            "P1", "unclassified", "Backend-Core", "mitigate_capacity_risk", None,
        ),
        # P2 bloqueo de un único usuario.
        (
            "Mi cuenta está bloqueada, no puedo ingresar",
            "P2", "auth-identity", "Security-IAM", "restore_account", None,
        ),
        # P2 latencia interactiva por encima del umbral.
        (
            "La consulta de facturas tarda 5 segundos",
            "P2", "application-performance", "Backend-Core", "optimize_query_performance", None,
        ),
        # P2 falla sin alcance global sobre componente crítico: conserva la clave.
        (
            "La pasarela devuelve 502 a un comercio",
            "P2", "payment-gateway", "Backend-Core", "manual_review", "payment-availability",
        ),
        # P2 falla sin componente: sin clave.
        (
            "El servicio de notificaciones devuelve error 503",
            "P2", "unclassified", "Backend-Core", "manual_review", None,
        ),
        # P3 batch lento que completa.
        (
            "La exportación del lote tarda 40 segundos pero al final sí descarga",
            "P3", "reporting-export", "Backend-Core", "optimize_export_performance", None,
        ),
        # P2 batch lento que NO completa: la excepción del batch no aplica.
        (
            "La exportación del lote tarda 40 segundos y luego falla",
            "P2", "reporting-export", "Backend-Core", "optimize_export_performance", None,
        ),
        # Componente de identidad sin bloqueo: no se restaura la cuenta.
        (
            "Quiero cambiar la contraseña de mi perfil",
            "P3", "auth-identity", "Security-IAM", "manual_review", None,
        ),
        # P3 mantenimiento preventivo.
        (
            "El certificado TLS expira en 10 días",
            "P3", "infrastructure-tls", "Platform-SRE", "schedule_certificate_rotation", None,
        ),
        # P3 entorno no productivo saturado: no sube a P1.
        (
            "El nodo de staging está al 99 % de CPU",
            "P3", "unclassified", "Backend-Core", "manual_review", None,
        ),
        # P3 cosmético.
        (
            "Sería excelente cambiar el color del botón",
            "P3", "frontend-ui", "Backend-Core", "register_enhancement", None,
        ),
        # P3 sin señales.
        (
            "Hola, tengo una pregunta general sobre la plataforma",
            "P3", "unclassified", "Backend-Core", "manual_review", None,
        ),
    ],
)
def test_cada_rama_de_severidad_enrutamiento_y_accion(text, severity, component, team, action, group_key):
    result = _classify(text)

    assert (
        result.severity,
        result.component,
        result.recommended_team,
        result.action,
        result.duplicate_group_key,
        result.duplicate_type,
        result.merge,
        result.strategy,
    ) == (severity, component, team, action, group_key, "none", False, "heuristic")


@pytest.mark.parametrize(
    ("text", "provisional"),
    [
        ("La consulta de facturas tarda 5 segundos", True),
        ("La pasarela devuelve 502 a un comercio", True),
        ("Hola, tengo una pregunta general sobre la plataforma", True),
        ("La pasarela de pagos cayó: ningún comercio puede cobrar", False),
        ("Sería excelente cambiar el color del botón", False),
    ],
)
def test_marca_provisional_en_la_justificacion(text, provisional):
    result = _classify(text)

    assert result.rationale.startswith(f"{result.severity} provisional:") is provisional
    assert any(f"Severidad: {result.severity} provisional" in step for step in result.analysis) is provisional


@pytest.mark.parametrize(
    ("pct", "severity"),
    [("89,9", "P3"), ("90", "P1"), ("90,0", "P1")],
)
def test_umbral_de_saturacion_en_90_por_ciento(pct, severity):
    assert _classify(f"El pool de conexiones de postgres está al {pct} %").severity == severity


@pytest.mark.parametrize(
    ("text", "severity", "seconds"),
    [
        ("La consulta de facturas tarda 3 segundos", "P3", 3.0),         # = umbral: no lo supera
        ("La consulta de facturas tarda 3,5 segundos", "P2", 3.5),
        ("La consulta de facturas tarda más de 3 segundos", "P2", 3.0),  # «más de» lo supera
        ("La consulta de facturas tarda más de 2 segundos", "P3", 2.0),
    ],
)
def test_umbral_de_latencia_interactiva_en_3_segundos(text, severity, seconds):
    assert extract_signals(text).latency_seconds == seconds
    assert _classify(text).severity == severity


def test_bloqueo_sin_alcance_individual_no_es_p2():
    result = _classify("No puedo ingresar al sistema")

    assert (result.severity, result.component, result.action) == ("P3", "auth-identity", "restore_account")


def test_palabras_de_urgencia_no_cambian_la_clasificacion():
    calm = _classify("Sería excelente cambiar el color del botón")
    urgent = _classify("URGENTE: sería excelente cambiar el color del botón hoy, ASAP")

    assert (urgent.severity, urgent.component, urgent.action) == (calm.severity, calm.component, calm.action)
    assert extract_signals("URGENTE: sería excelente cambiar el color del botón hoy, ASAP").lexical_traps == (
        "urgente",
        "hoy",
        "ASAP",
    )
    assert any(step.startswith("4. Nota léxica:") for step in urgent.analysis)
    assert not any("Nota léxica" in step for step in calm.analysis)


def test_hoy_mismo_no_se_cuenta_tambien_como_hoy():
    assert extract_signals("Necesitamos el botón azul hoy mismo").lexical_traps == ("hoy mismo",)


def test_alias_de_componente_en_texto_y_en_filtro():
    result = _classify("payments-gateway devuelve 502 a un comercio")

    assert (result.component, result.duplicate_group_key) == ("payment-gateway", "payment-availability")
    assert normalize_component("  Payments-Gateway ") == "payment-gateway"
    assert normalize_component(" Database-Cluster ") == "database-cluster"


@pytest.mark.parametrize(
    ("component", "impact", "expected"),
    [
        ("payment-gateway", "availability", "payment-availability"),
        ("database-cluster", "availability", "database-availability"),
        ("unclassified", "availability", None),
        ("unclassified", "shared_performance", PERFORMANCE_GROUP_KEY),
        ("payment-gateway", "none", None),
    ],
)
def test_clave_de_grupo_por_tipo_de_impacto(component, impact, expected):
    assert group_key_for_impact(component, impact) == expected


def test_clasificador_de_reglas_es_igual_a_classify_incident():
    report = IncidentReport("R9", "La pasarela de pagos cayó: ningún comercio puede cobrar")

    assert RuleBasedTriageClassifier().classify_incident(report) == classify_incident(report)


# -- Correlación de lote ---------------------------------------------------------------

_OUTAGE = "La pasarela de pagos cayó: ningún comercio puede cobrar"


def _batch(*items: Tuple[str, str, Optional[str]]):
    return classify_incident_batch([IncidentReport(rid, text, _at(ts) if ts else None) for rid, text, ts in items])


def test_duplicado_exacto_fusiona_todos_menos_el_mas_antiguo_aunque_lleguen_desordenados():
    results = _batch(
        ("R1", _OUTAGE, "2026-11-17 10:10"),
        ("R2", _OUTAGE, "2026-11-17 10:00"),
    )

    assert [(r.duplicate_type, r.merge, r.duplicate_group_key) for r in results] == [
        ("exact_duplicate", True, "payment-availability"),
        ("exact_duplicate", False, "payment-availability"),
    ]


@pytest.mark.parametrize(("gap", "expected"), [(30, "exact_duplicate"), (31, "recurrence")])
def test_ventana_de_fusion_de_30_minutos(gap, expected):
    later = (_at("2026-11-17 10:00") + timedelta(minutes=gap)).strftime("%Y-%m-%d %H:%M")
    results = _batch(("R1", _OUTAGE, "2026-11-17 10:00"), ("R2", _OUTAGE, later))

    assert [r.duplicate_type for r in results] == [expected, expected]
    assert [r.merge for r in results] == [False, expected == "exact_duplicate"]


def test_marca_de_recurrencia_impide_fusionar_dentro_de_la_ventana():
    results = _batch(
        ("R1", _OUTAGE, "2026-11-17 10:00"),
        ("R2", "Otra vez la pasarela de pagos cayó: ningún comercio puede cobrar", "2026-11-17 10:05"),
    )

    assert [(r.duplicate_type, r.merge) for r in results] == [("recurrence", False), ("recurrence", False)]


def test_sin_marcas_de_tiempo_solo_se_relacionan():
    results = _batch(("R1", _OUTAGE, None), ("R2", _OUTAGE, "2026-11-17 10:00"))

    assert [(r.duplicate_type, r.merge, r.duplicate_group_key) for r in results] == [
        ("related_incidents", False, "payment-availability"),
        ("related_incidents", False, "payment-availability"),
    ]


def test_una_sola_caida_en_el_lote_no_se_agrupa():
    (result,) = _batch(("R1", _OUTAGE, "2026-11-17 10:00"))

    assert (result.duplicate_type, result.duplicate_group_key) == ("none", None)


def test_caidas_de_componentes_distintos_no_se_agrupan():
    results = _batch(
        ("R1", _OUTAGE, "2026-11-17 10:00"),
        ("R2", "La base de datos postgres cayó para todos los clientes", "2026-11-17 10:01"),
    )

    assert [(r.component, r.duplicate_type) for r in results] == [
        ("payment-gateway", "none"),
        ("database-cluster", "none"),
    ]


_PERF_A = "La consulta de clientes tarda 8 segundos con 15.000 registros"
_PERF_B = "El listado de pedidos tarda 6 segundos con 12000 registros"
_DB_PRESSURE = "El pool de conexiones de postgres está al 95 %"


def test_rendimiento_compartido_relaciona_firma_de_volumen_y_presion_en_bd():
    results = _batch(("R1", _PERF_A, None), ("R2", _PERF_B, None), ("R3", _DB_PRESSURE, None))

    assert [(r.duplicate_type, r.duplicate_group_key, r.merge, r.action) for r in results] == [
        ("related_incidents", PERFORMANCE_GROUP_KEY, False, "investigate_shared_root_cause"),
        ("related_incidents", PERFORMANCE_GROUP_KEY, False, "investigate_shared_root_cause"),
        ("related_incidents", PERFORMANCE_GROUP_KEY, False, "mitigate_capacity_risk"),
    ]
    # La presión en BD conserva su severidad independiente.
    assert [r.severity for r in results] == ["P2", "P2", "P1"]


@pytest.mark.parametrize(
    ("volume", "expected"),
    [("9.999", ("none", None)), ("10.000", ("related_incidents", PERFORMANCE_GROUP_KEY))],
)
def test_umbral_de_volumen_en_10000_registros(volume, expected):
    results = _batch(
        ("R1", f"La consulta de clientes tarda 8 segundos con {volume} registros", None),
        ("R2", _PERF_B, None),
    )

    assert (results[0].duplicate_type, results[0].duplicate_group_key) == expected


def test_un_solo_reporte_con_firma_de_volumen_tiene_clave_pero_no_correlacion():
    assert _classify(_PERF_A).duplicate_group_key == PERFORMANCE_GROUP_KEY
    (batch_result,) = _batch(("R1", _PERF_A, None))
    assert (batch_result.duplicate_type, batch_result.duplicate_group_key) == ("none", None)


# ======================================================================================
# 3. IncidentService: validaciones y errores de contrato
# ======================================================================================

_NOW = _at("2026-11-17 10:00")


def _service(
    repository=None,
    *,
    ids: Tuple[str, ...] = ("INC-GEN1", "INC-GEN2", "INC-GEN3"),
    with_generator: bool = True,
    semantic_store=None,
    duplicate_detector=None,
) -> IncidentService:
    return IncidentService(
        FixedClock(_NOW),
        repository if repository is not None else InMemoryIncidentRepository(),
        SequenceIdGenerator(ids) if with_generator else None,
        duplicate_detector,
        semantic_store=semantic_store,
    )


def _request(**overrides) -> CreateIncidentInput:
    fields = {"title": "Caída de pagos", "raw_text": _OUTAGE}
    fields.update(overrides)
    return CreateIncidentInput(**fields)


def _assert_validation(exc_info, code: str, field: str) -> None:
    assert (exc_info.value.code, exc_info.value.field) == (code, field)


def test_triaje_rechaza_lote_vacio():
    with pytest.raises(ValidationError) as exc_info:
        _service().triage_incident([])
    _assert_validation(exc_info, "invalid_payload", "reports")


@pytest.mark.parametrize("blank", ["", "   ", "\n\t"])
def test_triaje_senala_el_indice_del_reporte_en_blanco(blank):
    with pytest.raises(ValidationError) as exc_info:
        _service().triage_incident([ReportInput(_OUTAGE), ReportInput(blank)])
    _assert_validation(exc_info, "invalid_payload", "reports[1].raw_text")


def test_triaje_sin_created_at_usa_el_reloj_y_rotulos_posicionales():
    results = _service().triage_incident([ReportInput(_OUTAGE), ReportInput(_OUTAGE)])

    # Mismo instante del reloj → dentro de la ventana → duplicado exacto (spec 001 §1.1).
    assert [(r.incident_id, r.duplicate_type, r.merge) for r in results] == [
        ("R1", "exact_duplicate", False),
        ("R2", "exact_duplicate", True),
    ]


@pytest.mark.parametrize("blank", ["", "   "])
def test_resumen_rechaza_filtro_de_componente_en_blanco(blank):
    with pytest.raises(ValidationError) as exc_info:
        _service().get_active_incidents_summary(component_filter=blank)
    _assert_validation(exc_info, "invalid_payload", "component")


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"title": ""}, "title"),
        ({"title": "   "}, "title"),
        ({"title": "x" * 201}, "title"),
        ({"raw_text": " \n "}, "raw_text"),
        ({"raw_text": "x" * 5_001}, "raw_text"),
        ({"incident_id": "INC-"}, "incident_id"),
        ({"incident_id": "inc-1"}, "incident_id"),
        ({"incident_id": "INC-A_B"}, "incident_id"),
        ({"incident_id": "INC-" + "A" * 33}, "incident_id"),
        ({"status": "CLOSED"}, "status"),
        ({"status": "open"}, "status"),
        ({"status": "RESOLVED"}, "resolved_at"),
        ({"status": "OPEN", "resolved_at": _NOW}, "resolved_at"),
        (
            {"status": "RESOLVED", "created_at": _NOW, "resolved_at": _NOW - timedelta(seconds=1)},
            "resolved_at",
        ),
    ],
)
def test_creacion_invalida_no_toca_el_almacen(overrides, field):
    repository = CountingIncidentRepository()

    with pytest.raises(ValidationError) as exc_info:
        _service(repository).create_incident(_request(**overrides))

    _assert_validation(exc_info, "invalid_payload", field)
    assert repository.total_calls == 0
    assert repository.get_incident("INC-GEN1") is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"title": "x" * 200},
        {"raw_text": ("La pasarela de pagos cayó. " * 200)[:5_000]},
        {"incident_id": "INC-" + "A" * 32},
        {"incident_id": "  INC-7  "},
        {"status": "RESOLVED", "created_at": _NOW, "resolved_at": _NOW},
    ],
)
def test_creacion_en_el_limite_valido_se_acepta(overrides):
    creation = _service().create_incident(_request(**overrides))

    expected_id = overrides.get("incident_id", "INC-GEN1").strip()
    assert creation.incident.incident_id == expected_id
    assert creation.incident.status == overrides.get("status", "OPEN")


def test_creacion_sin_created_at_toma_el_reloj_truncado_a_segundos():
    service = IncidentService(
        FixedClock(_NOW.replace(microsecond=987654)), InMemoryIncidentRepository(), SequenceIdGenerator(["INC-1"])
    )

    assert service.create_incident(_request()).incident.created_at == _NOW


def test_sla_de_incidente_inexistente():
    with pytest.raises(IncidentNotFoundError) as exc_info:
        _service().evaluate_incident_sla("INC-NOPE")

    assert exc_info.value.incident_id == "INC-NOPE"
    assert "INC-NOPE" in str(exc_info.value)


def test_sla_con_referencia_anterior_a_la_creacion():
    repository = InMemoryIncidentRepository([_incident("P2", "2026-11-17 09:00", incident_id="INC-A")])

    with pytest.raises(ValidationError) as exc_info:
        _service(repository).evaluate_incident_sla("INC-A", _at("2026-11-17 08:59:59"))

    _assert_validation(exc_info, "reference_before_creation", "reference_time")


def test_sla_en_el_instante_de_creacion_y_con_reloj_por_defecto():
    repository = InMemoryIncidentRepository([_incident("P2", "2026-11-17 09:00", incident_id="INC-A")])
    service = _service(repository)

    at_creation = service.evaluate_incident_sla("INC-A", _at("2026-11-17 09:00:00.900"))
    with_clock = service.evaluate_incident_sla("INC-A")

    assert (at_creation.reference_time, at_creation.evaluation.elapsed_minutes) == (_at("2026-11-17 09:00"), 0)
    assert (with_clock.reference_time, with_clock.evaluation.elapsed_minutes) == (_NOW, 60)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("2026-11-17T13:00:00Z", datetime(2026, 11, 17, 13, 0, tzinfo=timezone.utc)),
        (" 2026-11-17T08:00:00 ", datetime(2026, 11, 17, 8, 0)),
    ],
)
def test_parse_instant_valido(value, expected):
    assert parse_instant(value, "created_at") == expected


@pytest.mark.parametrize("value", ["", "ayer", "2026-13-01T00:00:00", "17/11/2026"])
def test_parse_instant_invalido_nombra_el_campo(value):
    with pytest.raises(ValidationError) as exc_info:
        parse_instant(value, "created_at")
    _assert_validation(exc_info, "invalid_timestamp", "created_at")


# -- Dependencias no configuradas (equivalente real de `RepositoryNotConfiguredError`) --


def test_creacion_sin_generador_de_ids_falla_sin_escribir():
    repository = CountingIncidentRepository()

    with pytest.raises(RuntimeError, match="generador de identificadores"):
        _service(repository, with_generator=False).create_incident(_request())

    assert repository.calls.get("add_incident", 0) == 0


def test_creacion_sin_generador_con_id_del_cliente_funciona():
    creation = _service(with_generator=False).create_incident(_request(incident_id="INC-CLIENTE"))

    assert creation.incident.incident_id == "INC-CLIENTE"


def test_id_generado_en_conflicto_se_reintenta_hasta_cinco_veces():
    taken = [_incident("P0", "2026-11-17 08:00", incident_id=f"INC-T{i}") for i in range(4)]
    service = _service(InMemoryIncidentRepository(taken), ids=("INC-T0", "INC-T1", "INC-T2", "INC-T3", "INC-FREE"))

    assert service.create_incident(_request()).incident.incident_id == "INC-FREE"


def test_cinco_conflictos_de_id_generado_agotan_los_reintentos():
    taken = [_incident("P0", "2026-11-17 08:00", incident_id=f"INC-T{i}") for i in range(5)]
    service = _service(
        InMemoryIncidentRepository(taken), ids=("INC-T0", "INC-T1", "INC-T2", "INC-T3", "INC-T4", "INC-FREE")
    )

    with pytest.raises(RuntimeError, match="identificador libre"):
        service.create_incident(_request())


def test_conflicto_con_id_del_cliente_se_propaga_sin_reintentar():
    repository = InMemoryIncidentRepository([_incident("P0", "2026-11-17 08:00", incident_id="INC-X")])

    with pytest.raises(IncidentIdConflictError):
        _service(repository).create_incident(_request(incident_id="INC-X"))

    assert repository.get_incident("INC-GEN1") is None


# ======================================================================================
# 4. Creación con duplicados
# ======================================================================================


def test_segunda_caida_abierta_es_duplicado_de_la_primera_y_la_primera_no_de_si_misma():
    service = _service()

    first = service.create_incident(_request())
    second = service.create_incident(_request())

    assert (first.incident.incident_id, first.is_duplicate, first.duplicate_of) == ("INC-GEN1", False, ())
    assert (second.incident.incident_id, second.is_duplicate, second.duplicate_of) == (
        "INC-GEN2",
        True,
        ("INC-GEN1",),
    )
    assert (second.semantic_search, second.possible_duplicates) == ("disabled", ())


def test_duplicados_abiertos_se_listan_por_antiguedad_y_excluyen_resueltos_y_otras_claves():
    repository = InMemoryIncidentRepository(
        [
            _incident("P0", "2026-11-17 09:00", incident_id="INC-NEW", duplicate_group_key="payment-availability"),
            _incident("P0", "2026-11-17 08:00", incident_id="INC-OLD", duplicate_group_key="payment-availability",
                      status="IN_PROGRESS"),
            _incident("P0", "2026-11-17 07:00", "2026-11-17 07:30", incident_id="INC-DONE",
                      status="RESOLVED", duplicate_group_key="payment-availability"),
            _incident("P0", "2026-11-17 06:00", incident_id="INC-DB", duplicate_group_key="database-availability"),
        ]
    )

    creation = _service(repository).create_incident(_request())

    assert creation.duplicate_of == ("INC-OLD", "INC-NEW")


def test_reporte_sin_clave_de_grupo_nunca_busca_duplicados():
    repository = CountingIncidentRepository()

    creation = _service(repository).create_incident(
        _request(title="Botón", raw_text="Sería excelente cambiar el color del botón")
    )

    assert (creation.incident.duplicate_group_key, creation.duplicate_of) == (None, ())
    assert repository.calls == {"add_incident": 1}


class _StubDetector:
    """Doble de `DuplicateDetectorPort` que registra la llamada y devuelve un resultado fijo."""

    def __init__(self, result_factory) -> None:
        self._factory = result_factory
        self.calls: List[tuple] = []

    def detect_open_duplicates(self, incident_id, title, raw_text, duplicate_group_key):
        self.calls.append((incident_id, title, raw_text, duplicate_group_key))
        return self._factory(incident_id)


def test_con_detector_el_resultado_sale_del_detector_y_no_del_repositorio():
    match = SimilarIncidentMatch("INC-S", "Pagos lentos", "payment-gateway", "OPEN", 0.8123)
    detector = _StubDetector(
        lambda incident_id: DuplicateDetectionResult(incident_id, ("INC-K",), (match,), "available")
    )
    repository = CountingIncidentRepository()

    creation = _service(repository, duplicate_detector=detector).create_incident(_request())

    assert detector.calls == [("INC-GEN1", "Caída de pagos", _OUTAGE, "payment-availability")]
    assert (creation.duplicate_of, creation.possible_duplicates, creation.semantic_search) == (
        ("INC-K",),
        (match,),
        "available",
    )
    assert "find_open_duplicates" not in repository.calls


class _RecordingIndex(RecordingSemanticSearch):
    """Doble del índice que además guarda los argumentos de `index_incident`."""

    def __init__(self) -> None:
        super().__init__()
        self.indexed: List[tuple] = []

    def index_incident(self, incident_id, title, raw_text, component, status) -> None:
        super().index_incident(incident_id, title, raw_text, component, status)
        self.indexed.append((incident_id, title, raw_text, component, status))


def test_indice_semantico_recibe_el_incidente_guardado():
    store = _RecordingIndex()

    _service(semantic_store=store).create_incident(_request(status="IN_PROGRESS"))

    # Id generado, componente del triaje y estado pedido; el texto completo, no el título solo.
    assert store.indexed == [("INC-GEN1", "Caída de pagos", _OUTAGE, "payment-gateway", "IN_PROGRESS")]


def test_fallo_al_indexar_no_aborta_la_creacion_ni_filtra_el_texto(caplog):
    repository = InMemoryIncidentRepository()
    secret = "texto confidencial del incidente"

    with caplog.at_level(logging.WARNING, logger="incidentops.semantic"):
        creation = _service(
            repository, semantic_store=FailingSemanticSearch("index", message=secret)
        ).create_incident(_request(raw_text=f"La pasarela de pagos cayó. {secret}"))

    assert repository.get_incident("INC-GEN1") == creation.incident
    assert [r.getMessage() for r in caplog.records] == [
        "No se pudo indexar el incidente: incident_id=INC-GEN1 error=SemanticSearchUnavailableError"
    ]
    assert secret not in caplog.text


# ======================================================================================
# 5. search_similar_incidents
# ======================================================================================


@pytest.mark.parametrize("query", ["", "   ", None, 42])
def test_busqueda_rechaza_consulta_vacia_o_no_textual(query):
    store = RecordingSemanticSearch()

    with pytest.raises(ValidationError) as exc_info:
        _service(semantic_store=store).search_similar_incidents(query)  # type: ignore[arg-type]

    _assert_validation(exc_info, "invalid_payload", "query")
    assert store.search_calls == 0


@pytest.mark.parametrize("limit", [0, -1, 51, True, False, 5.0, "5"])
def test_busqueda_rechaza_limite_fuera_de_rango_o_no_entero(limit):
    store = RecordingSemanticSearch()

    with pytest.raises(ValidationError) as exc_info:
        _service(semantic_store=store).search_similar_incidents("pagos", limit=limit)  # type: ignore[arg-type]

    _assert_validation(exc_info, "invalid_payload", "limit")
    assert store.search_calls == 0


@pytest.mark.parametrize("limit", [1, 50])
def test_busqueda_acepta_los_limites_extremos(limit):
    store = RecordingSemanticSearch()

    result = _service(semantic_store=store).search_similar_incidents("pagos", limit=limit)

    assert result.limit == limit
    assert store.search_args == [
        {
            "query_text": "pagos",
            "limit": limit,
            "only_open": True,
            "exclude_incident_id": None,
            # Literal de spec 007 FR-011, no la constante del código bajo prueba.
            "min_similarity": 0.50,
        }
    ]


def test_busqueda_sin_indice_esta_deshabilitada_pero_valida_primero():
    service = _service()

    with pytest.raises(SemanticSearchDisabledError):
        service.search_similar_incidents("pagos")
    with pytest.raises(ValidationError):
        service.search_similar_incidents("   ")


def test_busqueda_normaliza_only_open_a_bool_y_devuelve_tupla():
    match = SimilarIncidentMatch("INC-1", "Pagos", "payment-gateway", "RESOLVED", 0.9, "snip")
    store = RecordingSemanticSearch([match])

    result = _service(semantic_store=store).search_similar_incidents("pagos", only_open=0)  # type: ignore[arg-type]

    assert (result.only_open, result.matches) == (False, (match,))
    assert store.search_args[0]["only_open"] is False


def test_busqueda_de_extremo_a_extremo_respeta_only_open():
    store = InMemorySemanticSearch()
    service = _service(semantic_store=store, ids=("INC-A", "INC-B"))
    service.create_incident(_request())
    service.create_incident(
        _request(
            status="RESOLVED",
            created_at=_NOW - timedelta(hours=2),
            resolved_at=_NOW - timedelta(hours=1),
        )
    )

    open_only = service.search_similar_incidents(_OUTAGE)
    everything = service.search_similar_incidents(_OUTAGE, only_open=False)

    assert [m.incident_id for m in open_only.matches] == ["INC-A"]
    assert sorted(m.incident_id for m in everything.matches) == ["INC-A", "INC-B"]
    assert all(m.similarity_score >= 0.50 for m in everything.matches)
