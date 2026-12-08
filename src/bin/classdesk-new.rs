use std::{env, error::Error, fs, path::Path, process::ExitCode};

const FILES: &[(&str, &str)] = &[
    ("Cargo.toml", include_str!("../../starter/Cargo.toml")),
    ("Cargo.lock", include_str!("../../Cargo.lock")),
    ("README.md", include_str!("../../starter/README.md")),
    (".gitignore", include_str!("../../.gitignore")),
    ("src/lib.rs", include_str!("../lib.rs")),
    ("src/main.rs", include_str!("../main.rs")),
    ("src/access.rs", include_str!("../access.rs")),
    ("src/views.rs", include_str!("../views.rs")),
    (
        "src/migrations.rs",
        include_str!("../../starter/migrations.rs"),
    ),
    (
        "src/migrations/m_0001_initial.rs",
        include_str!("../migrations/m_0001_initial.rs"),
    ),
    (
        "templates/dashboard.html",
        include_str!("../../templates/dashboard.html"),
    ),
    ("tests/app_flow.py", include_str!("../../tests/app_flow.py")),
];

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("classdesk-new: {error}");
            ExitCode::FAILURE
        }
    }
}

fn run() -> Result<(), Box<dyn Error>> {
    let mut args = env::args_os().skip(1);
    let destination = args.next().ok_or("usage: classdesk-new <new-directory>")?;
    if destination == "--help" || destination == "-h" {
        println!("Usage: classdesk-new <new-directory>");
        return Ok(());
    }
    if args.next().is_some() {
        return Err("usage: classdesk-new <new-directory>".into());
    }
    let destination = Path::new(&destination);
    // Refuse even an empty existing directory; never overwrite a project.
    fs::create_dir(destination)?;
    for (relative, data) in FILES {
        let file = destination.join(relative);
        fs::create_dir_all(file.parent().expect("the file has a project parent"))?;
        fs::write(file, data)?;
    }
    println!("Created app in {}", destination.display());
    println!("Read its README.md, then build it with cargo build --locked.");
    Ok(())
}
