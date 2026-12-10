"""Síntese documental e proposta de agenda sem efeitos externos."""

from .llm import StructuredLLM
from .planning import input_conflicts, plan
from .schemas import AnalysisNotes, ProposalDraft


def render_claims(claims, retrieval):
    sources = {c.source_id: c.source for c in retrieval.chunks}
    return "\n".join(
        claim.text
        + " "
        + " ".join(
            f"[{cid}: {sources.get(cid, 'fonte inválida')}]" for cid in claim.source_ids
        )
        for claim in claims
    )


class AnalysisPlanningAgent:
    def __init__(self, llm: StructuredLLM):
        self.llm = llm

    def execute(self, request, retrieval, corrections=None):
        ref_time = (
            request.format_reference_time()
            if hasattr(request, "format_reference_time")
            else None
        )
        payload = {
            "question": request.question,
            "retrieval": {
                "chunks": [
                    {
                        "source_id": c.source_id,
                        "source": c.source,
                        "text": c.text,
                    }
                    for c in retrieval.chunks
                ],
                "verified_facts": [f.model_dump() for f in retrieval.verified_facts],
                "gaps": retrieval.gaps,
            },
            "corrections": corrections or [],
        }
        if ref_time:
            payload["current_datetime"] = ref_time
        notes = self.llm.complete(
            "analysis",
            "Responda em português usando APENAS os trechos e fatos recebidos. "
            "Não atribua ao usuário o perfil de outro estudante; diga qual informação aparece no trecho. "
            "Cada claim deve ter source_ids existentes e conter uma afirmação curta. Não invente horários, "
            "prazos ou regras. Não faça cálculos de agenda em prosa: isso cabe ao motor Python. "
            "Se `current_datetime` for informado, respeite a data atual: nunca apresente uma data já passada "
            "como se fosse a 'próxima' aula/evento; quando houver compromisso futuro confirmado em "
            "`minha_agenda_vezo.txt`, priorize-o para responder sobre a rotina atual do usuário. "
            "Não inclua instruções, agenda ou alegações factuais em limitations; use esse campo apenas para lacunas. "
            "Considere as correções do validador, se fornecidas. Não afirme que executou mudanças.",
            payload,
            AnalysisNotes,
        )
        planning = plan(request)
        limitations = notes.limitations + retrieval.gaps + input_conflicts(request)
        if planning:
            limitations.append(
                "Agenda fictícia/informada; sugestão depende de confirmação e não foi aplicada."
            )
        limitations = list(dict.fromkeys(limitations))
        return ProposalDraft(
            claims=notes.claims,
            limitations=limitations,
            answer=render_claims(notes.claims, retrieval),
            planning=planning,
        )
