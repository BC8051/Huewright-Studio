"""Opt-in research boundary. No implicit gamma, resampling, clipping or precision promotion."""
from dataclasses import dataclass
from enum import Enum
import numpy as np
from tone_relay.color import srgb_to_linear, linear_to_srgb, to_u16
from tone_relay.raw_engine import Scene


class Domain(Enum):
    SCENE = 'relative scene-linear sRGB primaries D65'
    DISPLAY = 'display-linear sRGB D65'
    ENCODED = 'sRGB transfer D65'


@dataclass(frozen=True)
class Frame:
    rgb: np.ndarray
    domain: Domain
    history: tuple[str, ...]

    def __post_init__(self):
        a = self.rgb
        if not isinstance(self.domain, Domain) or not self.history:
            raise ValueError('Missing color domain or provenance')
        if a.dtype != np.float32 or a.ndim != 3 or a.shape[-1] != 3 or not a.size:
            raise ValueError('Expected nonempty FP32 RGB')
        if not np.isfinite(a).all():
            raise ValueError('Non-finite RGB')
        if self.domain != Domain.SCENE and (a.min() < 0 or a.max() > 1):
            raise ValueError('Explicit SDR tone/gamut mapping required')

    @classmethod
    def from_raw(cls, scene: Scene):
        diag = scene.diagnostics
        if diag.fallback or not diag.method.startswith('FP32 '):
            raise ValueError('Requires native mosaic FP32, no Legacy or quantized intermediate')
        return cls(scene.rgb, Domain.SCENE, (diag.method, '2.2 black floor, As Shot or explicit WB',))

    @classmethod
    def from_render(cls, rgb):
        if rgb.dtype != np.uint16:
            raise ValueError('Expected encoded sRGB16')
        return cls(rgb.astype(np.float32)/65535, Domain.ENCODED, ('rendered sRGB16',))

    def _require(self, domain):
        if self.domain != domain:
            raise ValueError(f'Expected {domain.value}')

    def expose(self, ev):
        self._require(Domain.SCENE)
        if not np.isfinite(ev) or not -20 <= ev <= 20:
            raise ValueError('Invalid research EV')
        return Frame(self.rgb*np.exp2(np.float32(ev)), self.domain, self.history+(f'{ev} EV',))

    def map_sdr(self):
        """Simple positive-channel shoulder for testing the boundary only."""
        self._require(Domain.SCENE)
        x = np.maximum(self.rgb, 0.)
        return Frame(x/(1+x), Domain.DISPLAY, self.history+('negative floor, channel shoulder',))

    def decode_transfer(self):
        self._require(Domain.ENCODED)
        return Frame(srgb_to_linear(self.rgb), Domain.DISPLAY, self.history+('inverse sRGB',))

    def encode_transfer(self):
        self._require(Domain.DISPLAY)
        return Frame(linear_to_srgb(self.rgb), Domain.ENCODED, self.history+('sRGB',))

    def rgb16(self):
        self._require(Domain.ENCODED)
        return to_u16(self.rgb)
