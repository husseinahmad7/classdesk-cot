mod migrations;
mod views;

use async_trait::async_trait;
use cot::auth::db::{DatabaseUser, DatabaseUserApp};
use cot::config::{
    AuthBackendConfig, DatabaseConfig, MiddlewareConfig, ProjectConfig, SessionMiddlewareConfig,
};
use cot::middleware::{AuthMiddleware, SessionMiddleware};
use cot::project::{MiddlewareContext, RegisterAppsContext, RootHandler, RootHandlerBuilder};
use cot::{App, AppBuilder, Project, ProjectContext};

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
        for (username, variable, is_agent) in [
            ("requester-a", "HELPDESK_REQUESTER_A_PASSWORD", false),
            ("requester-b", "HELPDESK_REQUESTER_B_PASSWORD", false),
            ("agent", "HELPDESK_AGENT_PASSWORD", true),
        ] {
            if let Ok(password) = std::env::var(variable) {
                if DatabaseUser::get_by_username(db, username).await?.is_none() {
                    DatabaseUser::create_user(db, username, password).await?;
                }
                db.raw_with(
                    "INSERT INTO helpdesk_roles(username,is_agent) VALUES (?,?)
                     ON CONFLICT(username) DO NOTHING",
                    &[&username, &is_agent],
                )
                .await?;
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
        Ok(ProjectConfig::builder()
            .database(
                DatabaseConfig::builder()
                    .url("sqlite://helpdesk.sqlite3?mode=rwc")
                    .build(),
            )
            .auth_backend(AuthBackendConfig::Database)
            .middlewares(
                MiddlewareConfig::builder()
                    .session(SessionMiddlewareConfig::builder().secure(false).build())
                    .build(),
            )
            .build())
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
