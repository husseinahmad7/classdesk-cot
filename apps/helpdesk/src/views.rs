use crate::draft::{self, DraftInput, DraftProvider, Language, OfflineTemplate, Topic};
use cot::auth::{Auth, db::DatabaseUserCredentials};
use cot::common_types::Password;
use cot::db::{Database, RowsNum, model};
use cot::form::{Form, FormResult};
use cot::html::Html;
use cot::request::{Request, extractors::Path};
use cot::response::{IntoResponse, Redirect, Response};
use cot::router::{Route, Router, Urls, method::get};
use cot::session::Session;
use cot::{StatusCode, Template, reverse};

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
    by_username(db, name.as_ref()).await
}

async fn by_username(db: &Database, name: &str) -> cot::Result<Option<Actor>> {
    Ok(db
        .raw_as_with::<Actor>(
            "SELECT id,username,is_agent FROM helpdesk_roles WHERE username=?",
            &[&name],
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
    login_url: String,
}

async fn login_page(session: Session, urls: Urls) -> cot::Result<Response> {
    private(Html::new(
        LoginPage {
            csrf: csrf(&session).await?,
            invalid: false,
            login_url: reverse!(urls, "login")?,
        }
        .render()?,
    ))
}

async fn login(
    auth: Auth,
    session: Session,
    db: Database,
    urls: Urls,
    mut req: Request,
) -> cot::Result<Response> {
    let FormResult::Ok(form) = LoginForm::from_request(&mut req).await? else {
        return notice(StatusCode::BAD_REQUEST, "Invalid login form.");
    };
    if !valid_csrf(&session, &form.csrf).await? {
        return notice(StatusCode::FORBIDDEN, "Invalid form token.");
    }
    let credentials = DatabaseUserCredentials::new(form.username, form.password);
    if let Some(user) = auth.authenticate(&credentials).await?
        && let Some(name) = user.username()
        && by_username(&db, name.as_ref()).await?.is_some()
    {
        auth.login(user).await?;
        session.remove::<String>("form_token").await?;
        return private(Redirect::new(reverse!(urls, "desk")?));
    }
    private(
        Html::new(
            LoginPage {
                csrf: csrf(&session).await?,
                invalid: true,
                login_url: reverse!(urls, "login")?,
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

async fn logout(
    auth: Auth,
    session: Session,
    urls: Urls,
    mut req: Request,
) -> cot::Result<Response> {
    let FormResult::Ok(form) = LogoutForm::from_request(&mut req).await? else {
        return notice(StatusCode::BAD_REQUEST, "Invalid logout form.");
    };
    if !valid_csrf(&session, &form.csrf).await? {
        return notice(StatusCode::FORBIDDEN, "Invalid form token.");
    }
    auth.logout().await?;
    private(Redirect::new(reverse!(urls, "login")?))
}

struct TicketLink {
    ticket: Ticket,
    url: String,
}

#[derive(Template)]
#[template(path = "desk.html")]
struct DeskPage {
    csrf: String,
    actor: Actor,
    tickets: Vec<TicketLink>,
    logout_url: String,
    create_url: String,
    category_enabled: bool,
}

async fn desk(auth: Auth, session: Session, db: Database, urls: Urls) -> cot::Result<Response> {
    let Some(actor) = actor(&auth, &db).await? else {
        return private(Redirect::new(reverse!(urls, "login")?));
    };
    let tickets = db
        .raw_as_with::<Ticket>(
            &format!("SELECT {COLUMNS} FROM helpdesk_tickets WHERE ? OR owner=? ORDER BY id"),
            &[&actor.is_agent, &actor.id],
        )
        .await?;
    let tickets = tickets
        .into_iter()
        .map(|ticket| {
            let url = reverse!(urls, "detail", id = ticket.id)?;
            Ok(TicketLink { ticket, url })
        })
        .collect::<cot::Result<Vec<_>>>()?;
    private(Html::new(
        DeskPage {
            csrf: csrf(&session).await?,
            actor,
            tickets,
            logout_url: reverse!(urls, "logout")?,
            create_url: reverse!(urls, "create")?,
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
    urls: Urls,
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
    private(Redirect::new(reverse!(urls, "desk")?))
}

#[derive(Template)]
#[template(path = "ticket.html")]
struct TicketPage {
    csrf: String,
    agent: bool,
    category_enabled: bool,
    ticket: Ticket,
    desk_url: String,
    transition_url: String,
    draft_url: Option<String>,
}

async fn detail(
    auth: Auth,
    session: Session,
    db: Database,
    urls: Urls,
    Path(id): Path<i64>,
) -> cot::Result<Response> {
    let Some(actor) = actor(&auth, &db).await? else {
        return private(Redirect::new(reverse!(urls, "login")?));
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
            desk_url: reverse!(urls, "desk")?,
            transition_url: reverse!(urls, "transition", id = id)?,
            draft_url: if actor.is_agent && draft::enabled() {
                Some(reverse!(urls, "draft", id = id)?)
            } else {
                None
            },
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
    urls: Urls,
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
    private(Redirect::new(reverse!(urls, "detail", id = id)?))
}

#[derive(Form)]
struct DraftForm {
    csrf: String,
    language: String,
    topic: String,
}

#[derive(Debug, Clone)]
#[model(table_name = "helpdesk_tickets")]
struct TicketKey {
    #[model(primary_key)]
    id: i64,
}

#[derive(Template)]
#[template(path = "draft.html")]
struct DraftPage {
    text: String,
    back: String,
}

async fn suggest(
    auth: Auth,
    session: Session,
    db: Database,
    urls: Urls,
    Path(id): Path<i64>,
    mut req: Request,
) -> cot::Result<Response> {
    if !draft::enabled() {
        return notice(StatusCode::NOT_FOUND, "Draft suggestions are disabled.");
    }
    let Some(actor) = actor(&auth, &db).await? else {
        return notice(StatusCode::UNAUTHORIZED, "Sign in.");
    };
    if !actor.is_agent {
        return notice(StatusCode::FORBIDDEN, "Agent account required.");
    }
    let FormResult::Ok(form) = DraftForm::from_request(&mut req).await? else {
        return notice(StatusCode::BAD_REQUEST, "Invalid draft form.");
    };
    if !valid_csrf(&session, &form.csrf).await? {
        return notice(StatusCode::FORBIDDEN, "Invalid form token.");
    }
    if db
        .raw_as_with::<TicketKey>("SELECT id FROM helpdesk_tickets WHERE id=?", &[&id])
        .await?
        .is_empty()
    {
        return notice(StatusCode::NOT_FOUND, "Ticket not found.");
    }
    let topic = match form.topic.as_str() {
        "access" => Topic::Access,
        "equipment" => Topic::Equipment,
        "general" => Topic::General,
        _ => return notice(StatusCode::BAD_REQUEST, "Unsupported draft topic."),
    };
    let language = match form.language.as_str() {
        "ar" => Language::Arabic,
        "en" => Language::English,
        _ => return notice(StatusCode::BAD_REQUEST, "Unsupported draft language."),
    };
    private(Html::new(
        DraftPage {
            text: OfflineTemplate.draft(DraftInput { topic, language }),
            back: reverse!(urls, "detail", id = id)?,
        }
        .render()?,
    ))
}

pub fn router() -> Router {
    Router::with_urls([
        Route::with_handler_and_name("/", get(desk), "desk"),
        Route::with_handler_and_name("/login/", get(login_page).post(login), "login"),
        Route::with_handler_and_name("/logout/", cot::router::method::post(logout), "logout"),
        Route::with_handler_and_name("/tickets/new/", cot::router::method::post(create), "create"),
        Route::with_handler_and_name("/tickets/{id}/", get(detail), "detail"),
        Route::with_handler_and_name(
            "/tickets/{id}/draft/",
            cot::router::method::post(suggest),
            "draft",
        ),
        Route::with_handler_and_name(
            "/tickets/{id}/transition/",
            cot::router::method::post(transition),
            "transition",
        ),
    ])
}
