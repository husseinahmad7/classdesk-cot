use crate::settings::{DEMO_ACCOUNTS, Mode, invalid};
use async_trait::async_trait;
use clap::{Arg, ArgMatches, Command};
use cot::Bootstrapper;
use cot::auth::db::DatabaseUser;
use cot::cli::CliTask;
use cot::db::{Database, migrations::MigrationEngine};
use cot::project::WithConfig;
use std::io::{self, Read};

pub struct CreateAccount;

pub async fn refuse_demo_accounts(db: &Database) -> cot::Result<()> {
    for (name, _, _) in DEMO_ACCOUNTS {
        if DatabaseUser::get_by_username(db, name).await?.is_some() {
            return Err(invalid(
                "Configured mode refuses a database containing demo accounts",
            ));
        }
    }
    Ok(())
}

pub async fn create(
    db: &Database,
    username: &str,
    password: String,
    is_agent: bool,
) -> cot::Result<()> {
    let mut tx = db.begin().await?;
    // Account and role must both commit, or neither. Duplicate auth username or
    // role fails without changing an existing password or granting privilege.
    DatabaseUser::create_user(&mut tx, username, password).await?;
    tx.raw_with(
        "INSERT INTO helpdesk_roles(username,is_agent) VALUES (?,?)",
        &[&username, &is_agent],
    )
    .await?;
    tx.commit().await?;
    Ok(())
}

#[async_trait(?Send)]
impl CliTask for CreateAccount {
    fn subcommand(&self) -> Command {
        Command::new("create-account")
            .about("Create one help-desk account offline (password from stdin)")
            .arg(Arg::new("username").required(true))
            .arg(
                Arg::new("role")
                    .required(true)
                    .value_parser(["requester", "agent"]),
            )
    }

    async fn execute(
        &mut self,
        args: &ArgMatches,
        bootstrapper: Bootstrapper<WithConfig>,
    ) -> cot::Result<()> {
        if Mode::load()? != Mode::Configured {
            return Err(invalid("create-account requires configured mode"));
        }
        let name = args
            .get_one::<String>("username")
            .expect("required username");
        if name.is_empty()
            || name.len() > 48
            || !name
                .bytes()
                .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || matches!(b, b'-' | b'_'))
            || DEMO_ACCOUNTS.iter().any(|(demo, _, _)| name == demo)
        {
            return Err(invalid(
                "Choose a non-demo username of 1–48 lowercase letters, digits, dashes or underscores",
            ));
        }
        let mut raw = String::new();
        io::stdin().lock().take(259).read_to_string(&mut raw)?;
        let password = raw.strip_suffix("\n").unwrap_or(&raw);
        let password = password.strip_suffix("\r").unwrap_or(password);
        if !(12..=256).contains(&password.len()) || password.contains(['\r', '\n', '\0']) {
            return Err(invalid("Provide one password of 12–256 bytes via stdin"));
        }
        let is_agent = args
            .get_one::<String>("role")
            .is_some_and(|role| role == "agent");
        let boot = bootstrapper.boot().await?;
        let ctx = boot.context();
        let db = ctx.database();
        MigrationEngine::new(
            ctx.apps()
                .iter()
                .flat_map(|app| app.migrations())
                .collect::<Vec<_>>(),
        )?
        .run(db)
        .await?;
        refuse_demo_accounts(db).await?;
        create(db, name, password.to_owned(), is_agent).await?;
        println!("Account created");
        Ok(())
    }
}
