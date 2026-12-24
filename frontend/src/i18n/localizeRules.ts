import type {
  ExecutiveKeyPattern,
  ExecutiveRemediationAction,
  ExecutiveReportResponse,
  ProseLanguage,
} from "../types/audit";
import type {
  FlaggedTransactionAnomalyResponse,
  TransactionBatchEvaluationResponse,
} from "../types/batch";
import type { Locale, Messages } from "./messages";

const SEVERITY_PT: Record<string, string> = {
  CRITICAL: "CRÍTICA",
  HIGH: "ALTA",
  MEDIUM: "MÉDIA",
  LOW: "BAIXA",
};

const CATEGORY_PT: Record<string, string> = {
  "amount outlier": "valor atípico",
  "duplicate transaction": "transação duplicada",
  "round number spike": "pico de valor redondo",
  "threshold splitting": "fracionamento de limite",
  "suspicious description or injection": "descrição suspeita ou injeção de fórmula",
};

const HIGH_RISK_KEYWORD_PT: Record<string, string> = {
  "urgent wire": "transferência urgente",
  "bypass approval": "desvio de aprovação",
  override: "sobrescrita manual",
  "off ledger": "fora do razão",
  "off-ledger": "fora do razão",
  "cash advance": "adiantamento em dinheiro",
  "split invoice": "fatura fracionada",
};

const STATIC_FLAG_EN: Record<string, string> = {
  MODIFIED_Z_SCORE_EXCEEDED: "Modified Z-score exceeded",
  Z_SCORE_EXCEEDED: "Z-score exceeded",
  ABOVE_TUKEY_UPPER_FENCE: "Above Tukey upper fence",
  ROUND_AMOUNT_ABOVE_TWICE_MEDIAN: "Round amount (> 2× median)",
  FORMULA_INJECTION_PREFIX: "Formula injection prefix",
  FORMULA_IN_DESCRIPTION: "Formula in description",
  FORMULA_IN_COUNTERPARTY: "Formula in counterparty",
  ROUND_NUMBER_SPIKE: "Round-number spike",
};

const STATIC_FLAG_PT: Record<string, string> = {
  MODIFIED_Z_SCORE_EXCEEDED: "Z-score modificado excedido",
  Z_SCORE_EXCEEDED: "Z-score padrão excedido",
  ABOVE_TUKEY_UPPER_FENCE: "Acima do limite superior de Tukey",
  ROUND_AMOUNT_ABOVE_TWICE_MEDIAN: "Valor redondo (> 2× a mediana)",
  FORMULA_INJECTION_PREFIX: "Prefixo de injeção de fórmula",
  FORMULA_IN_DESCRIPTION: "Fórmula na descrição",
  FORMULA_IN_COUNTERPARTY: "Fórmula na contraparte",
  ROUND_NUMBER_SPIKE: "Pico de valor redondo",
};

function formatNumberPt(raw: string): string {
  // Convert English comma-grouped / dot-decimal numbers like "283,900.00" or "5,000" to pt-BR.
  const withoutCommas = raw.replace(/,/g, "");
  const [intPart, decPart] = withoutCommas.split(".");
  const grouped = (intPart ?? "").replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  return decPart !== undefined ? `${grouped},${decPart}` : grouped;
}

function formatLimit(rawDigits: string, locale: Locale): string {
  const num = Number(rawDigits);
  if (!Number.isFinite(num)) {
    return rawDigits;
  }
  return new Intl.NumberFormat(locale === "pt-BR" ? "pt-BR" : "en-US").format(num);
}

/**
 * Turns a raw technical audit flag (e.g. `just-below-5000-approval-limit`,
 * `high-risk-keyword:urgent-wire`, `DUPLICATE_OF_ROW_4`, `MODIFIED_Z_SCORE_EXCEEDED`)
 * into a human-readable localized label while keeping the raw key for tooltips.
 */
