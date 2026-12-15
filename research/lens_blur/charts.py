"""Analytical geometry for development only. No camera data or model predictions."""
from dataclasses import dataclass
import numpy as np


@dataclass
class Sheet:
    rgb: np.ndarray   # straight linear RGB
    alpha: np.ndarray
    z: np.ndarray     # affine inverse-depth surface


@dataclass
class Chart:
    name: str
    focus: float
    sheets: list     # far to near

    @property
    def scale(self):
        return .023*max(self.sheets[0].z.shape)

    def observed(self):
        back = self.sheets[0]
        image, depth = back.rgb.copy(), back.z.copy()
        instance = np.zeros(depth.shape, np.uint8)
        coverage = np.zeros_like(depth)
        for index, s in enumerate(self.sheets[1:], 1):
            image += (s.rgb-image)*s.alpha[..., None]
            np.copyto(image,s.rgb,where=(s.alpha==1)[...,None])
            # Front surface even at a partially covered pixel. Opacity is separate.
            hit = s.alpha > 0
            depth[hit] = s.z[hit]
            instance[hit] = index
            coverage += (1-coverage)*s.alpha
        return image, depth, coverage, instance


def charts(w=384, h=128):
    y, x = np.mgrid[:h, :w].astype('f')
    u, v = x/(w-1), y/(h-1)
    def sheet(rgb, a, z):
        return Sheet(np.broadcast_to(np.array(rgb, dtype='f'), (h, w, 3)).copy(),
                     np.broadcast_to(np.array(a, dtype='f'), (h, w)).copy(),
                     np.broadcast_to(np.array(z, dtype='f'), (h, w)).copy())

    t = .46+.19*np.cos(.97*x+.16*y)+.14*np.sin(.37*y)+.08*np.cos(2.1*x)
    grid = np.stack([t, .16+.41*t, .8-.59*t], -1)
    yield Chart('incline', .72, [sheet(grid, 1, .02+.78*u+.19*v)])
    lines = ((np.mod(x+1.2*y, 12)<2) | (np.mod(y, 9)<1)).astype('f')
    yield Chart('floor', .4, [sheet(.08+.8*lines[..., None], 1, .03+.94*v)])
    rail = (np.abs(x-.38*y-w*.33)<7) | (np.abs(x-.38*y-w*.55)<2.1)
    yield Chart('near-rail', .12, [sheet(grid, 1, .12), sheet([.9,.03,.02], rail, .95)])
    glow = (.04+.03*t)[..., None]*np.array([.4,.58,1])
    for dx, dy in ((-.16,.23), (.152,.52), (.19,.67), (.25,.72), (.14,.68)):
        glow[(x-(.5+dx)*w)**2+(y-dy*h)**2<5] = [.99,.71,.28]
    head = ((u-.5)/.15)**2+((v-.62)/.53)**2 < 1
    horn = (abs(abs(u-.5) - .08 - (.34-v)*.21) < .005) & (v<.4)
    strand = np.zeros_like(x)
    for i in range(7):
        center = .14*np.sin(.046*x+i*.18)+.48+.039*i
        a = np.clip(1-abs((v-center)*h), 0, 1)*((u>.56) & (u<.8-.018*i))
        strand = np.maximum(strand, a)
    alpha = np.maximum(head | horn, strand)
    yield Chart('white-antler', .84, [sheet(glow,1,.06), sheet([.9,.84,.79],alpha,.84)])
    yield Chart('backlit-strands', .84, [sheet(.39+.58*grid,1,.02),
                                         sheet([.035,.016,.04],alpha,.84)])
    glass = abs(np.hypot(x-.59*w,y-.5*h)-29)
    a = np.where(glass<1, 1., np.where(np.hypot(x-.59*w,y-.5*h)<29,.19,0.))
    yield Chart('transparent-frame', .13, [sheet(grid,1,.13),sheet([.04,.5,.63],a,.93)])
    yield Chart('overlap', .59, [sheet(grid,1,.08),sheet([.58,.09,.59],head,.59),
                                 sheet([.16,.55,.07],rail,.97)])
    yield Chart('night-edge', .88, [sheet(glow,1,.07),sheet([.15,.11,.08],head,.88)])
    yield Chart('night-spot', 1., [sheet(np.where(((x==w//2)&(y==h//2))[...,None],
                                                  [1.,.53,.21],0.),1,.12)])


def oracle(scene, n=36):
    """Square-pixel box samples. Integrate visibility on EACH aperture ray.

    An affine CoC gives p = s + a*r(s), hence s = p - a*r(p)/(1+a.grad r).
    Solve independently of the candidate renderer. Group equivalent integer
    shifts for planar surfaces only. No hidden RGB is shared with candidates.
    """
    h, w = scene.sheets[0].z.shape
    q = (np.arange(n)+.5)*2/n-1
    ax, ay = np.meshgrid(q, q)
    pupil = np.column_stack([ax.ravel(), ay.ravel()])
    pupil = pupil[(pupil**2).sum(axis=1)<=1]
    r = np.array([(s.z.astype('d')-scene.focus)*scene.scale for s in scene.sheets])
    planes = np.ptp(r,axis=(1,2)).max()<1.e-6
    total = np.zeros((h,w,3), 'd')
    vis = np.zeros_like(r)
    y, x = np.ogrid[:h,:w]
    if planes:
        shifts = np.rint(pupil[:,None,:]*r[None,:,0,0,None]).astype(int)
        rays, counts = np.unique(shifts, axis=0, return_counts=True)
    else:
        rays, counts = pupil, np.ones(len(pupil))
    for ray, count in zip(rays, counts):
        trans = np.full((h,w), float(count))
        for i in reversed(range(len(scene.sheets))):
            plane = scene.sheets[i]
            if planes:
                dx, dy = ray[i]
            else:
                a, b = ray
                t = r[i]/(1+a*(r[i,0,1]-r[i,0,0])+b*(r[i,1,0]-r[i,0,0]))
                dx, dy = np.rint(a*t).astype(int), np.rint(b*t).astype(int)
            address = np.clip(y-dy,0,h-1), np.clip(x-dx,0,w-1)
            weight = trans*plane.alpha[address]
            vis[i] += weight
            total += plane.rgb[address]*weight[...,None]
            trans -= weight
    return (total/len(pupil)).astype('f'), (vis/len(pupil)).astype('f'), len(pupil)
