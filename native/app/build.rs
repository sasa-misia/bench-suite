//! Compiles the window (ui/app.slint) into Rust code.

fn main() {
    println!("cargo:rerun-if-env-changed=BENCH_BUNDLE");
    println!("cargo:rerun-if-env-changed=BENCH_LINK");
    // Import libraries and the exe's icon, made by scripts/build_app.py.
    if let Ok(link) = std::env::var("BENCH_LINK") {
        println!("cargo:rustc-link-search=native={link}");
        println!("cargo:rustc-link-arg-bins={link}/icon.res");
    }
    let style = slint_build::CompilerConfiguration::new().with_style("fluent".into());
    slint_build::compile_with_config("ui/app.slint", style).expect("ui/app.slint does not compile");
}