export function localizeAuditFlag(flag: string, locale: Locale, t: Messages): string {
  const direct = t.auditFlags[flag];
  if (direct !== undefined) {
    return direct;
  }

  const normalizedKey = flag.trim().toUpperCase().replace(/[\s:-]+/g, "_");
  const normalizedMapped = t.auditFlags[normalizedKey];
  if (normalizedMapped !== undefined) {
    return normalizedMapped;
  }

  const staticTable = locale === "pt-BR" ? STATIC_FLAG_PT : STATIC_FLAG_EN;
  const staticHit = staticTable[normalizedKey];
  if (staticHit !== undefined) {
    return staticHit;
  }

  // Dynamic: just-below-5000-approval-limit / JUST_BELOW_5000_APPROVAL_LIMIT
  const belowLimit = /^JUST_BELOW_(\d+)_APPROVAL_LIMIT$/i.exec(normalizedKey);
  if (belowLimit !== null) {
    const formatted = formatLimit(belowLimit[1] ?? "", locale);
    return locale === "pt-BR"
      ? `Logo abaixo do limite de aprovação de ${formatted}`
      : `Just below ${formatted} approval limit`;
  }

  // Dynamic: high-risk-keyword:urgent-wire / HIGH_RISK_KEYWORD_URGENT_WIRE
  const keywordMatch = /^HIGH_RISK_KEYWORD_(.+)$/i.exec(normalizedKey);
  if (keywordMatch !== null) {
    const rawPhrase = (keywordMatch[1] ?? "").toLowerCase().replace(/_/g, " ").trim();
    if (locale === "pt-BR") {
      const translated = HIGH_RISK_KEYWORD_PT[rawPhrase] ?? rawPhrase;
      return `Palavra-chave de alto risco: ${translated}`;
    }
    return `High-risk keyword: ${rawPhrase}`;
  }

  // Dynamic: DUPLICATE_OF_ROW_3 / duplicate-of-row-3
  const dupRow = /^DUPLICATE_OF_ROW_(\d+)$/i.exec(normalizedKey);
  if (dupRow !== null) {
    const row = dupRow[1] ?? "";
    return locale === "pt-BR" ? `Duplicidade da linha ${row}` : `Duplicate of row ${row}`;
  }

  const words = flag.replace(/[_:-]+/g, " ").trim().toLowerCase();
  return words === "" ? flag : `${words[0]?.toUpperCase() ?? ""}${words.slice(1)}`;
}

// --- Executive report deterministic fallback localization (pt-BR) ------------------------------

const HEADLINE_PT: Record<string, string> = {
  "Executable spreadsheet payloads detected": "Payloads executáveis detectados na planilha",
  "Exact duplicate records posted": "Registros exatamente duplicados lançados",
  "Re-billed records under the same keys": "Registros refaturados sob as mesmas chaves",
  "First-digit distribution departs from Benford's Law":
    "Distribuição do primeiro dígito diverge da Lei de Benford",
  "Values outside Tukey's interquartile fences":
    "Valores fora dos limites interquartis de Tukey",
  "Extreme values by modified Z-score": "Valores extremos pelo Z-score modificado",
  "Missing values in recorded fields": "Valores ausentes em campos registrados",
};

const IMPACT_PT: Record<string, string> = {
  "Opening or circulating the file can run commands or leak data to third parties.":
    "Abrir ou compartilhar o arquivo pode executar comandos ou vazar dados para terceiros.",
  "Each duplicate can be paid or recognized twice, overstating expense or payables.":
    "Cada duplicidade pode ser paga ou contabilizada em dobro, inflando despesas ou contas a pagar.",
  "Altered resubmissions can bypass exact-match duplicate checks and be paid twice.":
    "Reenvios alterados podem burlar verificações de duplicidade exata e gerar pagamento duplo.",
  "Systematic manipulation can hide unauthorized spend below approval limits.":
    "Manipulação sistemática pode ocultar gastos não autorizados abaixo dos limites de aprovação.",
  "Extreme values may be keying errors, unauthorized spend, or misstatements.":
    "Valores extremos podem indicar erros de digitação, gastos não autorizados ou distorções contábeis.",
  "Incomplete records cannot be fully verified and may conceal unapproved items.":
    "Registros incompletos não podem ser totalmente verificados e podem ocultar itens não aprovados.",
};

const CONTROL_AREA_PT: Record<string, string> = {
  "Spreadsheet Formula Sanitization": "Sanitização de Fórmulas em Planilhas",
  "Duplicate Payment Prevention": "Prevenção de Pagamentos Duplicados",
  "Vendor Master Duplicate Prevention": "Prevenção de Duplicidade no Cadastro de Fornecedores",
  "Approval Threshold Monitoring": "Monitoramento de Limites de Aprovação",
  "Transaction Review Thresholds": "Limites de Revisão de Transações",
  "Master Data Completeness Controls": "Controles de Completude de Dados Mestres",
  "Continuous Audit Monitoring": "Monitoramento Contínuo de Auditoria",
};

