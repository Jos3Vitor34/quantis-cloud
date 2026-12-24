"""The figures read in the model's prose, by language (specs/domain.md section 2.5)."""

import math

import pytest

from app.schemas.text import ProseLanguage
from app.services.prose_guard import prose_figures, unverified_figures

UNREADABLE = "unreadable"


def read(text: str, language: ProseLanguage) -> list[float | str]:
    """The figures of the text, scaled, in order of size; a figure in another format apart."""
    values = [figure.value * (figure.scale or 1) for figure in prose_figures(text, language)]
    figures: list[float | str] = sorted(value for value in values if not math.isnan(value))
    return figures + [UNREADABLE for value in values if math.isnan(value)]


def refused(text: str, language: ProseLanguage, *, allowed: tuple[float, ...] = ()) -> list[str]:
    figures = unverified_figures([text], allowed=allowed, exempt=frozenset(), language=language)
    return [figure.literal for figure in figures]


@pytest.mark.parametrize(
    ("text", "figures"),
    [
        ("A exposição é de US$ 143.000.", [143_000.0]),
        ("A exposição é de 143.000,00 dólares.", [143_000.0]),
        ("Um pagamento de R$ 1.245,80 na linha 55.", [55.0, 1245.8]),
        ("O estorno foi de R$ -1.245,80.", [1245.8]),
        ("São 1500 lançamentos.", [1500.0]),
        ("Cerca de R$ 45 mil em aberto.", [45_000.0]),
        ("Cerca de R$ 45mil em aberto.", [45_000.0]),
        ("Cerca de R$ 1,2 milhão em aberto.", [1_200_000.0]),
        ("Cerca de R$ 1,2 mi em aberto.", [1_200_000.0]),
        ("Cerca de R$ 1,2mi em aberto.", [1_200_000.0]),
        ("Cerca de 2 milhões em aberto.", [2_000_000.0]),
        ("Cerca de 1 milha\u0303o em aberto.", [1_000_000.0]),
        ("Cerca de R$ 3 bilhões em aberto.", [3e9]),
        ("Cerca de R$ 3 bi em aberto.", [3e9]),
        ("Cerca de R$ 1 trilhão em aberto.", [1e12]),
        ("Cerca de R$ 143K em aberto.", [143_000.0]),
        ("Cerca de R$ 1,2M ou US$ 1,5MM.", [1_200_000.0, 1_500_000.0]),
        ("Cerca de R$ 15m em aberto.", [15_000_000.0]),
        ("A parcela é de 45,5% do total.", [45.5]),
        ("As linhas 50 a 100 e 120-130.", [50.0, 100.0, 120.0, 130.0]),
        ("De US$ 900.000-US$ 45.000 no razão.", [45_000.0, 900_000.0]),
        ("Os 5.555-lançamentos do lote.", [5555.0]),
        # Not a horizon: a number that is no usual one, money, no unit, or no such date.
        ("Entre 777 a 180 dias.", [180.0, 777.0]),
        ("De R$ 45 a 180 dias.", [45.0, 180.0]),
        ("As linhas 45 a 180.", [45.0, 180.0]),
        ("Vence em 45/13/2026.", [13.0, 45.0, 2026.0]),
        ("Os pagamentos de 2027.", [2027.0]),
    ],
)
def test_the_figures_of_portuguese_prose(text: str, figures: list[float]) -> None:
    assert read(text, "pt-BR") == pytest.approx(figures)


