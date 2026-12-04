#[path = "src/translate.rs"]
#[allow(dead_code)]
mod translate;

use std::{env, fs, path::PathBuf};

fn main() {
    let path = "schema/quiz-django.json";
    println!("cargo:rerun-if-changed={path}");
    println!("cargo:rerun-if-changed=src/translate.rs");
    let input = fs::read(path).expect("read fictional quiz schema");
    let schema = translate::translate(&input).expect("invalid fictional quiz schema");
    let output = PathBuf::from(env::var_os("OUT_DIR").expect("Cargo OUT_DIR"));
    fs::write(output.join("quiz-schema.sql"), schema.statements.join("\n"))
        .expect("write quiz schema");
}