const ACTION_PT: Record<string, string> = {
  "Quarantine the source file, neutralize every flagged cell as text, and block formula-prefixed values at the system export or upload boundary.":
    "Coloque o arquivo original em quarentena, neutralize todas as células sinalizadas como texto e bloqueie valores iniciados por fórmula na exportação ou no envio.",
  "Hold payment on the duplicated records, confirm each against source documents, and enforce a unique-record check before posting.":
    "Retenha o pagamento dos registros duplicados, confirme cada item nos documentos de origem e exija verificação de unicidade antes do lançamento.",
  "Investigate each key collision with the counterparty, reverse confirmed re-billings, and enforce key uniqueness in the vendor and invoice master data.":
    "Investigue cada colisão de chaves com a contraparte, estorne refaturamentos confirmados e aplique unicidade de chave no cadastro de fornecedores e faturas.",
  "Sample transactions just below each approval limit, verify them against supporting documents, and alert on repeated near-threshold amounts.":
    "Amostre transações logo abaixo de cada limite de aprovação, valide-as contra documentos comprobatórios e gere alertas para valores repetidos próximos ao limite.",
  "Review every flagged value with its approver, correct confirmed errors, and route values beyond the fences to secondary approval.":
    "Revise cada valor sinalizado com o respectivo aprovador, corrija erros confirmados e direcione valores fora dos limites para aprovação secundária.",
  "Complete the missing fields from source documents and make the affected fields mandatory at data entry.":
    "Preencha os campos ausentes a partir dos documentos de origem e torne os campos afetados obrigatórios na entrada de dados.",
  "Keep the current controls in place and re-run this audit on each new period's data to confirm the result holds.":
    "Mantenha os controles atuais ativos e execute esta auditoria novamente a cada novo período para confirmar a conformidade.",
};

function translatePatternNarrativePt(narrative: string): string {
  const pluralPt = (countStr: string, singular: string, plural: string) =>
    countStr === "1" ? `1 ${singular}` : `${formatNumberPt(countStr)} ${plural}`;

  const rules: [RegExp, (...args: string[]) => string][] = [
    [
      /^([\d,]+) records? hold formula or command payloads( \([^)]+\))? that spreadsheet software could execute when the file is opened, including external URI or DDE calls\.$/,
      (_, count, cols = "") =>
        `${pluralPt(count, "registro contém", "registros contêm")} fórmulas ou comandos executáveis${cols} que podem ser acionados ao abrir a planilha, incluindo chamadas externas de URI ou DDE.`,
    ],
    [
      /^([\d,]+) records? repeat an earlier record in every column, the signature of double-posted entries or re-submitted invoices and claims\.$/,
      (_, count) =>
        `${pluralPt(count, "registro repete", "registros repetem")} um lançamento anterior em todas as colunas, padrão típico de lançamento duplo ou faturas reenviadas.`,
    ],
    [
      /^([\d,]+) records? share their identifying keys( \([^)]+\))? with an earlier record while other values differ, a common pattern of re-billing or altered resubmissions\.$/,
      (_, count, cols = "") =>
        `${pluralPt(count, "registro compartilha", "registros compartilham")} as chaves de identificação${cols} com um lançamento anterior enquanto outros valores diferem, padrão comum de refaturamento ou reenvio alterado.`,
    ],
    [
      /^([\d,]+) columns? fail the Benford's Law first-digit test( \([^)]+\))?, which can indicate fabricated figures or amounts split to stay under approval thresholds\.$/,
      (_, count, cols = "") =>
        `${pluralPt(count, "coluna falhou", "colunas falharam")} no teste do primeiro dígito da Lei de Benford${cols}, o que pode indicar valores fabricados ou fracionados para permanecer abaixo dos limites de aprovação.`,
    ],
    [
      /^([\d,]+) records? fall outside the interquartile range fences( \([^)]+\))?, marking amounts or quantities far from the dataset's typical spread\.$/,
      (_, count, cols = "") =>
        `${pluralPt(count, "registro ficou", "registros ficaram")} fora dos limites do intervalo interquartil${cols}, indicando valores ou quantidades distantes da dispersão típica do conjunto.`,
    ],
    [
      /^([\d,]+) records? exceed the modified Z-score threshold( \([^)]+\))?, a robust signal of values far from the median\.$/,
      (_, count, cols = "") =>
        `${pluralPt(count, "registro excedeu", "registros excederam")} o limite de Z-score modificado${cols}, sinal robusto de valores muito distantes da mediana.`,
    ],
    [
      /^([\d,]+) cells? leave fields empty( \([^)]+\))?, which weakens the audit trail for approvals, counterparties, or other control fields\.$/,
      (_, count, cols = "") =>
        `${pluralPt(count, "célula deixou", "células deixaram")} campos vazios${cols}, enfraquecendo a trilha de auditoria para aprovações, contrapartes ou outros campos de controle.`,
    ],
  ];

  for (const [pattern, replace] of rules) {
    if (pattern.test(narrative)) {
      return narrative.replace(pattern, replace);
    }
  }
  return narrative;
}

