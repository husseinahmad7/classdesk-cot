use cot::auth::{Auth, db::DatabaseUserCredentials};
use cot::common_types::Password;
use cot::db::{Database, RowsNum, model};
use cot::form::{Form, FormResult};
use cot::html::Html;
use cot::request::{Request, extractors::Path};
use cot::response::{IntoResponse, Redirect, Response};
use cot::router::{Route, Router, method::get};
use cot::session::Session;
use cot::{StatusCode, Template};

#[derive(Debug, Clone)]
#[model(table_name = "helpdesk_roles")]
struct Actor {
    #[model(primary_key)]
    id: i64,
    username: String,
    is_agent: bool,
}

#[derive(Debug, Clone)]
#[model(table_name = "helpdesk_tickets")]
struct Ticket {
    #[model(primary_key)]
    id: i64,
    owner: i64,
    subject: String,
    body: String,
    status: String,
    category: Option<String>,
}

impl Ticket {
    fn next(&self) -> Option<&'static str> {
        match self.status.as_str() {
            "open" => Some("in_progress"),
            "in_progress" => Some("resolved"),
            _ => None,
        }
    }
}

#[cfg(feature = "category")]
const COLUMNS: &str = "id,owner,subject,body,status,category";
#[cfg(not(feature = "category"))]
const COLUMNS: &str = "id,owner,subject,body,status,NULL AS category";

fn private(response: impl IntoResponse) -> cot::Result<Response> {
    response
        .with_header("cache-control", "private, no-store")
        .into_response()
}

fn notice(status: StatusCode, message: &'static str) -> cot::Result<Response> {
    private(message.with_status(status))
}

pub(crate) async fn has_non_demo_roles(db: &Database) -> cot::Result<bool> {
    let [a, b, c] = crate::settings::DEMO_ACCOUNTS.map(|(name, _, _)| name);
    let rows = db
        .raw_as_with::<Actor>(
            "SELECT id,username,is_agent FROM helpdesk_roles WHERE username NOT IN (?,?,?) LIMIT 1",
            &[&a, &b, &c],
        )
        .await?;
    Ok(!rows.is_empty())
}

async fn actor(auth: &Auth, db: &Database) -> cot::Result<Option<Actor>> {
    let user = auth.user();
    let Some(name) = user.username() else {
        return Ok(None);
    };
    Ok(db
        .raw_as_with::<Actor>(
            "SELECT id,username,is_agent FROM helpdesk_roles WHERE username=?",
            &[&name.as_ref()],
        )
        .await?
        .into_iter()
        .next())
}

async fn csrf(session: &Session) -> cot::Result<String> {
    if let Some(value) = session.get::<String>("form_token").await? {
        return Ok(value);
    }
    let value = rand::random::<[u8; 32]>()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect::<String>();
    session.insert("form_token", &value).await?;
    Ok(value)
}

async fn valid_csrf(session: &Session, supplied: &str) -> cot::Result<bool> {
    Ok(session.get::<String>("form_token").await?.as_deref() == Some(supplied))
}

#[derive(Form)]
struct LoginForm {
    csrf: String,
    username: String,
    password: Password,
}

#[derive(Template)]
#[template(path = "login.html")]
struct LoginPage {
    csrf: String,
    invalid: bool,
}

async fn login_page(session: Session) -> cot::Result<Response> {
    private(Html::new(
        LoginPage {
            csrf: csrf(&session).await?,
            invalid: false,
        }
        .render()?,
    ))
}

async fn login(auth: Auth, session: Session, mut req: Request) -> cot::Result<Response> {
    let FormResult::Ok(form) = LoginForm::from_request(&mut req).await? else {
        return notice(StatusCode::BAD_REQUEST, "Invalid login form.");
    };
    if !valid_csrf(&session, &form.csrf).await? {
        return notice(StatusCode::FORBIDDEN, "Invalid form token.");
    }
    let credentials = DatabaseUserCredentials::new(form.username, form.password);
    if let Some(user) = auth.authenticate(&credentials).await? {
        auth.login(user).await?;
        session.remove::<String>("form_token").await?;
        return private(Redirect::new("/"));
    }
    private(
        Html::new(
            LoginPage {
                csrf: csrf(&session).await?,
                invalid: true,
            }
            .render()?,
        )
        .with_status(StatusCode::UNAUTHORIZED),
    )
}

#[derive(Form)]
struct LogoutForm {
    csrf: String,
}

async fn logout(auth: Auth, session: Session, mut req: Request) -> cot::Result<Response> {
    let FormResult::Ok(form) = LogoutForm::from_request(&mut req).await? else {
        return notice(StatusCode::BAD_REQUEST, "Invalid logout form.");
    };
    if !valid_csrf(&session, &form.csrf).await? {
        return notice(StatusCode::FORBIDDEN, "Invalid form token.");
    }
    auth.logout().await?;
    private(Redirect::new("/login/"))
}

#[derive(Template)]
#[template(path = "desk.html")]
struct DeskPage {
    csrf: String,
    actor: Actor,
    tickets: Vec<Ticket>,
    category_enabled: bool,
}

async fn desk(auth: Auth, session: Session, db: Database) -> cot::Result<Response> {
    let Some(actor) = actor(&auth, &db).await? else {
        return private(Redirect::new("/login/"));
    };
    let tickets = db
        .raw_as_with::<Ticket>(
            &format!("SELECT {COLUMNS} FROM helpdesk_tickets WHERE ? OR owner=? ORDER BY id"),
            &[&actor.is_agent, &actor.id],
        )
        .await?;
    private(Html::new(
        DeskPage {
            csrf: csrf(&session).await?,
            actor,
            tickets,
            category_enabled: cfg!(feature = "category"),
        }
        .render()?,
    ))
}

