/* Unpacks the sensor's data of a RAW file that LibRaw 0.22.2 cannot: Sony's Compressed and Compressed HQ (A7 V) and
 * Nikon's High Efficiency and High Efficiency* (3.0.1).
 *
 *     raw_unpack < photo.nef > sensor
 *
 * reads the whole file from its standard input and writes one line of JSON (what the data are) and then the sensor's
 * data, row by row, as little-endian 16-bit numbers. The exit code says what happened: 0 all is written, 2 not a RAW
 * file this LibRaw opens, 3 one in another packing (those are RawPy's business: nothing is decoded), 4 its data are
 * damaged, 5 the reader has gone, 6 its data made the decoder crash. `raw_unpack --version` names the LibRaw it was
 * built with.
 *
 * It is a program of its own and not a library, because the decoders are a development version's (the commit is pinned
 * in scripts/build_raw_unpack.py) and read whatever a file holds: a crash ends this program and not the editor, and
 * the second LibRaw never shares a process with RawPy's. It opens no file and starts nothing.
 *
 * Copyright 2026 Huewright. The decoders are LibRaw's (LGPL 2.1 or CDDL 1.0), unchanged. */
#include "libraw/libraw.h"

#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <exception>
#include <vector>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#include <process.h>
#include <windows.h>
#else
#include <sys/resource.h>
#include <unistd.h>
#endif

static const size_t LARGEST = size_t(1) << 30;      // of a file, in bytes

/* A crash ends the program at once and quietly: no dialog, no crash report of the system's. A damaged Nikon file can
 * do it (a slice height of 0 in its header is divided by). */
static void crashed(int) { _exit(6); }
#ifdef _WIN32
static LONG WINAPI fault(EXCEPTION_POINTERS *) { _exit(6); }    // (a division by zero is no signal there)
#endif

/* And no file written, and an end to an endless loop. */
static void confine() {
    for (int which : {SIGSEGV, SIGFPE, SIGILL, SIGABRT}) signal(which, crashed);
#ifdef _WIN32
    SetUnhandledExceptionFilter(fault);
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX);
    _set_error_mode(_OUT_TO_STDERR);
    _set_abort_behavior(0, _WRITE_ABORT_MSG | _CALL_REPORTFAULT);
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
#else
    signal(SIGBUS, crashed);
    const struct { int what; rlim_t most; } limits[] = {{RLIMIT_CORE, 0}, {RLIMIT_FSIZE, 0}, {RLIMIT_CPU, 120}};
    for (auto &limit : limits) {
        struct rlimit both = {limit.most, limit.most};
        setrlimit(limit.what, &both);
    }
#endif
}

static bool read_all(std::vector<char> &file) {
    size_t length = 0;
    file.resize(size_t(1) << 26);
    for (;;) {
        length += fread(file.data() + length, 1, file.size() - length, stdin);
        if (length < file.size()) break;
        if (length >= LARGEST) return false;
        file.resize(length * 2);
    }
    file.resize(length);
    return length > 0 && !ferror(stdin);
}

static void quiet(void *, const char *, const INT64) {}

static int unpack() {
    std::vector<char> file;
    if (!read_all(file)) return 2;
    LibRaw raw;
    raw.set_dataerror_handler(quiet, nullptr);      // (they are counted; the default one writes a line for each)
    if (raw.open_buffer(file.data(), file.size()) != LIBRAW_SUCCESS) return 2;
    libraw_decoder_info_t decoder = {};
    if (raw.get_decoder_info(&decoder) != LIBRAW_SUCCESS || !decoder.decoder_name
        || (strcmp(decoder.decoder_name, "sony_arw6_load_raw()") && strcmp(decoder.decoder_name, "nikon_he_load_raw()")))
        return 3;
    if (raw.unpack() != LIBRAW_SUCCESS || raw.error_count() || !raw.imgdata.rawdata.raw_image) return 4;
    const libraw_image_sizes_t &sizes = raw.imgdata.sizes;
    const libraw_colordata_t &colour = raw.imgdata.color;
    printf("{\"width\": %u, \"height\": %u, \"black\": %u, \"white\": %u, \"decoder\": \"%s\"}\n",
           unsigned(sizes.raw_width), unsigned(sizes.raw_height), colour.black, colour.maximum, decoder.decoder_name);
    for (size_t row = 0; row < sizes.raw_height; ++row)
        if (fwrite(raw.imgdata.rawdata.raw_image + row * (sizes.raw_pitch / 2), 2, sizes.raw_width, stdout) != sizes.raw_width)
            return 5;
    return fflush(stdout) ? 5 : 0;
}

int main(int count, char **words) {
    if (count == 2 && !strcmp(words[1], "--version")) {
        printf("{\"libraw\": \"%s\", \"commit\": \"%s\"}\n", LibRaw::version(), LIBRAW_COMMIT);
        return 0;
    }
    confine();
    try {
        return unpack();
    } catch (const std::exception &) {      // out of memory
        return 4;
    }
}
