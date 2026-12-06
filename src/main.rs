mod access;
mod migrations;
mod views;

use async_trait::async_trait;
use cot::admin::{AdminApp, AdminModel, AdminModelManager, DefaultAdminModelManager};
use cot::auth::db::{DatabaseUser, DatabaseUserApp};
use cot::config::{
    AuthBackendConfig, DatabaseConfig, MiddlewareConfig, ProjectConfig, SessionMiddlewareConfig,
};
use cot::db::{Auto, ForeignKey, LimitedString, model};
use cot::form::Form;
use cot::middleware::{AuthMiddleware, SessionMiddleware};
use cot::project::{MiddlewareContext, RegisterAppsContext, RootHandler, RootHandlerBuilder};
use cot::router::Router;
use cot::static_files::StaticFilesMiddleware;
use cot::{App, AppBuilder, Project, ProjectContext};
use std::fmt;

#[derive(Debug, Clone, Form, AdminModel)]
#[model]
struct SchoolClass {
    #[model(primary_key)]
    id: Auto<i64>,
    #[model(unique)]
    name: LimitedString<80>,
}

impl fmt::Display for SchoolClass {
    fn fmt(&self, out: &mut fmt::Formatter<'_>) -> fmt::Result {
        self.name.fmt(out)
    }
}

#[derive(Debug, Clone, Form, AdminModel)]
#[model]
struct Student {
    #[model(primary_key)]
    id: Auto<i64>,
    full_name: LimitedString<120>,
    #[model(foreign_key(on_delete = "cascade"))]
    school_class: ForeignKey<SchoolClass>,
    active: bool,
    note: Option<LimitedString<150>>,
}

impl fmt::Display for Student {
    fn fmt(&self, out: &mut fmt::Formatter<'_>) -> fmt::Result {
        self.full_name.fmt(out)
    }
}

struct ClassDesk;

#[async_trait]
impl App for ClassDesk {
    fn name(&self) -> &'static str {
        "classdesk"
    }

    fn router(&self) -> Router {
        views::router()
    }

    async fn init(&self, ctx: &mut ProjectContext) -> cot::Result<()> {
        for (username, variable) in [
            (access::OPERATOR, "CLASSDESK_BOOTSTRAP_PASSWORD"),
            (access::VIEWER, "CLASSDESK_VIEWER_BOOTSTRAP_PASSWORD"),
        ] {
            if let Ok(password) = std::env::var(variable) {
                if DatabaseUser::get_by_username(ctx.database(), username)
                    .await?
                    .is_none()
                {
                    DatabaseUser::create_user(ctx.database(), username, password).await?;
                }
            }
        }
        Ok(())
    }

    fn migrations(&self) -> Vec<Box<cot::db::migrations::SyncDynMigration>> {
        cot::db::migrations::wrap_migrations(migrations::MIGRATIONS)
    }

    fn admin_model_managers(&self) -> Vec<Box<dyn AdminModelManager>> {
        vec![
            Box::new(DefaultAdminModelManager::<SchoolClass>::new()),
            Box::new(DefaultAdminModelManager::<Student>::new()),
        ]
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
                    .url("sqlite://classdesk.sqlite3?mode=rwc")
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
        apps.register_with_views(AdminApp::new(), access::ADMIN_MOUNT);
        apps.register_with_views(ClassDesk, "");
    }

    fn middlewares(&self, handler: RootHandlerBuilder, ctx: &MiddlewareContext) -> RootHandler {
        handler
            .middleware(StaticFilesMiddleware::from_context(ctx))
            .middleware(access::OperatorGate)
            .middleware(AuthMiddleware::new())
            .middleware(SessionMiddleware::from_context(ctx))
            .build()
    }
}

#[cot::main]
fn main() -> impl Project {
    LocalProject
}
