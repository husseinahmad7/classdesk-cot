//! Disposable host for the reusable Enrolment App.
use classdesk_enrolment::Enrolment;
use cot::auth::db::DatabaseUserApp;
use cot::config::{
    AuthBackendConfig, DatabaseConfig, MiddlewareConfig, ProjectConfig, SessionMiddlewareConfig,
};
use cot::middleware::{AuthMiddleware, SessionMiddleware};
use cot::project::{MiddlewareContext, RegisterAppsContext, RootHandler, RootHandlerBuilder};
use cot::{AppBuilder, Bootstrapper, Project};
use std::io;

struct LocalPreview;

impl Project for LocalPreview {
    fn cli_metadata(&self) -> cot::cli::CliMetadata {
        cot::cli::metadata!()
    }

    fn config(&self, _: &str) -> cot::Result<ProjectConfig> {
        Ok(ProjectConfig::builder()
            .database(
                DatabaseConfig::builder()
                    .url("sqlite://classdesk-enrolment.sqlite3?mode=rwc")
                    .build(),
            )
            .auth_backend(AuthBackendConfig::Database)
            .middlewares(
                MiddlewareConfig::builder()
                    .session(
                        SessionMiddlewareConfig::builder()
                            .secure(false)
                            .name("cot_enrolment_preview".into())
                            .build(),
                    )
                    .build(),
            )
            .build())
    }

    fn register_apps(&self, apps: &mut AppBuilder, _: &RegisterAppsContext) {
        apps.register(DatabaseUserApp::new());
        apps.register_with_views(Enrolment::preview(), "/enrol/");
    }

    fn middlewares(&self, handler: RootHandlerBuilder, ctx: &MiddlewareContext) -> RootHandler {
        handler
            .middleware(AuthMiddleware::new())
            .middleware(SessionMiddleware::from_context(ctx))
            .build()
    }
}

#[tokio::main]
async fn main() -> cot::Result<()> {
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    let port = match args.as_slice() {
        [] => Some(8000),
        [flag, value] if flag == "--port" => value.parse::<u16>().ok(),
        _ => None,
    }
    .filter(|&p| p > 0)
    .ok_or_else(|| io::Error::other("Usage: classdesk-enrolment [--port PORT]"))?;
    let app = Bootstrapper::new(LocalPreview)
        .with_config_name("enrolment-preview")?
        .boot()
        .await?;
    cot::run(app, &format!("127.0.0.1:{port}")).await
}
