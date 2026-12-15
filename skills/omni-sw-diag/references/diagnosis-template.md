# Template — `DIAGNOSIS.md`

Write `DIAG_PATH/DIAGNOSIS.md` following this structure **literally**: same frontmatter keys,
same section order. ✱ = mandatory section. Language: PT-BR (accompany the language of the
user's symptom). Replace every `<placeholder>`; remove nothing.

Hard rules: an affirmation without `arquivo:linha` does not enter the document; a hypothesis
without evidence does not enter §3 (it goes to §6); hypotheses discarded by evidence stay in
§3 with low confidence; `FIX_LOCAL` requires H1 with direct evidence and `confidence != low`;
no diary, no reasoning narrative.

---

```
---
diag_id: <slug>-<YYYY_MM_DD_HH_MM>
date: <YYYY-MM-DD>
symptom: "<frase do usuário, verbatim>"
verdict: FIX_LOCAL | NEW_STORY | HANDOFF | NEEDS_INFO
confidence: high | medium | low
scope: [ <repo/pasta> ]
---
```

# Diagnóstico: <título curto do sintoma>

## 1. Sintoma ✱

**Relato do usuário:** <texto original, verbatim>

**Reformulação técnica:**
- Esperado: <o que deveria acontecer>
- Observado: <o que acontece de fato>
- Frequência/condições: <sempre? intermitente? desde quando?>

**Premissas não verificadas:** `ASSUMPTION: <...>` — ou "nenhuma".

## 2. Fluxo do dado ✱

Ciclo de vida do dado afetado: **Produção → Transformação → Persistência/Transporte → Consumo**.

| Etapa | Onde (arquivo:linha) | Evidência (trecho) | Observação |
|-------|----------------------|--------------------|------------|
| Produção | `<repo/arquivo.ext:linha>` | `<trecho literal>` | <...> |
| Transformação | `<repo/arquivo.ext:linha>` | `<trecho literal>` | <...> |
| Persistência/Transporte | `<repo/arquivo.ext:linha>` | `<trecho literal>` | <...> |
| Consumo | `<repo/arquivo.ext:linha>` | `<trecho literal>` | <...> |

(Use os nomes reais das etapas desta investigação. Uma lacuna no fluxo — ex. o valor é
transformado em um ponto não visível pela leitura estática — também é um achado: registre a
lacuna como linha da tabela.)

## 3. Hipóteses ✱

Ordenadas por confiança. Hipótese sem evidência direta NÃO entra aqui — vai para §6.

| # | Hipótese | Evidência (arquivo:linha) | Confiança | O que confirma/refuta |
|---|----------|---------------------------|-----------|------------------------|
| H1 | <...> | `<repo/arquivo.ext:linha>` — `<trecho>` | high | <confirma: ...; refuta: ...> |
| H2 | <...> | `<repo/arquivo.ext:linha>` — `<trecho>` | medium | <...> |

(Hipóteses descartadas por evidência permanecem na tabela com confiança baixa.)

## 4. Plano de verificação ✱

Passos ordenados do mais barato/discriminante ao mais caro. Todo passo traz o comando literal
e o critério de leitura. **Nada aqui é executado pelo agente** — a pessoa executa.

### 4.1 Sistemas externos

| Sistema | Ferramenta que a pessoa usa | Schema/estrutura derivada (origem) | Consulta pronta | O que o resultado significa |
|---------|------------------------------|-------------------------------------|------------------|------------------------------|
| <ex.: PostgreSQL · base vendas> | <ex.: pgAdmin / DBeaver> | <ex.: `pedidos.total numeric(18,2) NOT NULL` — origem: `migration/DDL` (forte)> | Q1 abaixo | <resultado A confirma H1; resultado B refuta H1 e reforça H2> |

**Q1** (consulta pronta, somente leitura — sem credenciais; usar `$TOKEN` / `<connection string>` e indicar onde obter):

```sql
SELECT ...
```

Origem de cada item derivado — marcar sempre: `migration/DDL` (forte) · `entity/ORM` (forte) ·
`uso em query` (médio) · `nome em DTO` (médio) · `ASSUMPTION` (fraco, declarado).

### 4.2 Descoberta (quando o schema não está no código)

Não adivinhar: entregar a consulta de descoberta pronta.

```sql
-- ex.: SQL ANSI (PostgreSQL, SQL Server)
SELECT table_name, column_name, data_type, is_nullable
FROM INFORMATION_SCHEMA.COLUMNS
WHERE table_name = '<tabela>';
```

(exemplos equivalentes: `\d <tabela>`, `SHOW COLUMNS FROM <tabela>`, listar endpoints no
Swagger/portal)

### Demais passos

| # | Passo | Comando/ação literal | Hipótese | Critério de leitura |
|---|-------|----------------------|----------|----------------------|
| 1 | <mais barato/discriminante primeiro> | `<comando completo>` | H1 | <saída X confirma; saída Y refuta> |
| 2 | ... | ... | ... | ... |

## 5. Raio de alcance

- Quem consome o dado rio abaixo: <`arquivo:linha` de cada consumidor>.
- Por hipótese: o que quebra / o que continua funcionando se a hipótese for verdadeira.

## 6. Unknowns & premissas

O que não fecha por leitura estática + o comando exato que obteria o fato faltante.

| # | Desconhecido / premissa | Como obter (comando/passos exatos) | Bloqueia |
|---|--------------------------|--------------------------------------|----------|
| U1 | <...> | `<comando>` | H2 |

## 7. Recomendação de rota

Conforme o veredito (o marcador `[DIAG:*]` vai na última linha da resposta, não no arquivo):

- **`FIX_LOCAL`** — causa confirmada no código, correção pequena/local, sem mudar contrato/schema/API. Exige H1 com evidência direta e `confidence != low`. Conteúdo: arquivo + descrição da correção (1–3 linhas).
- **`NEW_STORY`** — correção exige plano (multi-arquivo, contrato, migração, risco). Conteúdo: título da story + critérios de aceitação + componente.
- **`HANDOFF`** — resolução depende de terceiro (decisão, informação ou ação). Conteúdo: `ask: decision|information|action`, destinatário, perguntas. `REPORT.md` obrigatório (ver `report-template.md`).
- **`NEEDS_INFO`** — falta evidência que o usuário pode dar numa rodada. Conteúdo: resumo do §6 + bloco `[QUESTIONS]` na resposta.