@pytest.mark.parametrize(
    "text",
    [
        "Resolva em 180 dias.",
        "Responda em até 15 minutos.",
        "Revise em 45 a 180 dias.",
        "Revise em 45/180 dias.",
        "Responda em 15 a 30 min.",
        "Responda em 5 a 15 dias.",
        "Responda em 24 h, ou 15m.",
        "O exercício de 2026.",
        "O exercício fiscal de 2026.",
        "O exercício social 2025-2026.",
        "O ano fiscal de 2025/2026.",
        "O ano-calendário 2026.",
        "O AF 2026, o EF2026 e o FY2026.",
        "Os controles do Nível 2B e da Camada 2B.",
        "A Seção 3K, o Anexo 2M e o Apêndice 1B.",
        "A Fase 1B, a Etapa 2M e o Tier 1B.",
        "A fatura vence em 31/12/2026.",
        "A fatura venceu em 2026-12-31.",
        "A fatura INV-20419, do fornecedor V2049.",
        "A versão 3.1.4 do razão.",
        "O CNPJ 12.345.678/0001-95 e o CPF 123.456.789-09.",
    ],
)
def test_what_is_no_figure_in_portuguese_prose(text: str) -> None:
    assert refused(text, "pt-BR") == []


@pytest.mark.parametrize(
    ("text", "literal"),
    [
        ("Um pagamento de US$ 1,245.80.", "1,245.80"),
        ("Um pagamento de 1245.80.", "1245.80"),
        ("Uma parcela de 45.5% do total.", "45.5"),
        ("Um valor p de 0.003.", "0.003"),
        ("Um valor p de 0.123.", "0.123"),
        ("Cerca de 1.2 milhão.", "1.2"),
        ("Cerca de US$ 1,245,800.", "1,245,800"),
        ("Cerca de US$ 1.2M.", "1.2"),
    ],
)
def test_an_english_figure_in_portuguese_prose_is_refused(text: str, literal: str) -> None:
    assert refused(text, "pt-BR", allowed=(1245.8, 45.5, 0.003, 0.123, 1.2e6)) == [literal]


@pytest.mark.parametrize(
    ("language", "text"),
    [
        # 10, 100, 12.5 and 55 pass as phrasing, as a Benford share or as a row number.
        ("pt-BR", "Um pagamento de US$ 10,000."),
        ("pt-BR", "Um pagamento de US$ 100,000."),
        ("pt-BR", "Um pagamento de US$ 12,500."),
        ("pt-BR", "Um pagamento de US$ 55,000."),
        ("pt-BR", "Um pagamento de US$ 55,007."),
        ("en", "A payment of R$ 10.000."),
        ("en", "A payment of R$ 100.000."),
        ("en", "A payment of R$ 12.500."),
        ("en", "A payment of R$ 55.000."),
        ("en", "A payment of R$ 55.007."),
    ],
)
def test_thousands_of_the_other_format_are_not_read_as_a_small_figure(
    language: ProseLanguage, text: str
) -> None:
    assert len(refused(text, language, allowed=(55.0,))) == 1


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("en", "Chi-square is 15.507, the first digit leads 30.103% and the p-value is 0.000."),
        ("pt-BR", "O qui-quadrado é 15,507, o dígito lidera 30,103% e o valor p é 0,000."),
    ],
)
def test_a_figure_with_three_decimals_is_checked_to_the_third(
    language: ProseLanguage, text: str
) -> None:
    assert refused(text, language, allowed=(15.507, 30.103, 0.0)) == []


def test_cnpj_and_cpf_are_no_figures_in_english_prose_either() -> None:
    text = "The entries of 12.345.678/0001-95 and of 123.456.789-09 need review."

    assert refused(text, "en") == []


@pytest.mark.parametrize(
    ("language", "text"),
    [("en", "About $5million is open."), ("pt-BR", "Cerca de R$ 5milhões em aberto.")],
)
def test_a_magnitude_glued_to_its_number_is_read(language: ProseLanguage, text: str) -> None:
    assert read(text, language) == [5_000_000.0]


def test_each_language_reads_its_own_format() -> None:
    allowed = (143_000.0, 1245.8)

    assert refused("The exposure is $143,000 and $1,245.80.", "en", allowed=allowed) == []
    assert refused("A exposição é de 143.000 e 1.245,80.", "pt-BR", allowed=allowed) == []
    assert refused("The exposure is $143.000 and $1.245,80.", "en", allowed=allowed) == [
        "143.000",
        "1.245,80",
    ]
    assert refused("A exposição é de 143,000 e 1,245.80.", "pt-BR", allowed=allowed) == [
        "143,000",
        "1,245.80",
    ]
