use crate::{SchoolClass, Student, access::ADMIN_LOGIN};
use cot::auth::Auth;
use cot::db::{Database, Model, query::Expr};
use cot::html::Html;
use cot::json::Json;
use cot::response::{IntoResponse, Redirect, Response};
use cot::router::{Route, Router, method::get};
use cot::{StatusCode, Template};
use serde::Serialize;

#[derive(Debug, Serialize)]
struct Overview {
    classes: u64,
    students: u64,
    active_students: u64,
}

async fn overview(db: &Database) -> cot::Result<Overview> {
    // Use one read transaction so the totals describe the same SQLite snapshot.
    let mut tx = db.begin().await?;
    let counts = Overview {
        classes: SchoolClass::objects().count(&mut tx).await?,
        students: Student::objects().count(&mut tx).await?,
        active_students: Student::objects()
            .filter(Expr::eq(Expr::field("active"), Expr::value(true)))
            .count(&mut tx)
            .await?,
    };
    tx.commit().await?;
    Ok(counts)
}

fn private(response: impl IntoResponse) -> cot::Result<Response> {
    response
        .with_header("cache-control", "private, no-store")
        .into_response()
}

#[derive(Debug, Template)]
#[template(path = "dashboard.html")]
struct Dashboard {
    counts: Overview,
}

async fn dashboard(auth: Auth, db: Database) -> cot::Result<Response> {
    if !auth.user().is_authenticated() {
        return private(Redirect::new(ADMIN_LOGIN));
    }
    let page = Dashboard {
        counts: overview(&db).await?,
    };
    private(Html::new(page.render()?))
}

async fn stats(auth: Auth, db: Database) -> cot::Result<Response> {
    if !auth.user().is_authenticated() {
        return private(
            Json(serde_json::json!({"error": "authentication required"}))
                .with_status(StatusCode::UNAUTHORIZED),
        );
    }
    private(Json(overview(&db).await?))
}

pub fn router() -> Router {
    Router::with_urls([
        Route::with_handler("/", get(dashboard)),
        Route::with_handler("/api/overview/", get(stats)),
    ])
}
