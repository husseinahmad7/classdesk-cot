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
    query::{Expr, ExprSort},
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

#[cfg(feature = "approval-receipts")]
pub mod receipts;

const PREVIEW_USERS: [(&str, &str); 3] = [
    ("learner-a", "ENROLMENT_LEARNER_A_PASSWORD"),
    ("learner-b", "ENROLMENT_LEARNER_B_PASSWORD"),
    ("reviewer", "ENROLMENT_REVIEWER_PASSWORD"),
];
const FORM_KEY: &str = "classdesk_enrolment_csrf";

#[cfg(not(feature = "attendance-format"))]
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

#[cfg(feature = "attendance-format")]
#[derive(Debug)]
#[model(table_name = "course_enrolment_application")]
struct Application {
    #[model(primary_key)]
    id: Auto<i64>,
    applicant: String,
    course: String,
    note: String,
    approved_by: Option<String>,
    attendance_format: Option<String>,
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

#[cfg(feature = "attendance-format")]
struct AddAttendanceFormat;

#[cfg(feature = "attendance-format")]
impl Migration for AddAttendanceFormat {
    const APP_NAME: &'static str = Initial::APP_NAME;
    const MIGRATION_NAME: &'static str = "m_0003_attendance_format";
    const DEPENDENCIES: &'static [MigrationDependency] = &[MigrationDependency::migration(
        AddApproval::APP_NAME,
        AddApproval::MIGRATION_NAME,
    )];
    const OPERATIONS: &'static [Operation] = &[Operation::add_field()
        .table_name(<Application as Model>::TABLE_NAME)
        .field(
            Field::new(
                Identifier::new("attendance_format"),
                <String as DatabaseField>::TYPE,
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
            Route::with_handler_and_name("/export/", post(export), "export"),
            Route::with_handler_and_name("/login/", get(login_page).post(login), "login"),
        ])
    }

    fn migrations(&self) -> Vec<Box<SyncDynMigration>> {
        wrap_migrations(&[
            &Initial,
            &AddApproval,
            #[cfg(feature = "attendance-format")]
            &AddAttendanceFormat,
            #[cfg(feature = "approval-receipts")]
            &receipts::AddReceiptJobs,
        ])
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
    export_action: String,
    attendance_enabled: bool,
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
    attendance_label: &'static str,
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
                attendance_label: {
                    #[cfg(feature = "attendance-format")]
                    {
                        attendance_label(row.attendance_format.as_deref())
                    }
                    #[cfg(not(feature = "attendance-format"))]
                    {
                        ""
                    }
                },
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
        export_action: reverse!(urls, "export")?,
        attendance_enabled: cfg!(feature = "attendance-format"),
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
    attendance_format: Option<String>,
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
    let attendance_format = match form.attendance_format.as_deref() {
        None | Some("") => None,
        Some("online") if cfg!(feature = "attendance-format") => Some("online".to_owned()),
        Some("in_person") if cfg!(feature = "attendance-format") => Some("in_person".to_owned()),
        _ => {
            return error(
                StatusCode::BAD_REQUEST,
                "Choose a listed attendance format.",
            );
        }
    };
    #[cfg(not(feature = "attendance-format"))]
    let _ = attendance_format;
    db.insert(&mut Application {
        id: Auto::Auto,
        applicant: applicant.username,
        course: course.into(),
        note: note.into(),
        approved_by: None,
        #[cfg(feature = "attendance-format")]
        attendance_format,
    })
    .await?;
    no_store(Redirect::new(reverse!(urls, "index")?))
}

#[cfg(feature = "attendance-format")]
fn attendance_label(value: Option<&str>) -> &'static str {
    match value {
        Some("online") => "Online / عن بُعد",
        Some("in_person") => "In person / حضوري",
        _ => "Not specified / غير محدد",
    }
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
    #[cfg(not(feature = "approval-receipts"))]
    let changed = db
        .raw_with(
            &update,
            &[
                &reviewer.username,
                &form.application_id,
                &reviewer.username,
                &reviewer.username,
            ],
        )
        .await?
        .rows_affected()
        .0;
    #[cfg(feature = "approval-receipts")]
    let changed = {
        let mut tx = db.begin().await?;
        let count = tx
            .raw_with(
                &update,
                &[
                    &reviewer.username,
                    &form.application_id,
                    &reviewer.username,
                    &reviewer.username,
                ],
            )
            .await?
            .rows_affected()
            .0;
        if count != 0 {
            let insert = format!(
                "INSERT INTO {} (application_id, attempts, receipt) VALUES (?, 0, NULL)",
                receipts::table()
            );
            tx.raw_with(&insert, &[&form.application_id]).await?;
        }
        tx.commit().await?;
        count
    };
    if changed == 0 {
        return error(
            StatusCode::CONFLICT,
            "This application is not available to approve.",
        );
    }
    no_store(Redirect::new(reverse!(urls, "index")?))
}

