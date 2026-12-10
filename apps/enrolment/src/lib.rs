//! An independently mountable Cot app; no ClassDesk core dependency.
use async_trait::async_trait;
use cot::auth::{
    Auth,
    db::{DatabaseUser, DatabaseUserCredentials},
};
use cot::common_types::Password;
use cot::db::{
    Auto, Database, DatabaseField, Identifier, Model,
    migrations::{
        Field, Migration, MigrationDependency, Operation, SyncDynMigration, wrap_migrations,
    },
    model,
    query::Expr,
};
use cot::form::{Form, FormResult};
use cot::html::Html;
use cot::request::Request;
use cot::response::{IntoResponse, Redirect, Response};
use cot::router::{
    Route, Router, Urls,
    method::{get, post},
};
use cot::session::Session;
use cot::{App, ProjectContext, StatusCode, Template, reverse};

const PREVIEW_USERS: [(&str, &str); 3] = [
    ("learner-a", "ENROLMENT_LEARNER_A_PASSWORD"),
    ("learner-b", "ENROLMENT_LEARNER_B_PASSWORD"),
    ("reviewer", "ENROLMENT_REVIEWER_PASSWORD"),
];
const FORM_KEY: &str = "classdesk_enrolment_csrf";

#[derive(Debug)]
#[model(table_name = "course_enrolment_application")]
struct Application {
    #[model(primary_key)]
    id: Auto<i64>,
    applicant: String,
    course: String,
    note: String,
    approved_by: Option<String>,
}

#[derive(Debug)]
#[model(table_name = "course_enrolment_member")]
struct Member {
    #[model(primary_key)]
    username: String,
    reviewer: bool,
}

struct Initial;
impl Migration for Initial {
    const APP_NAME: &'static str = "course_enrolment";
    const MIGRATION_NAME: &'static str = "m_0001_initial";
    const DEPENDENCIES: &'static [cot::db::migrations::MigrationDependency] = &[];
    const OPERATIONS: &'static [Operation] = &[
        Operation::create_model()
            .table_name(<Member as Model>::TABLE_NAME)
            .fields(&[
                Field::new(Identifier::new("username"), <String as DatabaseField>::TYPE)
                    .primary_key(),
                Field::new(Identifier::new("reviewer"), <bool as DatabaseField>::TYPE),
            ])
            .build(),
        Operation::create_model()
            .table_name(<Application as Model>::TABLE_NAME)
            .fields(&[
                Field::new(Identifier::new("id"), <Auto<i64> as DatabaseField>::TYPE)
                    .auto()
                    .primary_key(),
                Field::new(
                    Identifier::new("applicant"),
                    <String as DatabaseField>::TYPE,
                ),
                Field::new(Identifier::new("course"), <String as DatabaseField>::TYPE),
                Field::new(Identifier::new("note"), <String as DatabaseField>::TYPE),
            ])
            .build(),
    ];
}

// Preserve the original migration and all existing applications.
struct AddApproval;
impl Migration for AddApproval {
    const APP_NAME: &'static str = Initial::APP_NAME;
    const MIGRATION_NAME: &'static str = "m_0002_approval";
    const DEPENDENCIES: &'static [MigrationDependency] = &[MigrationDependency::migration(
        Initial::APP_NAME,
        Initial::MIGRATION_NAME,
    )];
    const OPERATIONS: &'static [Operation] = &[Operation::add_field()
        .table_name(<Application as Model>::TABLE_NAME)
        .field(
            Field::new(
                Identifier::new("approved_by"),
                <Option<String> as DatabaseField>::TYPE,
            )
            .null(),
        )
        .build()];
}

pub struct Enrolment {
    seed_preview_accounts: bool,
}

impl Enrolment {
    /// Register the app with no fixture accounts or role grants.
    pub const fn unseeded() -> Self {
        Self {
            seed_preview_accounts: false,
        }
    }

    /// For the standalone loopback example only.
    pub const fn preview() -> Self {
        Self {
            seed_preview_accounts: true,
        }
    }
}

