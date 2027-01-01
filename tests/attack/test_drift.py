import pytest

pytestmark = pytest.mark.real_coverage


def test_progressive_sync_loss(scan):
    # Picture flashes each second; the matching beeps slip 100 ms per beat.
    scan(picture="color=blue:s=128x96:r=20:d=6,drawbox=c=white:t=fill:enable='lt(mod(t,1),0.1)'",
         audio="0.2*sin(2*PI*440*t)*lt(mod(t,1.1),0.1)")
