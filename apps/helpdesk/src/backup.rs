//! SQLite-native offline commands, with no web endpoints.
use crate::settings::{Mode, absolute_file_path, invalid};
use async_trait::async_trait;
use clap::{Arg, ArgMatches, Command};
use cot::Bootstrapper;
use cot::cli::{Cli, CliTask};
use cot::db::{Database, model};
use cot::project::WithConfig;
use std::{
    env, fs, io,
    os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt},
    path::{Path, PathBuf},
};

pub(crate) fn register(cli: &mut Cli) {
    cli.add_task(Snapshot::Backup);
    cli.add_task(Snapshot::Restore);
    cli.add_task(DatabaseReport);
}

#[derive(Debug, Clone, Copy)]
enum Snapshot {
    Backup,
    Restore,
}

fn check_mode() -> cot::Result<()> {
    if Mode::load()? != Mode::Configured {
        return Err(invalid("This database command requires configured mode"));
    }
    Ok(())
}

fn source_path() -> cot::Result<String> {
    let path = env::var_os("HELPDESK_DB_FILE")
        .ok_or_else(|| invalid("Configure the source file first"))?;
    Ok(absolute_file_path(&path)?.to_owned())
}

#[derive(Debug)]
#[model(table_name = "report_snapshot_health")]
struct Health {
    #[model(primary_key)]
    id: i64,
    bad_pages: i64,
    bad_refs: i64,
    known_migrations: i64,
    other_migrations: i64,
    category: i64,
    helpdesk_tables: i64,
}

async fn health(db: &Database) -> cot::Result<()> {
    let health = db
        .raw_as::<Health>(
            "SELECT 1 AS id,
             (SELECT COUNT(*) FROM pragma_integrity_check WHERE integrity_check <> 'ok') AS bad_pages,
             (SELECT COUNT(*) FROM pragma_foreign_key_check) AS bad_refs,
             (SELECT COUNT(*) FROM cot__migrations WHERE app='helpdesk'
                AND name IN ('m_0001_initial','m_0002_category')) AS known_migrations,
             (SELECT COUNT(*) FROM cot__migrations WHERE app='helpdesk'
                AND name NOT IN ('m_0001_initial','m_0002_category')) AS other_migrations,
             (SELECT COUNT(*) FROM pragma_table_info('helpdesk_tickets')
                WHERE name='category' AND type='TEXT' AND [notnull]=0) AS category,
             (SELECT COUNT(*) FROM sqlite_schema WHERE type='table'
                AND name IN ('helpdesk_roles','helpdesk_tickets')) AS helpdesk_tables",
        )
        .await?
        .into_iter()
        .next()
        .ok_or_else(|| invalid("No snapshot validation result"))?;
    if health.bad_pages != 0 || health.bad_refs != 0 {
        return Err(invalid("SQLite integrity or foreign-key check failed"));
    }
    let wants_category = i64::from(cfg!(feature = "category"));
    if health.other_migrations != 0
        || health.known_migrations != 1 + wants_category
        || health.category != wants_category
        || health.helpdesk_tables != 2
    {
        return Err(invalid(
            "Database is not at this help-desk binary's schema version",
        ));
    }
    crate::accounts::refuse_demo_accounts(db).await
}

#[derive(Debug)]
#[model(table_name = "report_db_settings")]
struct Engine {
    #[model(primary_key)]
    id: i64,
    sqlite_version: String,
    journal_mode: String,
    sync_mode: i64,
    foreign_keys: i64,
}

async fn report(db: &Database) -> cot::Result<()> {
    let engine = db
        .raw_as::<Engine>(
            "SELECT 1 AS id, sqlite_version() AS sqlite_version,
             (SELECT journal_mode FROM pragma_journal_mode) AS journal_mode,
             (SELECT synchronous FROM pragma_synchronous) AS sync_mode,
             (SELECT foreign_keys FROM pragma_foreign_keys) AS foreign_keys",
        )
        .await?
        .into_iter()
        .next()
        .ok_or_else(|| invalid("No engine report"))?;
    println!(
        "sqlite={} journal_mode={} synchronous={} foreign_keys={}",
        engine.sqlite_version, engine.journal_mode, engine.sync_mode, engine.foreign_keys
    );
    Ok(())
}

