import type { ErrorCode } from "../types/auth";
import type { Messages } from "./messages";

const GENERIC = "Algo deu errado. Tente novamente.";
const VALIDATION = "Não foi possível processar os dados enviados. Confira os campos e tente novamente.";

/** Brazilian Portuguese (product copy; backend content stays in English). */
export const ptBR: Messages = {
  language: {
    groupLabel: "Idioma",
    english: "English",
    portuguese: "Português (Brasil)",
    englishShort: "EN",
    portugueseShort: "PT",
  },
  errors: {
    kinds: {
      network: "Não foi possível conectar ao servidor. Verifique sua conexão e tente novamente.",
      timeout: "O servidor está demorando para responder. Tente novamente em instantes.",
      unexpected: GENERIC,
      malformed_export: "Não foi possível iniciar a exportação. Tente novamente.",
      session_ended: "Sua sessão terminou. Entre novamente.",
    },
    // Every code has its own text: the server's `detail` is English.
    codes: {
      AUTH_EMAIL_ALREADY_EXISTS: "Já existe uma conta com este e-mail.",
      AUTH_INVALID_CREDENTIALS: "E-mail ou senha incorretos.",
      AUTH_TOKEN_INVALID: "Sua sessão não é válida. Entre novamente.",
      AUTH_TOKEN_EXPIRED: "Sua sessão expirou. Entre novamente.",
      AUTH_TOKEN_REVOKED: "Sua sessão foi encerrada. Entre novamente.",
      AUTH_DEMO_SESSION_EXPIRED:
        "Esta sessão de demonstração terminou. Inicie uma nova na página de entrada.",
      AUTH_DEMO_RATE_LIMITED:
        "Muitas sessões de demonstração foram iniciadas desta rede. Tente novamente mais tarde.",
      AUTH_RATE_LIMITED: "Muitas tentativas. Tente novamente mais tarde.",
      AUDIT_FILE_TOO_LARGE: "A planilha excede o tamanho máximo permitido para a sua conta.",
      AUDIT_FILE_INVALID: "O arquivo não é uma planilha CSV ou XLSX válida.",
      AUDIT_JOB_NOT_FOUND: "Esta auditoria não foi encontrada.",
      AUDIT_JOB_NOT_COMPLETED:
        "O relatório executivo e a exportação para Excel ficam disponíveis quando a auditoria for concluída.",
      AUDIT_RATE_LIMITED: "Você enviou muitas planilhas. Tente novamente mais tarde.",
      AUDIT_REPORT_RATE_LIMITED:
        "Você gerou muitos relatórios executivos. Tente novamente mais tarde.",
      BATCH_EVALUATION_NOT_FOUND: "Esta avaliação de lote não foi encontrada.",
      BATCH_EVALUATION_RATE_LIMITED:
        "Você enviou muitos lotes de transações. Tente novamente mais tarde.",
      VALIDATION_ERROR: VALIDATION,
    } satisfies Record<ErrorCode, string>,
    // The server's English detail stays visible, so the visitor can still see what failed.
    validation: (detail) => `${VALIDATION} Detalhe: ${detail}`,
    serverText: () => GENERIC,
    laterSuffix: /\s*Tente novamente mais tarde\.?\s*$/i,
    retryInSeconds: (seconds) =>
      `Tente novamente em ${String(seconds)} ${seconds === 1 ? "segundo" : "segundos"}.`,
    retryInMinutes: (minutes) =>
      `Tente novamente em cerca de ${String(minutes)} ${minutes === 1 ? "minuto" : "minutos"}.`,
  },
};