const EXPORT_MAX: usize = 10_000;

#[derive(Form)]
struct ExportForm {
    csrf: String,
}

async fn export(
    auth: Auth,
    db: Database,
    session: Session,
    mut req: Request,
) -> cot::Result<Response> {
    let Some(reviewer) = identity(&auth, &db).await? else {
        return error(StatusCode::UNAUTHORIZED, "Sign in before exporting.");
    };
    if !reviewer.reviewer {
        return error(
            StatusCode::FORBIDDEN,
            "Only reviewers may export applications.",
        );
    }
    let FormResult::Ok(form) = ExportForm::from_request(&mut req).await? else {
        return error(StatusCode::BAD_REQUEST, "Invalid export form.");
    };
    if !valid_token(&session, &form.csrf).await? {
        return error(StatusCode::FORBIDDEN, "Invalid form token.");
    }

    // This example has one review desk. Use the same app-local model that
    // drives that desk; never query other Cot app tables or the auth table.
    let applications = Application::objects()
        .order_by([<Application as Model>::Fields::id.asc()])
        .limit((EXPORT_MAX + 1) as u64)
        .all(&db)
        .await?;
    if applications.len() > EXPORT_MAX {
        return error(
            StatusCode::UNPROCESSABLE_ENTITY,
            "Export exceeds 10,000 applications.",
        );
    }

    // UTF-8 BOM is intentional for Arabic detection in spreadsheet importers.
    let mut csv =
        String::from("\u{feff}application_id,applicant,course,note,status,approved_by\r\n");
    for row in applications {
        let Auto::Fixed(id) = row.id else {
            return Err(std::io::Error::other("Persisted application ID is missing.").into());
        };
        let status = if row.approved_by.is_some() {
            "Approved"
        } else {
            "Pending"
        };
        csv.push_str(&id.to_string());
        for cell in [
            &row.applicant,
            &row.course,
            &row.note,
            status,
            row.approved_by.as_deref().unwrap_or(""),
        ] {
            csv.push(',');
            append_csv_text(&mut csv, cell);
        }
        csv.push_str("\r\n");
    }
    no_store(
        csv.with_content_type("text/csv; charset=utf-8")
            .with_header(
                "content-disposition",
                "attachment; filename=\"course-enrolment.csv\"",
            )
            .with_header("x-content-type-options", "nosniff"),
    )
}

fn append_csv_text(csv: &mut String, cell: &str) {
    // A leading ASCII apostrophe marks suspicious values as text. Look past
    // Unicode whitespace, controls and common invisible format marks so a
    // spreadsheet trimming those characters does not expose a formula marker.
    let leading = cell.trim_start_matches(|c: char| {
        c.is_whitespace()
            || c.is_control()
            || matches!(c,
                '\u{00ad}' | '\u{061c}' | '\u{180e}' | '\u{200b}'..='\u{200f}' |
                '\u{202a}'..='\u{202e}' | '\u{2060}'..='\u{206f}' | '\u{feff}'
            )
    });
    csv.push('"');
    if matches!(cell.chars().next(), Some('\t' | '\r' | '\n'))
        || matches!(
            leading.chars().next(),
            Some('=' | '+' | '-' | '@' | '＝' | '＋' | '－' | '＠')
        )
    {
        csv.push('\'');
    }
    for c in cell.chars() {
        if c == '"' {
            csv.push('"');
        }
        csv.push(c);
    }
    csv.push('"');
}

#[cfg(test)]
mod export_tests {
    use super::append_csv_text;

    #[test]
    fn quotes_ordinary_text_and_marks_formula_like_cells() {
        for (input, expected) in [
            (
                "العربية, \"abc\"\nالتالي",
                "\"العربية, \"\"abc\"\"\nالتالي\"",
            ),
            ("\u{200f} ＝1", "\"'\u{200f} ＝1\""),
            ("\rplain", "\"'\rplain\""),
            ("\t plain", "\"'\t plain\""),
            ("  -1", "\"'  -1\""),
            ("@example", "\"'@example\""),
            ("إشارة +", "\"إشارة +\""),
            ("", "\"\""),
        ] {
            let mut cell = String::new();
            append_csv_text(&mut cell, input);
            assert_eq!(cell, expected);
        }
    }
}