#[async_trait]
impl App for Enrolment {
    fn name(&self) -> &'static str {
        "course_enrolment"
    }

    fn router(&self) -> Router {
        Router::with_urls([
            Route::with_handler_and_name("/", get(index).post(apply), "index"),
            Route::with_handler_and_name("/approve/", post(approve), "approve"),
            Route::with_handler_and_name("/login/", get(login_page).post(login), "login"),
        ])
    }

    fn migrations(&self) -> Vec<Box<SyncDynMigration>> {
        wrap_migrations(&[&Initial, &AddApproval])
    }

    async fn init(&self, ctx: &mut ProjectContext) -> cot::Result<()> {
        if !self.seed_preview_accounts {
            return Ok(());
        }
        for (name, key) in PREVIEW_USERS {
            if let Ok(password) = std::env::var(key) {
                if !(12..=256).contains(&password.len()) {
                    return Err(
                        std::io::Error::other("Preview password must be 12–256 bytes").into(),
                    );
                }
                if DatabaseUser::get_by_username(ctx.database(), name)
                    .await?
                    .is_none()
                {
                    let mut tx = ctx.database().begin().await?;
                    DatabaseUser::create_user(&mut tx, name, password).await?;
                    // An existing app's user is never granted a role merely by name.
                    Member {
                        username: name.into(),
                        reviewer: name == "reviewer",
                    }
                    .insert(&mut tx)
                    .await?;
                    tx.commit().await?;
                }
            }
        }
        Ok(())
    }
}

fn no_store(response: impl IntoResponse) -> cot::Result<Response> {
    response
        .with_header("cache-control", "private, no-store")
        .into_response()
}
fn error(status: StatusCode, message: &'static str) -> cot::Result<Response> {
    no_store(message.with_status(status))
}
async fn member(db: &Database, name: &str) -> cot::Result<Option<Member>> {
    Ok(Member::objects()
        .filter(Expr::eq(
            Expr::field("username"),
            Expr::value(name.to_owned()),
        ))
        .get(db)
        .await?)
}
async fn identity(auth: &Auth, db: &Database) -> cot::Result<Option<Member>> {
    let user = auth.user();
    match user.username() {
        Some(name) => member(db, name.as_ref()).await,
        None => Ok(None),
    }
}
async fn token(session: &Session) -> cot::Result<String> {
    if let Some(existing) = session.get::<String>(FORM_KEY).await? {
        return Ok(existing);
    }
    let value: String = rand::random::<[u8; 32]>()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect();
    session.insert(FORM_KEY, &value).await?;
    Ok(value)
}
async fn valid_token(session: &Session, supplied: &str) -> cot::Result<bool> {
    Ok(session.get::<String>(FORM_KEY).await?.as_deref() == Some(supplied))
}

#[derive(Form)]
struct Credentials {
    username: String,
    password: Password,
    csrf: String,
}

#[derive(Template)]
#[template(path = "signin.html")]
struct SignIn {
    action: String,
    csrf: String,
}

async fn login_page(session: Session, urls: Urls) -> cot::Result<Response> {
    no_store(Html::new(
        SignIn {
            action: reverse!(urls, "login")?,
            csrf: token(&session).await?,
        }
        .render()?,
    ))
}
async fn login(
    auth: Auth,
    db: Database,
    session: Session,
    urls: Urls,
    mut req: Request,
) -> cot::Result<Response> {
    let FormResult::Ok(form) = Credentials::from_request(&mut req).await? else {
        return error(StatusCode::BAD_REQUEST, "Invalid credentials form.");
    };
    if !valid_token(&session, &form.csrf).await? {
        return error(StatusCode::FORBIDDEN, "Invalid form token.");
    }
    if member(&db, &form.username).await?.is_some()
        && let Some(user) = auth
            .authenticate(&DatabaseUserCredentials::new(form.username, form.password))
            .await?
    {
        auth.login(user).await?;
        session.remove::<String>(FORM_KEY).await?;
        return no_store(Redirect::new(reverse!(urls, "index")?));
    }
    error(StatusCode::UNAUTHORIZED, "Sign-in rejected.")
}

#[derive(Template)]
#[template(path = "applications.html")]
struct Applications {
    csrf: String,
    action: String,
    identity: String,
    reviewer: bool,
    approve_action: String,
    applications: Vec<ApplicationRow>,
}

struct ApplicationRow {
    id: i64,
    applicant: String,
    course: String,
    note: String,
    approved: bool,
    can_approve: bool,
    reviewer_name: String,
}

