fn main() {
    let statev6 = std::env::var_os("CARGO_FEATURE_STATEV6").is_some();
    if ["MAINNET", "RECOVERY_TESTNET", "STATEV6"]
        .iter()
        .filter(|name| std::env::var_os(format!("CARGO_FEATURE_{name}")).is_some())
        .count()
        > 1
    {
        panic!("Select exactly one wallet network: mainnet, recovery-testnet or statev6");
    }
    println!("cargo:rerun-if-changed=backend.c");
    println!("cargo:rerun-if-changed=statev6.c");
    println!("cargo:rerun-if-changed=../src");
    if std::env::var_os("CARGO_FEATURE_EMBEDDED_CORE").is_none() {
        return;
    }
    let mut build = cc::Build::new();
    build
        .include("../src")
        .define(
            "CONSTELLA_NETWORK",
            if std::env::var_os("CARGO_FEATURE_MAINNET_V7").is_some() {
                "7"
            } else if statev6 {
                "6"
            } else if std::env::var_os("CARGO_FEATURE_MAINNET").is_some() {
                "4"
            } else if std::env::var_os("CARGO_FEATURE_RECOVERY_TESTNET").is_some() {
                "5"
            } else {
                "3"
            },
        )
        .define("CONSTELLA_WALLET_EMBEDDED", None)
        .define("_GNU_SOURCE", None)
        .define("_FORTIFY_SOURCE", "2")
        .flag("-std=c11")
        .flag("-pthread")
        .flag("-fstack-protector-strong")
        .flag("-ffunction-sections")
        .flag("-fdata-sections")
        .opt_level_str("s");
    let service = std::env::var_os("CARGO_FEATURE_SERVICE_V7").is_some();
    if service {
        build.define("CONSTELLA_V7_WALLET", "1");
        build
            .file("../src/state_tree.c")
            .file("../src/state_commitment.c");
    }
    if statev6 && !service {
        // Offline interop only. Exclude the keyfile, resolver and networking backends.
        for source in ["blake2b", "share", "tx", "util", "vendor/monocypher"] {
            build.file(format!("../src/{source}.c"));
        }
        build.file("statev6.c").compile("constella_wallet_core");
        return;
    }
    for source in [
        "blake2b",
        "bn",
        "share",
        "science",
        "tx",
        "wallet",
        "sieve",
        "throttle",
        "miner",
        "chain",
        "ledger",
        "mempool",
        "resolve",
        "net",
        "util",
        "addr",
        "vendor/monocypher",
    ] {
        build.file(format!("../src/{source}.c"));
    }
    build.file("backend.c").compile("constella_wallet_core");
    println!("cargo:rustc-link-lib=pthread");
    println!("cargo:rustc-link-lib=m");
}
