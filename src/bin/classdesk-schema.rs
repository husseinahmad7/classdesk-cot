#[path = "../translate.rs"]
mod translate;

use std::{
    env,
    error::Error,
    fs::File,
    io::{self, Read, Write},
    process::ExitCode,
};

const LIMIT: u64 = 1_048_576;

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("classdesk-schema: {error}");
            ExitCode::FAILURE
        }
    }
}

fn run() -> Result<(), Box<dyn Error>> {
    let mut args = env::args_os().skip(1);
    let command = args.next();
    if command
        .as_deref()
        .is_some_and(|arg| arg == "--help" || arg == "-h")
    {
        println!("Usage: classdesk-schema <check|emit-sql> <metadata.json>");
        return Ok(());
    }
    let path = args
        .next()
        .ok_or("usage: classdesk-schema <check|emit-sql> <metadata.json>")?;
    let command = command.and_then(|arg| arg.into_string().ok());
    if args.next().is_some() || !matches!(command.as_deref(), Some("check" | "emit-sql")) {
        return Err("usage: classdesk-schema <check|emit-sql> <metadata.json>".into());
    }

    let mut bytes = Vec::new();
    File::open(path)?.take(LIMIT + 1).read_to_end(&mut bytes)?;
    let result = translate::translate(&bytes)?;
    let mut out = io::stdout().lock();
    if command.as_deref() == Some("check") {
        writeln!(
            out,
            "Compatible with schema v1: {} table(s), {} column(s), {} foreign key(s), {} compound unique group(s).",
            result.statements.len(),
            result.field_count,
            result.fk_count,
            result.unique_groups
        )?;
        writeln!(
            out,
            "Target: fresh SQLite 3.37+; this checks schema shape, not application behavior."
        )?;
    } else {
        writeln!(out, "-- Generated for a fresh SQLite 3.37+ database.")?;
        writeln!(out, "PRAGMA foreign_keys = ON;\nBEGIN;")?;
        for statement in result.statements {
            writeln!(out, "{statement}")?;
        }
        writeln!(out, "COMMIT;")?;
    }
    Ok(())
}
