"""Isolate two LibRaw 0.22.2 scheduling hypotheses, without installing or shipping a modified library."""
import argparse
from pathlib import Path
import os
from tempfile import TemporaryDirectory
from time import perf_counter
import json
import subprocess as sp
import numpy as np

from .repeat import compare, digest, file_hash
from scripts.fetch_raw_qa import FIXTURES

PIN = 'b93f6e45c194f5df9b02a43b1af9a54b4f41f33f'
FLAGS = ['-O2','-fopenmp','-I.','-DUSE_ZLIB']


def build(root, temp):
    if sp.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip()!=PIN:
        raise ValueError('Use pinned LibRaw git checkout')
    sp.run(['git','diff','--exit-code','HEAD','--','src','libraw','internal','Makefile.dist'],cwd=root,check=True)
    sp.run(['make','-j3','-f','Makefile.dist','lib/libraw_r.a','CFLAGS='+' '.join(FLAGS)],cwd=root,check=True)
    raw = root/'src/preprocessing/raw2image.cpp'
    xt = root/'src/demosaic/xtrans_demosaic.cpp'
    before, after = raw.read_text().split('void LibRaw::copy_bayer(')
    paired = before+'void LibRaw::copy_bayer('+after.replace('schedule(dynamic)','schedule(dynamic,2)',1)
    # Keep both source rows of a 2x2 group on one thread. Compare full-size
    # interpolation separately with immutable pre-interpolation tile reads.
    before, after = xt.read_text().split('  char** buffers = malloc_omp_buffers')
    changed = after.replace('shared(dir)', 'shared(dir, frozen)')
    changed = changed.replace('image[row * width + col]', 'frozen[row * width + col]')
    changed = changed.replace('= image + row * width + col;', '= frozen + row * width + col;')
    if changed.count('frozen')!=4 or paired==raw.read_text():
        raise RuntimeError('Unexpected source layout')
    snapshot = '#include <memory>\n'+before+"""
    std::unique_ptr<ushort[][4]> storage(new ushort[size_t(width)*height][4]);
    auto frozen = storage.get();
    memcpy(frozen, image, sizeof(*frozen)*size_t(width)*height);
    char** buffers = malloc_omp_buffers"""+changed
    # Adjacent tile halos overlap. In serial order the west, north-west,
    # north and north-east tiles have already written. A 2*row+col wave
    # lets those four finish first while non-neighbors run in parallel.
    wavefront = xt.read_text()
    pragma = '# pragma omp parallel for schedule(dynamic)'
    wavefront = wavefront.replace(pragma, '''#endif
    const int step = LIBRAW_AHD_TILE - 16;
    for (int wave=0; wave<=2*((height-23)/step)+(width-23)/step; ++wave) {
#if defined(LIBRAW_USE_OPENMP)
# pragma omp parallel for schedule(dynamic) firstprivate(wave, step)''',1)
    wavefront = wavefront.replace('int mrow = MIN(top', '''if ((left-3)/step + 2*((top-3)/step) != wave) continue;
            int mrow = MIN(top''',1)
    wavefront = wavefront.replace('    free_omp_buffers(', '    } // wave barrier\n    free_omp_buffers(',1)
    for label, extra, include in [('stock','',root), ('rowpairs',paired,raw.parent),
                                  ('snapshot',snapshot,xt.parent),('wavefront',wavefront,xt.parent)]:
        cmd = ['g++', *FLAGS, '-I'+str(include), str(Path(__file__).with_name('libraw_probe.cpp').resolve())]
        if extra:
            source = temp/(label+'.cpp')
            source.write_text(extra)
            cmd.append(str(source))
        sp.run(cmd+['lib/libraw_r.a','-lz','-o',str(temp/label)],check=True,cwd=root)


def trial(temp, label, raw, half, omp):
    start = perf_counter()
    result = sp.check_output([str(temp/label),str(raw),str(int(half))],
                             env=dict(os.environ, OMP_NUM_THREADS=str(omp), OMP_DYNAMIC='FALSE'))
    scale = 2 if half else 1
    img = np.frombuffer(result,np.uint16).reshape(5178//scale,7752//scale,3)
    return img, round(perf_counter()-start,4)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('checkout',type=Path)
    p.add_argument('raw',type=Path)
    p.add_argument('report',type=Path)
    args = p.parse_args()
    if file_hash(args.raw)!=FIXTURES[0][-1] or args.report.exists():
        p.error('Require a pinned X-T5 RAF and fresh output')
    report = dict(libraw=PIN, source_sha256=FIXTURES[0][-1], flags=FLAGS,
                  compiler=sp.check_output(['g++','--version'],text=True).splitlines()[0], runs=[])
    with TemporaryDirectory() as td:
        temp = Path(td)
        build(args.checkout.resolve(),temp)
        for half, tweak in [(True,'rowpairs'),(False,'snapshot')]:
            baseline,seconds = trial(temp,'stock',args.raw,half,1)
            result = dict(half_size=half, stock_omp1=digest(baseline), seconds_omp1=seconds, groups={})
            for variant in (('stock',tweak) if half else ('stock',tweak,'wavefront')):
                samples = []
                for _ in range(3):
                    img,seconds = trial(temp,variant,args.raw,half,4)
                    samples.append(dict(hash=digest(img),seconds=seconds,vs_one=compare(baseline,img)))
                    del img
                result['groups'][variant]=samples
                print(half,variant,[s['hash'][:10] for s in samples],flush=True)
            report['runs'].append(result)
            del baseline
    if file_hash(args.raw)!=report['source_sha256']:
        raise ValueError('Fixture changed')
    with args.report.open('x') as f:
        json.dump(report,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    main()
