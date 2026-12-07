mod accounts;
mod backup;
mod migrations;
mod settings;
mod views;

use async_trait::async_trait;
use cot::auth::db::{DatabaseUser, DatabaseUserApp};
use cot::config::{
    AuthBackendConfig, DatabaseConfig, MiddlewareConfig, ProjectConfig, SessionMiddlewareConfig,
};
use cot::middleware::{AuthMiddleware, SessionMiddleware};
use cot::project::{MiddlewareContext, RegisterAppsContext, RootHandler, RootHandlerBuilder};
use cot::{App, AppBuilder, Project, ProjectContext};
use settings::{DEMO_ACCOUNTS, Mode, invalid};

struct HelpDesk;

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

struct LocalProject;
impl Project for LocalProject {
    fn cli_metadata(&self) -> cot::cli::CliMetadata {
        cot::cli::metadata!()
    }

    fn config(&self, _: &str) -> cot::Result<ProjectConfig> {
        let mode = Mode::load()?;
        let db_url = mode.database_url()?;
        Ok(ProjectConfig::builder()
            .database(DatabaseConfig::builder().url(db_url.as_str()).build())
            .auth_backend(AuthBackendConfig::Database)
            .middlewares(
                MiddlewareConfig::builder()
                    .session(
                        SessionMiddlewareConfig::builder()
                            .secure(mode == Mode::Configured)
                            .name(match mode {
                                Mode::Demo => "helpdesk_demo".into(),
                                Mode::Configured => "__Host-helpdesk".into(),
                            })
                            .build(),
                    )
                    .build(),
            )
            .build())
    }

    fn register_tasks(&self, cli: &mut cot::cli::Cli) {
        cli.add_task(accounts::CreateAccount);
        backup::register(cli);
    }

    fn register_apps(&self, apps: &mut AppBuilder, _: &RegisterAppsContext) {
        apps.register(DatabaseUserApp::new());
        apps.register_with_views(HelpDesk, "");
    }

    fn middlewares(&self, handler: RootHandlerBuilder, ctx: &MiddlewareContext) -> RootHandler {
        handler
            .middleware(AuthMiddleware::new())
            .middleware(SessionMiddleware::from_context(ctx))
            .build()
    }
}

#[cot::main]
fn main() -> impl Project {
    LocalProject
}