function translateExecutiveSummaryPt(summary: string): string {
  let result = summary;

  // Clean audit opening
  result = result.replace(
    /Clean audit: no anomalies were detected across ([\d,]+) data rows? and ([\d,]+) columns? of ([^.]+)\./,
    (_, rows: string, cols: string, filename: string) =>
      `Auditoria limpa: nenhuma anomalia foi detectada em ${formatNumberPt(rows)} ${rows === "1" ? "linha de dados" : "linhas de dados"} e ${formatNumberPt(cols)} ${cols === "1" ? "coluna" : "colunas"} de ${filename}.`,
  );

  // Conforming Benford
  result = result.replace(
    /First-digit distributions conform to Benford's Law in ([^.]+)\./,
    (_, cols: string) =>
      `As distribuições do primeiro dígito estão em conformidade com a Lei de Benford em ${cols}.`,
  );

  // Clean audit exposure
  result = result.replace(
    /The calculated financial exposure is ([\d,]+\.\d{2}) ([A-Z]{3})\./,
    (_, amt: string, cur: string) =>
      `A exposição financeira calculada é de ${formatNumberPt(amt)} ${cur}.`,
  );

  // Deterministic audit opening with severity breakdown
  result = result.replace(
    /The deterministic audit of ([\d,]+) data rows? and ([\d,]+) columns? of (.+?) detected ([\d,]+) anomal(?:y|ies) \(([\d,]+) CRITICAL, ([\d,]+) HIGH, ([\d,]+) MEDIUM, ([\d,]+) LOW\) across ([\d,]+) anomaly class(?:es)?\./,
    (
      _,
      rows: string,
      cols: string,
      filename: string,
      total: string,
      crit: string,
      high: string,
      med: string,
      low: string,
      classes: string,
    ) =>
      `A auditoria determinística de ${formatNumberPt(rows)} ${rows === "1" ? "linha de dados" : "linhas de dados"} e ${formatNumberPt(cols)} ${cols === "1" ? "coluna" : "colunas"} de ${filename} detectou ${formatNumberPt(total)} ${total === "1" ? "anomalia" : "anomalias"} (${formatNumberPt(crit)} Crítica, ${formatNumberPt(high)} Alta, ${formatNumberPt(med)} Média, ${formatNumberPt(low)} Baixa) em ${formatNumberPt(classes)} ${classes === "1" ? "classe de anomalia" : "classes de anomalia"}.`,
  );

  // No monetary column
  result = result.replace(
    /No monetary column was identified, so no financial exposure is calculated\./,
    "Nenhuma coluna monetária foi identificada, portanto não há exposição financeira calculada.",
  );

  // Statistical outliers exposure
  result = result.replace(
    /Statistical outliers on ([^\s]+) total a calculated financial exposure of ([\d,]+\.\d{2}) ([A-Z]{3})\./,
    (_, col: string, amt: string, cur: string) =>
      `Valores atípicos estatísticos em ${col} somam uma exposição financeira calculada de ${formatNumberPt(amt)} ${cur}.`,
  );

  // Benford violation
  result = result.replace(
    /Benford's Law first-digit testing flags a violation in ([^.]+)\./,
    (_, cols: string) => `O teste do primeiro dígito da Lei de Benford aponta violação em ${cols}.`,
  );

  // Most severe finding
  result = result.replace(
    /The most severe finding is ([^(]+) \((CRITICAL|HIGH|MEDIUM|LOW), ([\d,]+) findings?\), which should be remediated first\./,
    (_, headlineLower: string, sev: string, count: string) => {
      const matchedHeadline = Object.entries(HEADLINE_PT).find(
        ([enText]) => enText.toLowerCase() === headlineLower.trim().toLowerCase(),
      )?.[1];
      const localizedHeadline = (matchedHeadline ?? headlineLower.trim()).toLowerCase();
      const sevPt = SEVERITY_PT[sev] ?? sev;
      return `O achado mais grave é ${localizedHeadline} (${sevPt}, ${formatNumberPt(count)} ${count === "1" ? "achado" : "achados"}), que deve ser tratado primeiro.`;
    },
  );

  // Fallback engine note
  result = result.replace(
    /This summary was produced by the deterministic fallback engine from the audit's statistical results\./,
    "Este resumo foi produzido pelo motor determinístico a partir dos resultados estatísticos da auditoria.",
  );

  return result;
}

/**
 * Whether a text may hold sentences to translate. Only the rules engine's own wording is known, so
 * model prose stays as the model wrote it. A Portuguese AI text can carry sentences of the engine
 * (a class the model left out, the findings after the 15th): they are translated, so the page does
 * not mix two languages. An English AI text stays whole in English.
 */
function hasEngineProse(text: { is_fallback: boolean; language: ProseLanguage }): boolean {
  return text.is_fallback || text.language === "pt-BR";
}

export function localizeExecutiveReport(
  report: ExecutiveReportResponse,
  locale: Locale,
): ExecutiveReportResponse {
  if (locale === "en" || !hasEngineProse(report)) {
    return report;
  }

  const key_patterns: ExecutiveKeyPattern[] = report.key_patterns.map((pattern) => ({
    ...pattern,
    headline: HEADLINE_PT[pattern.headline] ?? pattern.headline,
    narrative: translatePatternNarrativePt(pattern.narrative),
    financial_risk_impact:
      IMPACT_PT[pattern.financial_risk_impact] ?? pattern.financial_risk_impact,
  }));

  const priority_remediation_actions: ExecutiveRemediationAction[] =
    report.priority_remediation_actions.map((step) => ({
      ...step,
      control_area: CONTROL_AREA_PT[step.control_area] ?? step.control_area,
      action: ACTION_PT[step.action] ?? step.action,
    }));

  return {
    ...report,
    executive_summary: translateExecutiveSummaryPt(report.executive_summary),
    key_patterns,
    priority_remediation_actions,
  };
}

// --- Batch anomaly deterministic narrative & explanation localization (pt-BR) ------------------

function translateBatchSummaryPt(narrative: string): string {
  let result = narrative;

  // Clean batch attestation
  result = result.replace(
    /Clean batch attestation: none of the ([\d,]+) transactions \(([\d,]+\.\d{2}) ([A-Z]{3})\) matched a deterministic anomaly rule \(amount outliers, duplicates, round-number spikes, threshold splitting or suspicious descriptions\)\. No findings were raised\./,
    (_, total: string, vol: string, cur: string) =>
      `Atestado de lote limpo: nenhuma das ${formatNumberPt(total)} transações (${formatNumberPt(vol)} ${cur}) acionou regras determinísticas de anomalia (valores atípicos, duplicidades, picos de valor redondo, fracionamento de limite ou descrições suspeitas). Nenhum achado foi registrado.`,
  );

  // Flagged batch summary
  result = result.replace(
    /^([\d,]+) of ([\d,]+) transactions were flagged \(([^)]+)\), ([\d,]+\.\d{2}) ([A-Z]{3}) of exposure(?: \(([\d.]+)% of the batch volume\))?\. The gravest finding is row (\d+) \(([^,]+), (CRITICAL|HIGH|MEDIUM|LOW)\)\. Review the CRITICAL and HIGH entries before release\.$/,
    (
      _,
      flagged: string,
      total: string,
      breakdown: string,
      exposure: string,
      cur: string,
      share: string | undefined,
      row: string,
      cat: string,
      sev: string,
    ) => {
      const breakdownPt = breakdown.replace(
        /\b(CRITICAL|HIGH|MEDIUM|LOW)\b/g,
        (token) => SEVERITY_PT[token] ?? token,
      );
      const sharePt =
        share !== undefined ? ` (${share.replace(".", ",")}% do volume do lote)` : "";
      const catPt = CATEGORY_PT[cat.toLowerCase()] ?? cat;
      const sevPt = SEVERITY_PT[sev] ?? sev;
      return `${formatNumberPt(flagged)} de ${formatNumberPt(total)} transações foram sinalizadas (${breakdownPt}), somando ${formatNumberPt(exposure)} ${cur} de exposição${sharePt}. O achado mais grave está na linha ${row} (${catPt}, ${sevPt}). Revise os lançamentos de severidade CRÍTICA e ALTA antes da liberação.`;
    },
  );

  return result;
}

