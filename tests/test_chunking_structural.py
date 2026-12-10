"""Regression checks for structural/contextual chunking (no Qdrant or Groq)."""

from __future__ import annotations

from src.data_pipeline.ingestion import (
    INGESTION_VERSION,
    _fit_token_budget,
    dividir_segmentos,
    dividir_texto,
)


class FakeTokenizer:
    """Deterministic tokenizer used only for unit tests, not for evidence."""

    def encode(self, text: str, add_special_tokens: bool = True) -> list[int]:
        return [0] * (len(text.split()) + (2 if add_special_tokens else 0))


def test_profile_isolation():
    text = (
        "## Perfil Estudante 01 (aluno_01)\n"
        + "Atividade 01: estágio às 08:00\n" * 30
        + "---\n## Perfil Estudante 02 (aluno_02)\n"
        + "Atividade 02: estudar às 19:00\n" * 30
    )
    chunks = dividir_texto(text, tamanho=240, sobreposicao=36)
    assert len(chunks) > 2
    assert all(not ("aluno_01" in c and "aluno_02" in c) for c in chunks)
    assert any("aluno_01" in c for c in chunks)
    assert any("aluno_02" in c for c in chunks)


def test_table_row_keeps_date_and_activity():
    text = "Data | Atividade\n12/11/2026 | Prova de Matemática\n13/11/2026 | Entrega do projeto"
    chunks = dividir_texto(text, tamanho=90, sobreposicao=10)
    assert any("12/11/2026 | Prova de Matemática" in c for c in chunks)
    assert any("13/11/2026 | Entrega do projeto" in c for c in chunks)


def test_contextual_payload_preserves_citation_locator_and_hash():
    chunks = dividir_segmentos(
        [("p. 3", "## Frequência\nA presença mínima é de 75 por cento.")],
        task_type="texto",
        source="edital.pdf",
        tokenizer=FakeTokenizer(),
    )
    assert len(chunks) == 1
    assert chunks[0].text.startswith("[Documento: edital.pdf | Seção: Frequência]")
    assert "A presença mínima é de 75 por cento." in chunks[0].text
    assert chunks[0].page_or_time == "p. 3"
    assert len(chunks[0].content_hash) == 64


def test_token_budget_and_version():
    token = FakeTokenizer()
    header = "[Documento: edital.pdf | Localização: p. 2]"
    segments = _fit_token_budget("texto " * 400, header, token)
    assert len(segments) > 1
    assert all(len(token.encode(f"{header}\n{p}")) <= 128 for p in segments)
    assert INGESTION_VERSION == "3.0.2"


def test_form_field_isolation():
    from src.data_pipeline.ingestion import _form_profile_blocks

    original = (
        "## Perfil Estudante 01 (aluno_01)\n"
        "- Maior Gargalo na Gestão da Rotina: excesso de tarefas.\n"
        "- Jornadas Conciliadas: trabalho e estudos.\n"
        "---\n"
        "## Perfil Estudante 02 (aluno_02)\n"
        "- Maior Gargalo na Gestão da Rotina: prazos esquecidos.\n"
    )
    blocks = _form_profile_blocks(original)
    assert len(blocks) == 3
    assert all(not ("aluno_01" in b and "aluno_02" in b) for b in blocks)
    assert all("Perfil Estudante" in b for b in blocks)
    assert sum("Maior Gargalo na Gestão da Rotina:" in b for b in blocks) == 2


def test_long_numbered_clause_does_not_overflow_header_token_budget():
    token = FakeTokenizer()
    long_clause = "1. " + ("de " * 130)
    long_article = "Art. 5 " + ("norma " * 130)
    long_source = "edital_muito_extenso_" + ("documento_" * 12) + ".pdf"

    for content in (long_clause, long_article):
        chunks = dividir_segmentos(
            [("p. 4", content)],
            task_type="texto",
            source=long_source,
            tokenizer=token,
        )
        assert len(chunks) > 1
        assert all(
            len(token.encode(chunk.text, add_special_tokens=True)) <= 128
            for chunk in chunks
        )
        assert all("Localização: p. 4]" in chunk.text for chunk in chunks)


def test_real_perfis_rotina_forms_never_mixes_students():
    import re
    from pathlib import Path

    sample = Path("data/samples/perfis_rotina_forms.txt")
    if not sample.exists():
        return
    raw = sample.read_text(encoding="utf-8-sig")
    chunks = dividir_segmentos(
        [("p. 1", raw)],
        task_type="texto",
        source=sample.name,
        tokenizer=FakeTokenizer(),
    )
    assert len(chunks) >= 8
    for chunk in chunks:
        alunos = set(re.findall(r"aluno_0[1-8]", chunk.text))
        assert len(alunos) <= 1, f"Perfis misturados no mesmo chunk: {alunos}"


def test_schedule_mirror_subheadings_keep_activity_and_dates_in_same_chunk():
    md = (
        "# Minha Agenda e Rotina no Vezo\n"
        "- Hoje: Segunda-feira, 07/12/2026 (America/Sao_Paulo). Sono protegido: 22:00 às 06:00.\n\n"
        "## Próximos Compromissos da Agenda (a partir de Segunda-feira, 07/12/2026)\n"
        "### ENE0289 - Circuitos Polifásicos\n"
        "- ENE0289 - Circuitos Polifásicos (Aula, Presencial, Fixo): "
        "Terça-feira 08/12/2026 10:00–11:50; Quinta-feira 10/12/2026 10:00–11:50.\n"
        "### Atendimento do Professor – ENE0289\n"
        "- Atendimento do Professor – ENE0289 (Aula, Presencial, Fixo): "
        "Quarta-feira 09/12/2026 10:00–12:00.\n"
    )
    chunks = dividir_segmentos(
        [("p. 1", md)],
        task_type="texto",
        source="minha_agenda_vezo.txt",
        tokenizer=FakeTokenizer(),
    )
    circuitos_chunks = [
        c
        for c in chunks
        if "Circuitos Polifásicos" in c.text
        and "Terça-feira 08/12/2026 10:00–11:50" in c.text
    ]
    assert len(circuitos_chunks) == 1
    assert "Seção: ENE0289 - Circuitos Polifásicos" in circuitos_chunks[0].text