#[derive(Form)]
struct NewTicket {
    csrf: String,
    subject: String,
    body: String,
    category: Option<String>,
}

async fn create(
    auth: Auth,
    session: Session,
    db: Database,
    mut req: Request,
) -> cot::Result<Response> {
    let Some(actor) = actor(&auth, &db).await? else {
        return notice(StatusCode::UNAUTHORIZED, "Sign in.");
    };
    if actor.is_agent {
        return notice(StatusCode::FORBIDDEN, "Requester account required.");
    }
    let FormResult::Ok(form) = NewTicket::from_request(&mut req).await? else {
        return notice(StatusCode::BAD_REQUEST, "Invalid ticket form.");
    };
    if !valid_csrf(&session, &form.csrf).await? {
        return notice(StatusCode::FORBIDDEN, "Invalid form token.");
    }
    let subject = form.subject.trim();
    let body = form.body.trim();
    let category = form
        .category
        .as_deref()
        .map(str::trim)
        .filter(|v| !v.is_empty());
    if subject.is_empty()
        || subject.chars().count() > 120
        || body.is_empty()
        || body.chars().count() > 2000
        || category.is_some_and(|v| v.chars().count() > 60)
        || (!cfg!(feature = "category") && category.is_some())
    {
        return notice(StatusCode::BAD_REQUEST, "Ticket fields are invalid.");
    }
    #[cfg(feature = "category")]
    db.raw_with(
        "INSERT INTO helpdesk_tickets(owner,subject,body,category) VALUES (?,?,?,?)",
        &[&actor.id, &subject, &body, &category],
    )
    .await?;
    #[cfg(not(feature = "category"))]
    db.raw_with(
        "INSERT INTO helpdesk_tickets(owner,subject,body) VALUES (?,?,?)",
        &[&actor.id, &subject, &body],
    )
    .await?;
    private(Redirect::new("/"))
}

#[derive(Template)]
#[template(path = "ticket.html")]
struct TicketPage {
    csrf: String,
    agent: bool,
    category_enabled: bool,
    ticket: Ticket,
}

async fn detail(
    auth: Auth,
    session: Session,
    db: Database,
    Path(id): Path<i64>,
) -> cot::Result<Response> {
    let Some(actor) = actor(&auth, &db).await? else {
        return private(Redirect::new("/login/"));
    };
    let Some(ticket) = db
        .raw_as_with::<Ticket>(
            &format!("SELECT {COLUMNS} FROM helpdesk_tickets WHERE id=? AND (? OR owner=?)"),
            &[&id, &actor.is_agent, &actor.id],
        )
        .await?
        .into_iter()
        .next()
    else {
        return notice(StatusCode::NOT_FOUND, "Ticket not found.");
    };
    private(Html::new(
        TicketPage {
            csrf: csrf(&session).await?,
            agent: actor.is_agent,
            category_enabled: cfg!(feature = "category"),
            ticket,
        }
        .render()?,
    ))
}

#[derive(Form)]
struct Transition {
    csrf: String,
    status: String,
}

async fn transition(
    auth: Auth,
    session: Session,
    db: Database,
    Path(id): Path<i64>,
    mut req: Request,
) -> cot::Result<Response> {
    let Some(actor) = actor(&auth, &db).await? else {
        return notice(StatusCode::UNAUTHORIZED, "Sign in.");
    };
    if !actor.is_agent {
        return notice(StatusCode::FORBIDDEN, "Agent account required.");
    }
    let FormResult::Ok(form) = Transition::from_request(&mut req).await? else {
        return notice(StatusCode::BAD_REQUEST, "Invalid transition form.");
    };
    if !valid_csrf(&session, &form.csrf).await? {
        return notice(StatusCode::FORBIDDEN, "Invalid form token.");
    }
    let Some(ticket) = db
        .raw_as_with::<Ticket>(
            &format!("SELECT {COLUMNS} FROM helpdesk_tickets WHERE id=?"),
            &[&id],
        )
        .await?
        .into_iter()
        .next()
    else {
        return notice(StatusCode::NOT_FOUND, "Ticket not found.");
    };
    if ticket.next() != Some(form.status.as_str()) {
        return notice(StatusCode::CONFLICT, "Transition not allowed.");
    }
    let updated = db
        .raw_with(
            "UPDATE helpdesk_tickets SET status=? WHERE id=? AND status=?",
            &[&form.status, &id, &ticket.status],
        )
        .await?;
    if updated.rows_affected() != RowsNum(1) {
        return notice(
            StatusCode::CONFLICT,
            "Ticket state changed. Reload and retry.",
        );
    }
    private(Redirect::new(format!("/tickets/{id}/")))
}

pub fn router() -> Router {
    Router::with_urls([
        Route::with_handler("/", get(desk)),
        Route::with_handler("/login/", get(login_page).post(login)),
        Route::with_handler("/logout/", cot::router::method::post(logout)),
        Route::with_handler("/tickets/new/", cot::router::method::post(create)),
        Route::with_handler("/tickets/{id}/", get(detail)),
        Route::with_handler(
            "/tickets/{id}/transition/",
            cot::router::method::post(transition),
        ),
    ])
}
