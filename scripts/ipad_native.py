"""Build what nobody ships for iOS yet: OpenCV's Python module and RawPy with LibRaw, for one iOS target.

    python scripts/ipad_native.py --target device|simulator-arm64|simulator-x86_64 --python Python.xcframework --out DIR

Experiment only. Runs on a Mac with Xcode. LibRaw is RawPy 0.28.0's own copy (0.22.2) with Huewright's X-Trans patch,
as in scripts/build_rawpy_mac.py; left out in this first try: OpenMP, LittleCMS, JasPer and libjpeg (lossy DNG, a few
old cameras). NumPy and Pillow come from PyPI, which has iOS wheels for them.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
OPENCV = '4.13.0'
RAWPY = ('https://files.pythonhosted.org/packages/84/17/d9b34cdf64b1377e4f9d070375674276a5f68954741849592eda81c67557/'
         'rawpy-0.28.0.tar.gz', '3176c865b786dfec4e54251759f98e5a00733035f1f256e8c09909c59b5353d2')
TARGETS = {     # sdk, architecture, folder of the xcframework, compiler triple, extension suffix, wheel platform
    'device': ('iphoneos', 'arm64', 'ios-arm64', 'arm64-apple-ios18.0', 'iphoneos'),
    'simulator-arm64': ('iphonesimulator', 'arm64', 'ios-arm64_x86_64-simulator',
                        'arm64-apple-ios18.0-simulator', 'iphonesimulator'),
    'simulator-x86_64': ('iphonesimulator', 'x86_64', 'ios-arm64_x86_64-simulator',
                         'x86_64-apple-ios18.0-simulator', 'iphonesimulator')}


def run(command, **options):
    print('+', ' '.join(map(str, command))[:400], flush=True)
    subprocess.run(list(map(str, command)), check=True, **options)


def fetch(url, sha256, folder):
    import hashlib
    path = folder / url.rsplit('/', 1)[1]
    if not path.exists():
        urllib.request.urlretrieve(url, path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        raise ValueError(f'{path.name} is not the pinned file')
    return path


def headers(slice_, arch):
    """Python's headers of the target (3.15 keeps one pyconfig.h per architecture beside the shared ones)."""
    found = [path for path in (slice_ / 'include').glob('python3.*')]
    return found[0]


def numpy_headers(wheel, work):
    with zipfile.ZipFile(wheel) as source:
        source.extractall(work / 'numpy')
    return work / 'numpy/numpy/_core/include'


def clang(sdk, triple, *, cxx=True):
    path = subprocess.check_output(['xcrun', '--sdk', sdk, '--show-sdk-path'], text=True).strip()
    return ['xcrun', '--sdk', sdk, 'clang++' if cxx else 'clang', '-target', triple, '-isysroot', path]


