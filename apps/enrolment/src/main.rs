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

struct LocalPreview {
    seed_users: bool,
}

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
        let app = if self.seed_users {
            Enrolment::preview()
        } else {
            Enrolment::unseeded()
        };
        apps.register_with_views(app, "/enrol/");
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
    #[cfg(feature = "approval-receipts")]
    if args.first().is_some_and(|arg| arg == "receipts-once") {
        return receipt_worker(&args[1..]).await;
    }
    let port = match args.as_slice() {
        [] => Some(8000),
        [flag, value] if flag == "--port" => value.parse::<u16>().ok(),
        _ => None,
    }
    .filter(|&p| p > 0)
    .ok_or_else(|| io::Error::other("Usage: classdesk-enrolment [--port PORT]"))?;
    let app = Bootstrapper::new(LocalPreview { seed_users: true })
        .with_config_name("enrolment-preview")?
        .boot()
        .await?;
    cot::run(app, &format!("127.0.0.1:{port}")).await
}

#[cfg(feature = "approval-receipts")]
async fn receipt_worker(args: &[String]) -> cot::Result<()> {
    let invalid =
        || io::Error::other("Usage: classdesk-enrolment receipts-once ID [--simulate-transient]");
    let (id, transient) = match args {
        [id] => (id, false),
        [id, flag] if flag == "--simulate-transient" => (id, true),
        _ => return Err(invalid().into()),
    };
    let id = id
        .parse::<i64>()
        .ok()
        .filter(|&id| id > 0)
        .ok_or_else(invalid)?;
    let meta = std::fs::symlink_metadata("classdesk-enrolment.sqlite3")?;
    if !meta.is_file() {
        return Err(io::Error::other(
            "Use the private standalone preview directory with its existing database",
        )
        .into());
    }
    let app = Bootstrapper::new(LocalPreview { seed_users: false })
        .with_config_name("enrolment-preview")?
        .boot()
        .await?;
    let outcome =
        classdesk_enrolment::receipts::deliver(app.context().database(), id, transient).await?;
    println!("{outcome}");
    Ok(())
}
