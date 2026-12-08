use crate::{
    SchoolClass, Student,
    access::{OPERATOR, VIEWER},
};
use cot::auth::Auth;
use cot::db::{Database, Model, query::Expr};
use cot::html::Html;
use cot::json::Json;
use cot::response::{IntoResponse, Redirect, Response};
use cot::router::{Route, Router, Urls, method::get};
use cot::{StatusCode, Template, reverse};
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
    admin: String,
    api: String,
}

async fn dashboard(auth: Auth, db: Database, urls: Urls) -> cot::Result<Response> {
    if !auth.user().is_authenticated() {
        return private(Redirect::new(reverse!(urls, "cot_admin:login")?));
    }
    if !school_user(&auth) {
        return private("School access required.".with_status(StatusCode::FORBIDDEN));
    }
    let page = Dashboard {
        counts: overview(&db).await?,
        admin: reverse!(urls, "cot_admin:index")?,
        api: reverse!(urls, "overview-api")?,
    };
    private(Html::new(page.render()?))
}

fn school_user(auth: &Auth) -> bool {
    matches!(auth.user().username().as_deref(), Some(OPERATOR | VIEWER))
}

async fn stats(auth: Auth, db: Database) -> cot::Result<Response> {
    if !auth.user().is_authenticated() {
        return private(
            Json(serde_json::json!({"error": "authentication required"}))
                .with_status(StatusCode::UNAUTHORIZED),
        );
    }
    if !school_user(&auth) {
        return private(
            Json(serde_json::json!({"error": "school access required"}))
                .with_status(StatusCode::FORBIDDEN),
        );
    }
    private(Json(overview(&db).await?))
}

pub fn router() -> Router {
    Router::with_urls([
        Route::with_handler("/", get(dashboard)),
        Route::with_handler_and_name("/api/overview/", get(stats), "overview-api"),
    ])
}