def build_rawpy(target, slice_, numpy_include, work, out):
    sdk, arch, _, triple, suffix = TARGETS[target]
    with tarfile.open(fetch(*RAWPY, work)) as source:
        source.extractall(work, filter='data')
    tree = work / 'rawpy-0.28.0'
    libraw = tree / 'external/LibRaw'
    patches = ROOT / 'scripts/patches'
    run(['patch', '-p1', '--forward', '-i', patches / 'libraw-0.22.2-xtrans-wavefront.patch'], cwd=libraw)
    run(['patch', '-p1', '--forward', '-i', patches / 'rawpy-0.28.0-open-file-nogil.patch'], cwd=tree)
    run([sys.executable, '-m', 'cython', '-3', '--cplus', 'rawpy/_rawpy.pyx', '-o', 'rawpy/_rawpy.cpp'], cwd=tree)
    base = libraw / 'src'
    sources = [path for path in sorted(base.rglob('*.cpp')) if not path.name.endswith('_ph.cpp')]
    objects = work / 'rawpy-objects'
    objects.mkdir(exist_ok=True)
    common = [*clang(sdk, triple), '-O3', '-fPIC', '-w', '-fvisibility=hidden']
    defines = ['-DLIBRAW_NODLL', '-DUSE_ZLIB', '-DNO_LCMS', '-DNO_JPEG', '-DNO_JASPER']

    def one(path):
        made = objects / (str(path.relative_to(tree)).replace('/', '_') + '.o')
        extra = (['-std=c++17', f'-I{headers(slice_, arch)}', f'-I{numpy_include}', f'-I{libraw / "libraw"}',
                  f'-I{libraw}', f'-I{tree / "rawpy"}', '-D_HAS_LIBRAW_CONFIG_H=0',
                  '-DNPY_NO_DEPRECATED_API=NPY_1_7_API_VERSION'] if path.name == '_rawpy.cpp' else
                 ['-std=c++14', f'-I{libraw}'])
        subprocess.run([*map(str, common), *defines, *extra, '-c', str(path), '-o', str(made)], check=True)
        return made
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        made = list(pool.map(one, [*sources, tree / 'rawpy/_rawpy.cpp']))
    package = out / 'rawpy'
    package.mkdir(parents=True, exist_ok=True)
    for name in ('__init__.py', '_version.py', 'enhance.py'):
        shutil.copy2(tree / 'rawpy' / name, package / name)
    library = package / f'_rawpy.cpython-315-{suffix}.so'
    run([*clang(sdk, triple), '-bundle', *made, '-F', slice_, '-framework', 'Python', '-lz', '-o', library])
    print('rawpy', library.stat().st_size, flush=True)


# Apple's MacTypes.h, which comes in with the system headers, has types named Size, Rect, Point and Ptr of its own;
# OpenCV's Python module says `using namespace cv`. Read that header first, with its names changed.
APPLE_NAMES = '''#pragma once
#define Size AppleSize
#define Rect AppleRect
#define Point ApplePoint
#define Ptr ApplePtr
#include <MacTypes.h>
#undef Size
#undef Rect
#undef Point
#undef Ptr
'''


