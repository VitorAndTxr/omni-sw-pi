# Template — `REPORT.md` (handoff to a third party)

Write `DIAG_PATH/REPORT.md` **only when the verdict is `HANDOFF`**. The reader did not
participate in the investigation: the document must be self-contained. Language follows the
recipient — default PT-BR.

Hard rules:

- No agency jargon; no reference to `agent_docs/` or internal artifact names (`DIAGNOSIS.md`, `DIAG_PATH`, `DIAG:*`, US-/AC-).
- Never use `arquivo:linha` as the ONLY evidence — always include the snippet or the data itself.
- The "O que NÃO estamos pedindo" section is REQUIRED.
- The questions/actions to the recipient are numbered.
- Never embed or request credentials: use `$TOKEN` / `<connection string>` placeholders and say where to obtain them.

---

# <Título curto do problema>

**Resumo:** <2–4 linhas: o que acontece, desde quando, quem é afetado>
**Impacto:** <o que está quebrado/inconsistente HOJE; magnitude se houver>
**Decisão necessária de:** <área/pessoa/fornecedor>

## O que observamos

<Comportamento observado, objetivo e datado. Dados e valores concretos, não adjetivos.>

## O que já foi verificado e descartado

<O que foi checado na leitura do código e o que já pode ser descartado — evita trabalho duplicado.>

## Evidência no código

```
<trecho literal>
```
(`caminho/relativo/arquivo.ext:linha`)

## O que precisamos de você

1. <Pergunta/ação> — por quê: <importância> — desbloqueia: <o que segue após a resposta>
2. <Pergunta/ação> — por quê: <importância> — desbloqueia: <o que segue após a resposta>

## O que NÃO estamos pedindo

<Escopo explícito do que está FORA do pedido — evita abertura de escopo.>

## Anexos

| Script | Como rodar | O que mostra |
|--------|------------|--------------|
| `check_<coisa>.py` | `python <caminho relativo à raiz do projeto>/check_<coisa>.py --param <valor>` | <qual hipótese o resultado esclarece> |

---

## Script rules (`DIAG_PATH/scripts/`)

- Name: `check_<coisa>.<ext>`.
- Header comment states: what it measures, its arguments, the expected output per hypothesis, and the full command to run it (relative to the project root).
- Strictly read-only against the outside world: `SELECT`/`GET`/listing only — never `UPDATE`/`DELETE`/`POST`/`PUT`.
- Never contain secrets — placeholders only (`$TOKEN`, `<connection string>`).
