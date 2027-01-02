// Functions torch-sys 0.26 wraps and PyTorch 2.14 no longer has; nothing here calls them.
#pragma once
#include <torch/torch.h>
namespace torch {
inline at::Tensor cholesky(const at::Tensor &a, bool upper) { return at::linalg_cholesky(a, upper); }
inline at::Tensor &cholesky_out(at::Tensor &out, const at::Tensor &a, bool upper) { return at::linalg_cholesky_out(out, a, upper); }
inline std::tuple<at::Tensor, at::Tensor> qr(const at::Tensor &a, bool some) { return at::linalg_qr(a, some ? "reduced" : "complete"); }
inline std::tuple<at::Tensor &, at::Tensor &> qr_out(at::Tensor &q, at::Tensor &r, const at::Tensor &a, bool some) {
  return at::linalg_qr_out(q, r, a, some ? "reduced" : "complete");
}
} // namespace torch