def build_opencv(target, slice_, numpy_include, work, out):
    sdk, arch, _, triple, suffix = TARGETS[target]
    names = work / 'apple_names.h'
    if not names.exists():
        names.write_text(APPLE_NAMES, encoding='ascii')
    tree = work / 'opencv'
    if not tree.exists():
        run(['git', 'clone', '-q', '--depth', '1', '--branch', OPENCV, 'https://github.com/opencv/opencv.git', tree])
        # (old dates: objects kept from an earlier run stay valid)
        run(['find', tree, names, '-exec', 'touch', '-t', '202601010000', '{}', '+'])
    objects = work / 'opencv-build'
    # DLPack's header is not on the module's path in a cross build; given like this it is no change of the flags.
    env = {**os.environ, 'CPLUS_INCLUDE_PATH': str(tree / '3rdparty/dlpack/include')}
    off = ('OPENCL', 'TBB', 'IPP', 'FFMPEG', 'GSTREAMER', 'ITT', 'EIGEN', 'LAPACK', 'PROTOBUF_UPDATE', 'WEBP', 'TIFF',
           'OPENJPEG', 'JASPER', 'OPENEXR', 'AVIF', 'ADE', 'VULKAN', 'AVFOUNDATION', 'CAP_IOS', 'IMGCODEC_HDR',
           'IMGCODEC_SUNRASTER', 'IMGCODEC_PXM', 'IMGCODEC_PFM', 'IMGCODEC_GIF', 'FLATBUFFERS', 'QUIRC')
    run(['cmake', '-S', tree, '-B', objects, '-G', 'Unix Makefiles', '-DCMAKE_BUILD_TYPE=Release',
         '-DCMAKE_SYSTEM_NAME=iOS', f'-DCMAKE_SYSTEM_PROCESSOR={arch}', f'-DCMAKE_OSX_SYSROOT={sdk}',
         f'-DCMAKE_OSX_ARCHITECTURES={arch}', '-DCMAKE_OSX_DEPLOYMENT_TARGET=18.0', '-DBUILD_SHARED_LIBS=OFF',
         '-DBUILD_LIST=core,imgproc,imgcodecs,video,photo,calib3d,features2d,flann,dnn,objdetect,python3',
         *(f'-DWITH_{name}=OFF' for name in off), '-DBUILD_PNG=ON', '-DBUILD_JPEG=ON', '-DBUILD_ZLIB=OFF',
         '-DBUILD_TESTS=OFF', '-DBUILD_PERF_TESTS=OFF', '-DBUILD_EXAMPLES=OFF', '-DBUILD_opencv_apps=OFF',
         '-DBUILD_DOCS=OFF', '-DBUILD_JAVA=OFF', '-DBUILD_opencv_python2=OFF', '-DBUILD_opencv_python3=ON',
         '-DOPENCV_ENABLE_NONFREE=OFF', f'-DCMAKE_CXX_FLAGS=-include {names} -ferror-limit=0',
         '-DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY',
         f'-DPYTHON_DEFAULT_EXECUTABLE={sys.executable}', f'-DPYTHON3_EXECUTABLE={sys.executable}',
         f'-DPYTHON3_INCLUDE_PATH={headers(slice_, arch)}', f'-DPYTHON3_INCLUDE_DIR={headers(slice_, arch)}',
         f'-DPYTHON3_LIBRARIES={slice_ / "Python.framework/Python"}',
         f'-DPYTHON3_LIBRARY={slice_ / "Python.framework/Python"}',
         f'-DPYTHON3_NUMPY_INCLUDE_DIRS={numpy_include}', '-DPYTHON3_LIMITED_API=OFF',
         '-DOPENCV_PYTHON_SKIP_DETECTION=ON', '-DPYTHON3INTERP_FOUND=ON', '-DPYTHON3LIBS_FOUND=ON',
         '-DPYTHON3_VERSION_STRING=3.15.0', '-DPYTHON3_VERSION_MAJOR=3', '-DPYTHON3_VERSION_MINOR=15',
         f'-DOPENCV_PYTHON3_INSTALL_PATH=python', '-DPYTHON3_PACKAGES_PATH=python', '-DCMAKE_POLICY_VERSION_MINIMUM=3.5'])
    # Checks that cannot link (CMAKE_TRY_COMPILE_TARGET_TYPE) let options of the GNU linker through.
    link = objects / 'modules/python3/CMakeFiles/opencv_python3.dir/link.txt'
    words = [word for word in link.read_text().split(' ') if not word.startswith('-Wl,--')]
    text = ' '.join(words).rstrip('\n')
    if 'Python.framework' not in text:
        text += f' -F{slice_} -framework Python'
    link.write_text(text + '\n')
    print('link', text[:300], '...', text[-900:], flush=True)
    run(['cmake', '--build', objects, '--target', 'opencv_python3', '--parallel', str(os.cpu_count())], env=env)
    made = sorted([*objects.rglob('cv2*.so'), *objects.rglob('cv2*.dylib'), *objects.rglob('cv2*.bundle')])
    print('made', made, flush=True)
    shutil.copy2(made[0], out / f'cv2.cpython-315-{suffix}.so')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--target', choices=TARGETS, required=True)
    parser.add_argument('--python', type=Path, required=True)
    parser.add_argument('--numpy', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--work', type=Path, default=Path('native-work'))
    parser.add_argument('--only', choices=('rawpy', 'opencv'))
    options = parser.parse_args()
    options.out = options.out.resolve()
    options.work = options.work.resolve()
    options.out.mkdir(parents=True, exist_ok=True)
    options.work.mkdir(parents=True, exist_ok=True)
    piece = options.python.resolve() / TARGETS[options.target][2]
    include = numpy_headers(options.numpy, options.work)
    for name, build in (('rawpy', build_rawpy), ('opencv', build_opencv)):
        if options.only in (None, name):
            build(options.target, piece, include, options.work, options.out)
