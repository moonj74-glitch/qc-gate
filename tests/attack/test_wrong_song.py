import pytest

pytestmark = pytest.mark.real_coverage


def test_other_melody_same_rhythm(scan):
    # Opposite contours, no shared notes in any band. Same amplitude accents.
    def tune(pitch, bass, high):
        return ("(0.08+0.05*sin(2*PI*1.25*t)+0.02*cos(2*PI*3*t))*"
                f"(sin(2*PI*({pitch})*t)+0.5*sin(2*PI*{bass}*t)+0.5*sin(2*PI*{high}*t))")

    scan(master=tune("400+40*floor(t)", 100, 3000), audio=tune("800-30*floor(t)", 130, 3700))