function translateBatchExplanationPt(explanation: string): string {
  let result = explanation;

  // Outlier: modified / standard z-score
  result = result.replace(
    /The amount ([\d,]+\.\d{2}) is far from the batch median of ([\d,]+\.\d{2}) \((modified|standard) z-score ([\d.]+), beyond the ([\d.]+) cut-off\)\./g,
    (_, amt: string, med: string, kind: string, score: string, cutoff: string) =>
      `O valor ${formatNumberPt(amt)} está distante da mediana do lote de ${formatNumberPt(med)} (z-score ${kind === "modified" ? "modificado" : "padrão"} ${score.replace(".", ",")}, acima do corte de ${cutoff.replace(".", ",")}).`,
  );

  // Outlier: Tukey upper fence
  result = result.replace(
    /It is above the batch's upper Tukey fence of ([\d,]+\.\d{2}) \(Q3 \+ 1\.5 x IQR\)\./g,
    (_, fence: string) =>
      `Está acima do limite superior de Tukey do lote de ${formatNumberPt(fence)} (Q3 + 1,5 × IQR).`,
  );

  // Outlier confirmation tail
  result = result.replace(
    /Confirm the payment's authorization and supporting invoice\./g,
    "Confirme a autorização do pagamento e a fatura comprobatória.",
  );

  // Duplicate transaction
  result = result.replace(
    /Same counterparty, amount \(([\d,]+\.\d{2})\) and date as row (\d+): a possible duplicate disbursement or double billing\. Confirm that both payments are intended before they are released\./g,
    (_, amt: string, row: string) =>
      `Mesma contraparte, valor (${formatNumberPt(amt)}) e data da linha ${row}: possível desembolso duplicado ou cobrança em dobro. Confirme se ambos os pagamentos são devidos antes da liberação.`,
  );

  // Round number spike
  result = result.replace(
    /A round amount of ([\d,]+\.\d{2}) is more than twice the batch median of ([\d,]+\.\d{2}); round figures are typical of estimates and manual overrides\. Match it to an invoice or a contract\./g,
    (_, amt: string, med: string) =>
      `O valor redondo de ${formatNumberPt(amt)} supera o dobro da mediana do lote (${formatNumberPt(med)}); cifras redondas são típicas de estimativas e ajustes manuais. Concilie com uma fatura ou contrato.`,
  );

  // Threshold splitting
  result = result.replace(
    /The payment sits just below the ([\d,]+) approval limit \(85% to 99\.9%\), and the same counterparty received (\d+) such payments within 24 hours totalling ([\d,]+\.\d{2}), above the limit: a possible split to avoid approval\. Review them together\./g,
    (_, limit: string, count: string, total: string) =>
      `O pagamento está logo abaixo do limite de aprovação de ${formatNumberPt(limit)} (85% a 99,9%), e a mesma contraparte recebeu ${count} pagamentos semelhantes em 24 horas totalizando ${formatNumberPt(total)}, acima do limite: possível fracionamento para evitar aprovação. Revise-os em conjunto.`,
  );

  // Formula injection prefix
  result = result.replace(
    /The (description|counterparty|description and counterparty) starts with a spreadsheet formula trigger \(=, \+, - or @\) that could run when the ledger is opened in a spreadsheet; it is stored with a leading apostrophe\. Verify where the entry came from\./g,
    (_, fields: string) => {
      const fieldsPt =
        fields === "description"
          ? "A descrição"
          : fields === "counterparty"
            ? "A contraparte"
            : "A descrição e a contraparte";
      return `${fieldsPt} inicia com um gatilho de fórmula de planilha (=, +, - ou @) que pode ser executado ao abrir o razão no editor de planilhas; o valor foi armazenado com apóstrofo inicial. Verifique a origem do lançamento.`;
    },
  );

  // High-risk keyword wording
  result = result.replace(
    /The description or counterparty uses high-risk wording \(([^)]+)\) associated with control overrides\. Confirm the approval trail\./g,
    (_, phrases: string) => {
      const localizedPhrases = phrases.replace(/"([^"]+)"/g, (full, word: string) => {
        const translated = HIGH_RISK_KEYWORD_PT[word.toLowerCase()];
        return translated !== undefined ? `"${translated}"` : full;
      });
      return `A descrição ou a contraparte utiliza termos de alto risco (${localizedPhrases}) associados a desvio de controles. Confirme a trilha de aprovação.`;
    },
  );

  return result;
}

