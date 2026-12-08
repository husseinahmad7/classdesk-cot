use classdesk_helpdesk::{HelpDesk, settings::Mode};
use cot::auth::db::DatabaseUserApp;
use cot::config::{
    AuthBackendConfig, DatabaseConfig, MiddlewareConfig, ProjectConfig, SessionMiddlewareConfig,
};
use cot::middleware::{AuthMiddleware, SessionMiddleware};
use cot::project::{MiddlewareContext, RegisterAppsContext, RootHandler, RootHandlerBuilder};
use cot::{AppBuilder, Project};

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
        classdesk_helpdesk::register_tasks(cli);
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
