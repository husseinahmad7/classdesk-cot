mod accounts;
mod backup;
mod draft;
mod migrations;
pub mod settings;
mod views;

use async_trait::async_trait;
use cot::auth::db::DatabaseUser;
use cot::{App, ProjectContext};
use settings::{DEMO_ACCOUNTS, Mode, invalid};

pub fn register_tasks(cli: &mut cot::cli::Cli) {
    cli.add_task(accounts::CreateAccount);
    backup::register(cli);
}

pub struct HelpDesk;

#[async_trait]
impl App for HelpDesk {
    fn name(&self) -> &'static str {
        "helpdesk"
    }

    fn router(&self) -> cot::router::Router {
        views::router()
    }

    fn migrations(&self) -> Vec<Box<cot::db::migrations::SyncDynMigration>> {
        cot::db::migrations::wrap_migrations(migrations::MIGRATIONS)
    }

    async fn init(&self, ctx: &mut ProjectContext) -> cot::Result<()> {
        let db = ctx.database();
        if Mode::load()? == Mode::Configured {
            return accounts::refuse_demo_accounts(db).await;
        }
        if views::has_non_demo_roles(db).await? {
            return Err(invalid(
                "Demo mode refuses a database containing configured accounts",
            ));
        }
        for (username, variable, is_agent) in DEMO_ACCOUNTS {
            if let Ok(password) = std::env::var(variable) {
                if DatabaseUser::get_by_username(db, username).await?.is_none() {
                    accounts::create(db, username, password, is_agent).await?;
                }
            }
        }
        Ok(())
    }
}