/** The batch as the page shows it, `language` included: a translated text is Portuguese. */
export function localizeBatchEvaluation(
  evaluation: TransactionBatchEvaluationResponse,
  locale: Locale,
): TransactionBatchEvaluationResponse {
  if (locale === "en" || !hasEngineProse(evaluation)) {
    return evaluation;
  }

  const anomalies: FlaggedTransactionAnomalyResponse[] = evaluation.anomalies.map((item) => ({
    ...item,
    explanation: translateBatchExplanationPt(item.explanation),
  }));

  return {
    ...evaluation,
    language: "pt-BR",
    summary_narrative: translateBatchSummaryPt(evaluation.summary_narrative),
    anomalies,
  };
}

/**
 * The `lang` of a batch text on a page in `locale`, so a screen reader pronounces it right, or
 * undefined when it is in the page's own language.
 */
export function batchTextLang(
  text: string,
  language: ProseLanguage,
  locale: Locale,
): ProseLanguage | undefined {
  if (language === locale) {
    return undefined;
  }
  // The engine's sentences in a Portuguese batch are English until the page translates them.
  const byEngine =
    translateBatchSummaryPt(text) !== text || translateBatchExplanationPt(text) !== text;
  return language === "pt-BR" && byEngine ? undefined : language;
}

// --- Anomaly table expected/threshold localization (pt-BR) -------------------------------------