struct DatabaseReport;

#[async_trait(?Send)]
impl CliTask for DatabaseReport {
    fn subcommand(&self) -> Command {
        Command::new("database-report").about("Report SQLite settings from the app's connection")
    }

    async fn execute(
        &mut self,
        _: &ArgMatches,
        bootstrapper: Bootstrapper<WithConfig>,
    ) -> cot::Result<()> {
        check_mode()?;
        let boot = bootstrapper.boot().await?;
        report(boot.context().database()).await
    }
}

struct Staging {
    dir: PathBuf,
    file: PathBuf,
}

impl Staging {
    fn new(parent: &Path) -> cot::Result<Self> {
        let parent_meta = fs::symlink_metadata(parent)?;
        if !parent_meta.is_dir() || parent_meta.mode() & 0o077 != 0 {
            return Err(invalid(
                "Snapshot destination requires a private directory (0700), not a symlink",
            ));
        }
        let nonce = rand::random::<u128>();
        let dir = parent.join(format!(".helpdesk-snapshot-{nonce:032x}"));
        fs::DirBuilder::new().mode(0o700).create(&dir)?;
        let self_ = Self {
            file: dir.join("staged.sqlite3"),
            dir,
        };
        if fs::metadata(&self_.dir)?.uid() != parent_meta.uid() {
            return Err(invalid(
                "Snapshot destination must be owned by the current user",
            ));
        }
        fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&self_.file)?;
        Ok(self_)
    }
}

impl Drop for Staging {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.dir);
    }
}

fn refuse_existing(path: &Path) -> cot::Result<()> {
    match fs::symlink_metadata(path) {
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(()),
        Ok(_) => Err(invalid(
            "Snapshot destination already exists; refusing to overwrite",
        )),
        Err(error) => Err(error.into()),
    }
}

async fn snapshot(source: &str, target: &Path, mode: Snapshot) -> cot::Result<()> {
    refuse_existing(target)?;
    let parent = target
        .parent()
        .ok_or_else(|| invalid("Provide a private snapshot directory"))?;
    let stage = Staging::new(parent)?;
    let stage_path = stage
        .file
        .to_str()
        .ok_or_else(|| invalid("Snapshot path must be UTF-8"))?;

    let db = Database::new(format!("sqlite://{source}?mode=ro")).await?;
    if matches!(mode, Snapshot::Restore) {
        health(&db).await?;
    }
    // Binding is deliberate; the output isn't interpolated into executable SQL.
    // SQLite itself supplies a consistent read of the source with no source writes.
    db.raw_with("VACUUM INTO ?", &[&stage_path]).await?;
    db.close().await?;

    let ready = Database::new(format!("sqlite://{stage_path}?mode=ro")).await?;
    health(&ready).await?;
    ready.close().await?;
    let file = fs::File::open(&stage.file)?;
    if file.metadata()?.mode() & 0o777 != 0o600 {
        return Err(invalid("Staged snapshot did not have 0600 permissions"));
    }
    file.sync_all()?;
    // Same-filesystem hard link is atomic and never replaces an existing name.
    fs::hard_link(&stage.file, target)?;
    if fs::File::open(parent)
        .and_then(|dir| dir.sync_all())
        .is_err()
    {
        return Err(invalid(
            "Snapshot published but directory sync failed; verify the destination before retrying",
        ));
    }
    Ok(())
}

#[async_trait(?Send)]
impl CliTask for Snapshot {
    fn subcommand(&self) -> Command {
        match self {
            Self::Backup => {
                Command::new("backup-db").about("Snapshot the configured help-desk database")
            }
            Self::Restore => {
                Command::new("restore-db").about("Restore the configured snapshot to a new file")
            }
        }
        .arg(Arg::new("destination").required(true))
    }

    async fn execute(&mut self, args: &ArgMatches, _: Bootstrapper<WithConfig>) -> cot::Result<()> {
        check_mode()?;
        let destination = args
            .get_one::<String>("destination")
            .expect("required destination");
        absolute_file_path(std::ffi::OsStr::new(destination))?;
        snapshot(&source_path()?, Path::new(destination), *self).await?;
        println!("Validated SQLite snapshot created");
        Ok(())
    }
}
