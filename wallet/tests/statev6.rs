#![cfg(all(feature = "statev6", not(feature = "service-v7")))]

use serde_json::Value;
use std::process::{Command, Output};

fn invoke(args: &[&str]) -> Output {
    let home = tempfile::tempdir().unwrap();
    let out = Command::new(env!("CARGO_BIN_EXE_constella-wallet"))
        .args(args)
        .env_clear()
        .env("HOME", home.path())
        .current_dir(home.path())
        .output()
        .unwrap();
    assert_eq!(home.path().read_dir().unwrap().count(), 0);
    out
}

fn success(args: &[&str]) -> Value {
    let out = invoke(args);
    assert!(out.status.success(), "{out:#?}");
    serde_json::from_slice(&out.stdout).unwrap()
}

#[cfg(not(feature = "mainnet-v7"))]
#[test]
fn rust_and_embedded_core_agree_on_development_profile() {
    let rust = success(&["--profile"]);
    let core = success(&["--wallet-core", "profile"]);
    for p in [rust, core] {
        assert_eq!(p["network"], "statev6");
        assert_eq!(p["chain_id"], "36f50d32d358c7c1");
        assert_eq!(
            p["genesis_id"],
            "4dd630a479d6cc512cd155644ac61fdc9e0c931aeb6bdaefa2e4a502efc063eb"
        );
        assert_eq!(p["protocol_version"], 6);
        assert_eq!(p["genesis_time"], 1798761600);
        assert_eq!(p["wire_magic"], "4d365443");
        assert_eq!(p["marker"], 8);
        assert_eq!(p["share_size"], 156);
        assert_eq!(p["offline_only"], true);
    }
}

#[cfg(feature = "mainnet-v7")]
#[test]
fn review_profile_is_separate() {
    for p in [
        success(&["--profile"]),
        success(&["--wallet-core", "profile"]),
    ] {
        assert_eq!(p["network"], "mainnet-v7");
        assert_eq!(p["chain_id"], "9f2becd0017a600e");
        assert_eq!(
            p["genesis_id"],
            "49779ddff252a324863f0e86833ce54338eff8dfb8c727d75db5e914df9a8787"
        );
        assert_eq!(p["protocol_version"], 7);
        assert_eq!(p["genesis_time"], 1798761600);
        assert_eq!(p["marker"], 9);
        assert_eq!(p["share_size"], 156);
        assert_eq!(p["wire_magic"], "4d375443");
        assert_eq!(p["offline_only"], true);
    }
}

#[test]
fn fixed_signing_vector_and_strict_verification() {
    let expected: Value =
        serde_json::from_str(include_str!("../../tests/fixtures/statev6-fixture.json")).unwrap();
    let fixture = success(&["--wallet-core", "fixture"]);
    if cfg!(feature = "mainnet-v7") {
        assert!(
            !invoke(&["--wallet-core", "verify", expected["raw"].as_str().unwrap()])
                .status
                .success()
        );
        assert_eq!(fixture["chain_id"], "9f2becd0017a600e");
    } else {
        assert_eq!(fixture, expected);
    }
    let raw = fixture["raw"].as_str().unwrap();
    assert_eq!(raw.len(), 304);
    assert_eq!(success(&["--wallet-core", "verify", raw]), fixture);
    let mut changed = raw.to_owned();
    changed.replace_range(128..130, "01");
    for invalid in [&changed[..], &raw[2..], &format!("{raw}ff"), "invalid"] {
        assert!(
            !invoke(&["--wallet-core", "verify", invalid])
                .status
                .success()
        );
    }
}

#[test]
fn offline_binary_rejects_key_peer_and_resolver_commands() {
    for args in [
        &["--wallet", "wallet.key"][..],
        &["--profile", "--wallet", "wallet.key"],
        &["--node", "127.0.0.1:1"],
        &["--backend", "./other"],
        &[
            "--mining-container",
            "unused",
            "--mining-address",
            &"aa".repeat(32),
        ],
        &["--demo"],
        &["--resolve-seed"],
        &["--wallet-core", "--resolve-seed"],
        &["--wallet-core", "new", "wallet.key"],
        &["--wallet-core", "address", "wallet.key"],
        &["--wallet-core", "balance", "127.0.0.1:1", &"aa".repeat(32)],
        &[
            "--wallet-core",
            "prepare",
            "wallet.key",
            "127.0.0.1:1",
            &"bb".repeat(32),
            "1",
            "0",
            "0",
        ],
        &[
            "--wallet-core",
            "broadcast",
            "127.0.0.1:1",
            &"00".repeat(152),
        ],
    ] {
        let out = invoke(args);
        assert!(!out.status.success(), "{args:?}");
        if args[0] == "--wallet-core" {
            let error: Value = serde_json::from_slice(&out.stdout).unwrap();
            assert_eq!(error["ok"], false);
            assert!(
                error["error"]
                    .as_str()
                    .unwrap()
                    .contains("unsupported operation")
            );
        }
    }
}