async fn index(auth: Auth, db: Database, session: Session, urls: Urls) -> cot::Result<Response> {
    let Some(identity) = identity(&auth, &db).await? else {
        return no_store(Redirect::new(reverse!(urls, "login")?));
    };
    let reviewer = identity.reviewer;
    let identity = identity.username;
    let mut rows = Application::objects();
    if !reviewer {
        rows.filter(Expr::eq(
            Expr::field("applicant"),
            Expr::value(identity.clone()),
        ));
    }
    let applications = rows
        .all(&db)
        .await?
        .into_iter()
        .map(|row| {
            let Auto::Fixed(id) = row.id else {
                return Err(std::io::Error::other(
                    "Persisted application ID is missing.",
                ));
            };
            Ok(ApplicationRow {
                id,
                can_approve: reviewer && row.approved_by.is_none() && row.applicant != identity,
                applicant: row.applicant,
                course: row.course,
                note: row.note,
                approved: row.approved_by.is_some(),
                reviewer_name: if reviewer {
                    row.approved_by.unwrap_or_default()
                } else {
                    String::new()
                },
            })
        })
        .collect::<Result<Vec<_>, _>>()?;
    let page = Applications {
        action: reverse!(urls, "index")?,
        approve_action: reverse!(urls, "approve")?,
        csrf: token(&session).await?,
        identity,
        reviewer,
        applications,
    };
    no_store(Html::new(page.render()?))
}

#[derive(Form)]
struct EnrolmentForm {
    csrf: String,
    course: String,
    note: String,
}

async fn apply(
    auth: Auth,
    db: Database,
    session: Session,
    urls: Urls,
    mut req: Request,
) -> cot::Result<Response> {
    let Some(applicant) = identity(&auth, &db).await? else {
        return error(StatusCode::UNAUTHORIZED, "Sign in before applying.");
    };
    if applicant.reviewer {
        return error(StatusCode::FORBIDDEN, "Reviewers do not apply.");
    }
    let FormResult::Ok(form) = EnrolmentForm::from_request(&mut req).await? else {
        return error(StatusCode::BAD_REQUEST, "Invalid application form.");
    };
    if !valid_token(&session, &form.csrf).await? {
        return error(StatusCode::FORBIDDEN, "Invalid form token.");
    }
    let course = match form.course.as_str() {
        "rtl" => "Arabic typography / الخط العربي",
        "web" => "Web fundamentals / أساسيات الويب",
        _ => return error(StatusCode::BAD_REQUEST, "Choose a listed course."),
    };
    let note = form.note.trim();
    if note.is_empty() || note.chars().count() > 240 {
        return error(StatusCode::BAD_REQUEST, "Enter a note of 1–240 characters.");
    }
    db.insert(&mut Application {
        id: Auto::Auto,
        applicant: applicant.username,
        course: course.into(),
        note: note.into(),
        approved_by: None,
    })
    .await?;
    no_store(Redirect::new(reverse!(urls, "index")?))
}

#[derive(Form)]
struct ApprovalForm {
    csrf: String,
    application_id: i64,
}

async fn approve(
    auth: Auth,
    db: Database,
    session: Session,
    urls: Urls,
    mut req: Request,
) -> cot::Result<Response> {
    let Some(reviewer) = identity(&auth, &db).await? else {
        return error(StatusCode::UNAUTHORIZED, "Sign in before reviewing.");
    };
    if !reviewer.reviewer {
        return error(
            StatusCode::FORBIDDEN,
            "Only reviewers may approve applications.",
        );
    }
    let FormResult::Ok(form) = ApprovalForm::from_request(&mut req).await? else {
        return error(StatusCode::BAD_REQUEST, "Invalid approval form.");
    };
    if !valid_token(&session, &form.csrf).await? {
        return error(StatusCode::FORBIDDEN, "Invalid form token.");
    }
    if form.application_id <= 0 {
        return error(StatusCode::BAD_REQUEST, "Invalid application ID.");
    }

    // State and reviewer attribution are written together. Competing requests
    // cannot overwrite the reviewer who performed the first transition.
    let update = format!(
        "UPDATE {} SET approved_by = ? WHERE id = ? AND approved_by IS NULL          AND applicant <> ? AND EXISTS (SELECT 1 FROM {} WHERE username = ? AND reviewer = TRUE)",
        <Application as Model>::TABLE_NAME,
        <Member as Model>::TABLE_NAME,
    );
    let result = db
        .raw_with(
            &update,
            &[
                &reviewer.username,
                &form.application_id,
                &reviewer.username,
                &reviewer.username,
            ],
        )
        .await?;
    if result.rows_affected().0 == 0 {
        return error(
            StatusCode::CONFLICT,
            "This application is not available to approve.",
        );
    }
    no_store(Redirect::new(reverse!(urls, "index")?))
}
