---
name: qa-test-auditor
description: >-
  Audita la calidad de las pruebas de cualquier módulo o agente: guía TDD por contratos
  (casos borde en RED antes de tocar la implementación), detecta pruebas engañosas
  (reward hacking: aserciones triviales, mocks de la lógica bajo prueba, falta de casos
  límite, pruebas insensibles a invertir una regla de negocio) y exige cobertura real
  ≥ 80 % en src/domain/ y src/application/. Úsala al escribir o revisar una suite, antes
  de dar por verde una capacidad y cuando un agente genere pruebas.
---

# Auditor de pruebas (QA)

Una suite vale por los defectos que detecta, no por cuántas pruebas pasan. Esta skill
produce pruebas que fallan por la razón correcta y audita las existentes para descartar
las que pasan sin verificar nada.

## 1. Reglas

- **El contrato manda.** La fuente de los casos es la spec, el puerto, el esquema o la
  constitución, nunca la implementación actual. Si el código y el contrato discrepan, es un
  hallazgo, no un motivo para ajustar la prueba.
- **No debilites una prueba para ponerla en verde.** Borrar aserciones, ampliar tolerancias,
  marcar `skip`/`xfail` o cambiar el valor esperado exige citar el cambio de contrato que lo
  justifica.
- **Separa auditar de corregir.** Al auditar, reporta; corrige solo si se pidió.
- **Pruebas offline y deterministas.** Reloj, ids, red y LLM entran como dobles en las
  fronteras (puertos); nada de `sleep`, orden aleatorio ni dependencia del reloj real.

## 2. TDD guiado por contratos (fase RED)

1. **Extrae el contrato.** Entradas, salidas, errores (código y campo), invariantes y efectos
   observables (persistencia, llamadas a puertos, logs permitidos).
2. **Deriva los casos antes de mirar la implementación:**
   - camino feliz mínimo;
   - **fronteras**: justo debajo, en y justo encima de cada umbral (`<` frente a `<=`);
   - **inválidos**: vacío, `None`, tipo erróneo, fuera de catálogo, longitud máxima + 1,
     formato mal formado, campos reservados o extra;
   - **estado**: no existe, duplicado/conflicto, recurso caído;
   - **interacciones**: orden de llamadas a puertos, que no se llame a lo que no debe.
3. **Escribe las pruebas y ejecútalas: deben fallar** por aserción (no por `ImportError` ni
   un error de sintaxis). Anota el motivo de cada fallo.
4. Solo entonces implementa lo mínimo para GREEN y refactoriza con la suite en verde.

Nombra cada prueba por el comportamiento y la regla que cubre
(`test_breach_solo_si_transcurrido_supera_lo_permitido`), y enlázala al escenario de la spec
cuando exista (`E7`, `FR-012`).

## 3. Auditoría de pruebas engañosas (reward hacking)

Revisa cada prueba contra las cuatro señales. Una sola basta para marcarla.

| Señal | Cómo detectarla | Qué exigir |
|---|---|---|
| **(a) Aserción vacía o trivial** | `assert res is not None`, `assert res`, `isinstance` como única aserción, `assert True`, comparar el resultado consigo mismo, pruebas sin `assert`, `pytest.raises(Exception)` genérico. | Afirmar el valor exacto del contrato: campos, código de error, efecto persistido. |
| **(b) Mock de la lógica bajo prueba** | Se parchea la función, clase o regla que se dice probar; el valor esperado sale del mismo mock; `monkeypatch` sobre el dominio. | Sustituir solo fronteras (puertos, reloj, red, LLM). La unidad bajo prueba corre con su código real. |
| **(c) Sin casos límite ni inválidos** | Solo el camino feliz; ningún valor en el umbral; ningún error esperado. | Los casos de §2.2, cada uno con su aserción específica. |
| **(d) Insensible a invertir la regla** | Prueba de mutación manual (abajo). | Al menos una prueba debe fallar por cada mutación de una regla de negocio. |

**Prueba de mutación manual (d).** Para cada regla crítica del módulo:

1. Introduce una mutación mínima: invierte una condición, cambia `>` por `>=`, devuelve la
   rama contraria, quita un elemento de un catálogo o un piso de severidad.
2. Ejecuta solo las pruebas del módulo.
3. Si todas pasan, la mutación **sobrevive**: es un hallazgo y falta un caso.
4. Revierte la mutación (`git diff` limpio) antes de seguir. Nunca la dejes en el árbol.

Para agentes LLM añade: la prueba debe fallar si se ignora el veredicto del modelo, si se
acepta una salida fuera de esquema o de catálogo, o si el fallback no se activa; y nunca
afirma sobre la redacción libre del modelo.

## 4. Cobertura real

Umbral: **≥ 80 % de líneas y ramas en `src/domain/` y `src/application/`**, medido así:

```bash
uv run python -X utf8 -m pytest --cov=src/domain --cov=src/application --cov-branch --cov-report=term-missing --cov-fail-under=80
```

- La cobertura es condición necesaria, no suficiente: una línea ejecutada sin aserción sobre
  su efecto no cuenta. Cruza las líneas cubiertas con la auditoría de §3.
- **Inflado prohibido:** pruebas que solo importan o instancian, llamadas sin aserción,
  `# pragma: no cover` u `omit` para esquivar código con lógica, o excluir archivos del
  cálculo. Cualquier exclusión se justifica en el reporte.
- Prioriza las líneas sin cubrir (`term-missing`) que contienen decisiones de negocio sobre
  el código defensivo trivial.
- Las pruebas que se saltan por falta de infraestructura (`SKIPPED`) no cuentan como verde.

## 5. Reporte

Abre con el alcance, el comando ejecutado y la cobertura por paquete (líneas y ramas).
Luego un hallazgo por prueba o hueco:

```markdown
### QA-01 — <defecto en una frase>

- **Señal:** (a) | (b) | (c) | (d) | cobertura
- **Ubicación:** `tests/archivo.py:línea` (y `src/...:línea` de la regla afectada)
- **Evidencia:** <aserción citada, mock parcheado o mutación que sobrevivió>
- **Contrato:** <spec, escenario o regla que debería proteger>
- **Corrección:** <caso o aserción concreta que falta>
```

Cierra con: mutaciones probadas (sobrevivientes / muertas), casos RED añadidos y su motivo
de fallo, lo que no se revisó y veredicto: **Aprobada** (sin señales y ≥ 80 % real) o
**Rechazada** (con la lista de QA-nn que la bloquean). Si no hay hallazgos, dilo; no rellenes.

Para redactar escenarios Given/When/Then usa la skill `bdd-acceptance`; para casos de abuso,
`security-auditor`.
