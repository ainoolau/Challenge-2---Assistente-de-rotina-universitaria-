"use client";

import { Clock, Database, EyeOff, Info, ShieldCheck, Target } from "lucide-react";
import { useId, type ReactNode } from "react";

import { FieldMessage } from "./onboarding-fields";

function Topic({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <section className="flex gap-3 border-t py-4 first:border-t-0 first:pt-0">
      <span aria-hidden className="mt-0.5 text-muted-foreground">
        {icon}
      </span>
      <div className="flex flex-col gap-1">
        <h3 className="text-sm font-semibold">{title}</h3>
        <div className="flex flex-col gap-1 text-sm text-muted-foreground">{children}</div>
      </div>
    </section>
  );
}

/** Lista reutilizável de transparência LGPD (usada no onboarding e em Ajustes → Privacidade). */
export function PrivacySummaryTopics() {
  return (
    <div className="flex flex-col rounded-lg border bg-card p-4">
      <Topic icon={<Database className="size-5" />} title="O que guardamos">
        <p>
          Fuso horário, horário de sono, preferências de bloco de estudo, compromissos, metas e os
          documentos/áudios que você optar por enviar para sua sessão.
        </p>
        <p>Não pedimos nome, e-mail, CPF, matrícula ou telefone.</p>
      </Topic>
      <Topic icon={<Target className="size-5" />} title="Para que usamos">
        <p>
          Somente para montar sua agenda, proteger seu sono, consultar seus documentos enviados e
          sugerir blocos de estudo. Nenhuma sugestão altera sua agenda sem a sua confirmação.
        </p>
      </Topic>
      <Topic icon={<ShieldCheck className="size-5" />} title="Como tratamos">
        <p>
          Sua sessão fica salva por um cookie protegido neste navegador por até 30 dias, sem conta
          nem senha. Os dados não são vendidos nem usados para publicidade.
        </p>
        <p>
          Quando você usa o assistente, o texto da pergunta e trechos relevantes dos documentos ou
          da agenda podem ser processados por um provedor de modelo de linguagem para gerar a
          resposta com citações.
        </p>
      </Topic>
      <Topic icon={<Clock className="size-5" />} title="Por quanto tempo e revogação">
        <p>
          Os dados permanecem vinculados à sua sessão ativa neste navegador. Você pode{" "}
          <strong>revogar o consentimento e apagar todos os seus dados imediatamente</strong> a
          qualquer momento em <strong>Ajustes → Privacidade e LGPD</strong>.
        </p>
        <p>
          Não é possível utilizar o Vezo sem o seu consentimento explícito; ao revogar, a sessão é
          encerrada e agenda, metas, histórico e documentos enviados são excluídos.
        </p>
      </Topic>
      <Topic icon={<EyeOff className="size-5" />} title="O que é opcional">
        <p>
          Cadastrar compromissos e enviar arquivos pessoais é opcional: sem eles o Vezo só terá
          menos contexto. Se preferir, use nomes genéricos como “Aula” ou “Plantão”.
        </p>
      </Topic>
    </div>
  );
}

/**
 * Etapa 1 — Transparência LGPD e consentimento explícito obrigatório.
 */
export function StepConsent({
  consent,
  onConsentChange,
  error,
}: {
  consent: boolean;
  onConsentChange: (value: boolean) => void;
  error?: string;
}) {
  const checkboxId = useId();
  const errorId = useId();

  return (
    <div className="flex flex-col gap-5">
      <p className="text-base">
        Para usar o Vezo, precisamos do seu consentimento explícito. Veja com clareza quais dados
        são usados, para quê e como você pode apagar tudo quando quiser.
      </p>

      <PrivacySummaryTopics />

      <div className="flex flex-col gap-2">
        <label
          htmlFor={checkboxId}
          className="flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border bg-card p-3 text-sm has-[:checked]:border-primary has-[:checked]:bg-accent has-[:checked]:text-accent-foreground has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/50"
        >
          <input
            id={checkboxId}
            type="checkbox"
            checked={consent}
            onChange={(event) => onConsentChange(event.target.checked)}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? errorId : undefined}
            className="mt-0.5 size-5 shrink-0 accent-primary"
          />
          <span>
            Li e concordo com o tratamento dos meus dados de rotina e documentos enviados para as
            finalidades acima. Entendo que posso revogar e apagar tudo a qualquer momento em
            Ajustes.
          </span>
        </label>
        <FieldMessage id={errorId}>{error}</FieldMessage>
      </div>

      <p className="flex items-start gap-2 text-xs text-muted-foreground">
        <Info aria-hidden className="mt-0.5 size-3.5 shrink-0" />
        MVP acadêmico com boas práticas de privacidade (minimização de dados e exclusão imediata na
        revogação).
      </p>
    </div>
  );
}
