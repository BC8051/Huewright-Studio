// Diagnostic only, linear ProPhoto RGB16 to stdout. A single pinned RAF per process.
#include "libraw/libraw.h"
#include <omp.h>
#include <cstdio>
#include <cstdlib>
int main(int argc, char **argv) {
    if (argc != 3) return 2;
    LibRaw raw;
    auto &p = raw.imgdata.params;
    p.half_size = std::atoi(argv[2]);
    p.use_camera_wb = 1;
    p.no_auto_bright = 1;
    p.highlight = 2;
    p.output_color = 4;
    p.output_bps = 16;
    p.gamm[0] = p.gamm[1] = 1;
    if (raw.open_file(argv[1]) || raw.unpack() || raw.dcraw_process()) return 3;
    auto *img = raw.dcraw_make_mem_image();
    if (!img || img->colors != 3 || img->bits != 16) return 4;
    const auto count = std::fwrite(img->data, 1, img->data_size, stdout);
    bool ok = count == img->data_size;
    LibRaw::dcraw_clear_mem(img);
    return ok ? 0 : 5;
}