/** Localizes deterministic `expected_or_threshold` assertions in the Findings table. */
export function localizeExpectedThreshold(value: string, locale: Locale): string {
  if (locale === "en") {
    return value;
  }

  const trimmed = value.trim();
  if (/^Plain value \(no leading =, \+, -,? or @\)$/i.test(trimmed)) {
    return "Valor simples (sem =, +, - ou @ no início)";
  }
  if (/^Plain header \(no leading =, \+, -,? or @\)$/i.test(trimmed)) {
    return "Cabeçalho simples (sem =, +, - ou @ no início)";
  }
  if (trimmed === "At least one value") {
    return "Pelo menos um valor";
  }
  if (trimmed === "A value") {
    return "Um valor preenchido";
  }
  if (trimmed === "Unique row") {
    return "Linha única";
  }

  const uniqueKey = /^Unique key \(first seen at row (\d+)\)$/i.exec(trimmed);
  if (uniqueKey !== null) {
    return `Chave única (primeira ocorrência na linha ${uniqueKey[1] ?? ""})`;
  }

  const within = /^Within \[([^,]+),\s*([^\]]+)\]$/i.exec(trimmed);
  if (within !== null) {
    return `Dentro de [${(within[1] ?? "").replace(".", ",")}, ${(within[2] ?? "").replace(".", ",")}]`;
  }

  const chiSq = /^chi_square <= ([\d.]+) \(alpha = ([\d.]+), df = (\d+)\)$/i.exec(trimmed);
  if (chiSq !== null) {
    return `qui-quadrado <= ${(chiSq[1] ?? "").replace(".", ",")} (alfa = ${(chiSq[2] ?? "").replace(".", ",")}, gl = ${chiSq[3] ?? ""})`;
  }

  const zScore = /^\|(modified_z_score|z_score)\| <= ([\d.]+)$/i.exec(trimmed);
  if (zScore !== null) {
    const label = zScore[1] === "modified_z_score" ? "z-score modificado" : "z-score";
    return `|${label}| <= ${(zScore[2] ?? "").replace(".", ",")}`;
  }

  return value;
}

// --- Anomaly table observed values written by the engine (pt-BR) ------------------------------

/** The placeholder the engine writes for a missing cell. */
export const ENGINE_BLANK = "(blank)";

/** Localizes the observed values the engine writes itself, where a row has no cell value. */
export function localizeObservedValue(value: string, locale: Locale): string {
  if (locale === "en") {
    return value;
  }
  if (value === ENGINE_BLANK) {
    return "(em branco)";
  }
  const sameRow = /^Same values as row (\d+) in every column$/.exec(value);
  if (sameRow !== null) {
    return `Mesmos valores da linha ${sameRow[1] ?? ""} em todas as colunas`;
  }
  return value;
}
