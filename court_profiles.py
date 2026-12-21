from dataclasses import dataclass


@dataclass(frozen=True)
class CourtProfile:
    surface: str
    speed_label: str
    speed_tier: int  # 1 = bardzo wolny, 5 = bardzo szybki
    bounce: str
    summary: str
    serving_note: str


SURFACE_PROFILES: dict[str, CourtProfile] = {
    "Hard": CourtProfile(
        surface="Hard",
        speed_label="Średni / zmienny",
        speed_tier=3,
        bounce="Przewidywalny, średni",
        summary="Nawierzchnia twarda — tempo mocno zależy od mieszanki i hali.",
        serving_note="Dobra baza pod asy, ale w wolnych wariantach rośnie liczba wymian.",
    ),
    "Clay": CourtProfile(
        surface="Clay",
        speed_label="Wolny",
        speed_tier=1,
        bounce="Wysoki, zwalniający piłkę",
        summary="Mączka — najwięcej dłuższych wymian i najniższa premiowana szybkość serwisu.",
        serving_note="Zwykle mniej asów niż na trawie/szybkim hardzie; uwaga na DF przy ryzyku na 2. podaniu.",
    ),
    "Grass": CourtProfile(
        surface="Grass",
        speed_label="Szybki",
        speed_tier=5,
        bounce="Niski, śliski",
        summary="Trawa — krótkie wymiany i duża premiada dla mocnego pierwszego serwisu.",
        serving_note="Najwyższy potencjał na asy; mniejsza próba meczowa w archiwach (łatwiej o SKIP_LOW_SAMPLE).",
    ),
    "Carpet": CourtProfile(
        surface="Carpet",
        speed_label="Bardzo szybki",
        speed_tier=5,
        bounce="Niski, jednostajny",
        summary="Wykładzina / archiwalny kort halowy — bardzo mało czasu na return.",
        serving_note="Rzadka w nowszych bazach; traktuj z ostrożnością przy małym n.",
    ),
}

# Opcjonalne nadpisania dla konkretnych turniejów (dopasowanie po fragmencie nazwy)
TOURNAMENT_OVERRIDES: list[tuple[str, CourtProfile]] = [
    (
        "indoor",
        CourtProfile(
            surface="Hard",
            speed_label="Szybki (hala)",
            speed_tier=4,
            bounce="Średni, stabilny",
            summary="Kort twardy w hali — brak wiatru i słońca, bardziej powtarzalne warunki.",
            serving_note="Często wyższa kultura serwisu niż na otwartym betonie.",
        ),
    ),
]


def get_court_profile(surface: str | None, tournament: str | None = None) -> CourtProfile:
    surf_key = (surface or "Hard").strip().capitalize()
    t_lower = (tournament or "").strip().lower()

    for needle, override in TOURNAMENT_OVERRIDES:
        if needle in t_lower and override.surface.lower() == surf_key.lower():
            return override

    if surf_key in SURFACE_PROFILES:
        return SURFACE_PROFILES[surf_key]

    return CourtProfile(
        surface=surface or "Unknown",
        speed_label="Nieokreślona",
        speed_tier=3,
        bounce="Brak danych",
        summary="Brak profilu dla tej nawierzchni — wymagane ręczne uzupełnienie.",
        serving_note="Sprawdź próbę n i rozkład przed graniem linii.",
    )
