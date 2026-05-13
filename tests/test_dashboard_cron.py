"""Tests des helpers de la boucle cron dashboard (resync quotidien + récap mensuel).

On teste seulement les fonctions pures de timing — les boucles infinies
elles-mêmes sont validées par leur structure simple et l'usage en prod.
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from src.dashboard.cron import _is_recap_window, _seconds_until_next_daily_resync

MONTREAL = ZoneInfo("America/Montreal")


def test_seconds_until_next_daily_resync_before_6h() -> None:
    # Il est 5h UTC → prochaine fenêtre 6h UTC dans 1h.
    now = datetime(2026, 5, 8, 5, 0, 0, tzinfo=UTC)
    assert _seconds_until_next_daily_resync(now) == 3600


def test_seconds_until_next_daily_resync_after_6h() -> None:
    # Il est 14h UTC → prochaine fenêtre 6h UTC le lendemain.
    now = datetime(2026, 5, 8, 14, 0, 0, tzinfo=UTC)
    expected = (24 - 14 + 6) * 3600
    assert _seconds_until_next_daily_resync(now) == expected


def test_seconds_until_next_daily_resync_at_exactly_6h() -> None:
    # À 6h pile → 24h jusqu'à la prochaine pour ne pas tirer 2 fois.
    now = datetime(2026, 5, 8, 6, 0, 0, tzinfo=UTC)
    assert _seconds_until_next_daily_resync(now) == 24 * 3600


def test_recap_window_inside_window_on_j_minus_1_end_of_month() -> None:
    # 30 mai 2026 à 19h Montréal : on est bien à J-1 du 31 mai (dernier jour),
    # et 18 ≤ 19 < 20 → True.
    now = datetime(2026, 5, 30, 19, 0, 0, tzinfo=MONTREAL)
    assert _is_recap_window(now) is True


def test_recap_window_too_early_in_the_day() -> None:
    # J-1 fin de mois mais 17h Montréal → False.
    now = datetime(2026, 5, 30, 17, 30, 0, tzinfo=MONTREAL)
    assert _is_recap_window(now) is False


def test_recap_window_too_late_in_the_day() -> None:
    # J-1 fin de mois mais 20h pile → False (on s'arrête strictement avant 20h).
    now = datetime(2026, 5, 30, 20, 0, 0, tzinfo=MONTREAL)
    assert _is_recap_window(now) is False


def test_recap_window_wrong_day_of_month() -> None:
    # 15 mai 2026 (mi-mois) à 19h → False.
    now = datetime(2026, 5, 15, 19, 0, 0, tzinfo=MONTREAL)
    assert _is_recap_window(now) is False


def test_recap_window_february_28_in_non_leap_year() -> None:
    # 27 février 2026 (J-1 du 28 dernier jour) à 19h → True.
    # 2026 n'est pas bissextile, donc le dernier jour de février = 28.
    now = datetime(2026, 2, 27, 19, 0, 0, tzinfo=MONTREAL)
    assert _is_recap_window(now) is True


def test_recap_window_february_28_in_leap_year_is_not_j_minus_1() -> None:
    # 2024 bissextile : J-1 fin de février = 28 (pas 27), donc 27 fév à 19h → False.
    now = datetime(2024, 2, 27, 19, 0, 0, tzinfo=MONTREAL)
    assert _is_recap_window(now) is False
    # 28 fév 2024 à 19h → True (J-1 du 29).
    now = datetime(2024, 2, 28, 19, 0, 0, tzinfo=MONTREAL)
    assert _is_recap_window(now) is True


def test_recap_window_december_30() -> None:
    # 30 décembre à 19h → True (J-1 du 31 décembre).
    now = datetime(2026, 12, 30, 19, 0, 0, tzinfo=MONTREAL)
    assert _is_recap_window(now) is True
