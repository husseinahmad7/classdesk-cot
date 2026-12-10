//! Two app modules sharing one Cot runtime, database, and authentication middleware.
use classdesk::{ClassDesk, OperatorGate};
use classdesk_helpdesk::{HelpDesk, settings::Mode};
use cot::admin::AdminApp;
use cot::auth::db::DatabaseUserApp;
use cot::config::{
    AuthBackendConfig, DatabaseConfig, MiddlewareConfig, ProjectConfig, SessionMiddlewareConfig,
};
use cot::middleware::{AuthMiddleware, SessionMiddleware};
use cot::project::{MiddlewareContext, RegisterAppsContext, RootHandler, RootHandlerBuilder};
use cot::static_files::StaticFilesMiddleware;
use cot::{App, AppBuilder, Bootstrapper, Project};
use std::io;

const ADMIN: &str = "/school/admin/";

struct Composite;

// Reuse Cot's one shared user migration without giving the school admin access
// to the shared credential table. Help Desk roles remain app-owned.
struct SharedUsers(DatabaseUserApp);

impl App for SharedUsers {
    fn name(&self) -> &str {
        self.0.name()
    }

    fn migrations(&self) -> Vec<Box<cot::db::migrations::SyncDynMigration>> {
        self.0.migrations()
    }
}

impl Project for Composite {
    fn cli_metadata(&self) -> cot::cli::CliMetadata {
        cot::cli::metadata!()
    }

    fn config(&self, _: &str) -> cot::Result<ProjectConfig> {
        // This is a throwaway demo. Refuse configured credentials and external database overrides.
        if Mode::load()? != Mode::Demo || std::env::var_os("HELPDESK_DB_FILE").is_some() {
            return Err(io::Error::other(
                "Composite proof requires demo mode and its own working-directory database",
            )
            .into());
        }
        Ok(ProjectConfig::builder()
            .database(
                DatabaseConfig::builder()
                    .url("sqlite://classdesk-composite.sqlite3?mode=rwc")
                    .build(),
            )
            .auth_backend(AuthBackendConfig::Database)
            .middlewares(
                MiddlewareConfig::builder()
                    .session(
                        SessionMiddlewareConfig::builder()
                            .secure(false)
                            .name("classdesk_composite".into())
                            .build(),
                    )
                    .build(),
            )
            .build())
    }

    fn register_apps(&self, apps: &mut AppBuilder, _: &RegisterAppsContext) {
        apps.register(SharedUsers(DatabaseUserApp::new()));
        apps.register_with_views(AdminApp::new(), ADMIN);
        apps.register_with_views(ClassDesk, "/school/");
        apps.register_with_views(HelpDesk, "/helpdesk/");
        #[cfg(feature = "enrolment")]
        apps.register_with_views(classdesk_enrolment::Enrolment::preview(), "/enrol/");
    }

    fn middlewares(&self, handler: RootHandlerBuilder, ctx: &MiddlewareContext) -> RootHandler {
        handler
            .middleware(StaticFilesMiddleware::from_context(ctx))
            .middleware(OperatorGate::new(ADMIN))
            .middleware(AuthMiddleware::new())
            .middleware(SessionMiddleware::from_context(ctx))
            .build()
    }
}

#[tokio::main]
async fn main() -> cot::Result<()> {
    // Intentionally accept a port only. This disposable app is not a public
    // service and cannot be told to listen on another network interface.
    let mut args = std::env::args_os().skip(1);
    let port = match (args.next(), args.next(), args.next()) {
        (None, None, None) => Some(8000),
        (Some(flag), Some(value), None) if flag == "--port" => {
            value.to_str().and_then(|v| v.parse::<u16>().ok())
        }
        _ => None,
    }
    .filter(|&p| p > 0)
    .ok_or_else(|| io::Error::other("Usage: classdesk-composite [--port NONZERO_PORT]"))?;
    let app = Bootstrapper::new(Composite)
        .with_config_name("composite")?
        .boot()
        .await?;
    cot::run(app, &format!("127.0.0.1:{port}")).await
}
