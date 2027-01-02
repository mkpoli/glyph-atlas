//! Keep libtorch_cuda: it registers the GPU kernels but is not called by name, so the linker would drop it.
fn main() {
    let torch = std::env::var("TORCH_LIB").expect("TORCH_LIB is not set: run build.sh");
    println!("cargo:rerun-if-env-changed=TORCH_LIB");
    for argument in [format!("-L{torch}"), "-Wl,--no-as-needed".into(), "-ltorch_cuda".into(), "-Wl,--as-needed".into()] {
        println!("cargo:rustc-link-arg={argument}");
    }
}
