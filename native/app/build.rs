//! Compiles the window (ui/app.slint) into Rust code.

fn main() {
    println!("cargo:rerun-if-env-changed=BENCH_BUNDLE");
    println!("cargo:rerun-if-env-changed=BENCH_LINK");
    // Import libraries and the exe's icon, made by scripts/build_app.py.
    if let Ok(link) = std::env::var("BENCH_LINK") {
        println!("cargo:rustc-link-search=native={link}");
        println!("cargo:rustc-link-arg-bins={link}/icon.res");
    }
    // The tests find the controls by their names, which the released exe does not need.
    let debug = std::env::var("PROFILE").is_ok_and(|p| p == "debug");
    let style = slint_build::CompilerConfiguration::new().with_style("fluent".into()).with_debug_info(debug);
    slint_build::compile_with_config("ui/app.slint", style).expect("ui/app.slint does not compile");
}
