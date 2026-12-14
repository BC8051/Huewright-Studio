#include "tonerelay/compat_highlight.hpp"
#include <pybind11/pybind11.h>
namespace py = pybind11;
void bind_viewer_session(py::module_&);

PYBIND11_MODULE(_tonerelay_raw, m) {
    m.def("set_studio_filter_threads", &tr::set_studio_filter_threads);
    m.def("studio_highlight_available", &tr::studio_highlight_available);
    bind_viewer_session(m);
}
