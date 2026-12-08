//! The starter ships a fixed local operator, not a full role management system.
use cot::auth::Auth;
use cot::response::{IntoResponse, Response};
use cot::{StatusCode, request::Request};
use std::{
    future::{Future, ready},
    pin::Pin,
    task::{Context, Poll},
};
use tower::{Layer, Service};

pub(crate) const OPERATOR: &str = "demo";
pub(crate) const VIEWER: &str = "viewer";

#[derive(Clone, Copy)]
pub struct OperatorGate {
    mount: &'static str,
}

impl OperatorGate {
    /// Restrict the stock admin routes below a literal mount, e.g. "/admin/".
    pub fn new(mount: &'static str) -> Self {
        assert!(mount.starts_with('/') && mount.ends_with('/') && mount.len() > 1);
        Self { mount }
    }
}

#[derive(Clone)]
pub struct OperatorService<S>(S, &'static str);

impl<S> Layer<S> for OperatorGate {
    type Service = OperatorService<S>;

    fn layer(&self, inner: S) -> Self::Service {
        OperatorService(inner, self.mount)
    }
}

impl<S> Service<Request> for OperatorService<S>
where
    S: Service<Request, Response = Response, Error = cot::Error>,
    S::Future: Send + 'static,
{
    type Response = Response;
    type Error = cot::Error;
    type Future = Pin<Box<dyn Future<Output = cot::Result<Response>> + Send>>;

    fn poll_ready(&mut self, cx: &mut Context<'_>) -> Poll<Result<(), Self::Error>> {
        self.0.poll_ready(cx)
    }

    fn call(&mut self, request: Request) -> Self::Future {
        // Cot matches this static prefix using the literal request path.
        let path = request.uri().path();
        let prefix = self.1;
        if (path == prefix.trim_end_matches('/') || path.starts_with(prefix))
            && path.strip_prefix(prefix) != Some("login/")
        {
            let auth = request.extensions().get::<Auth>();
            let response = match auth {
                Some(auth) if !auth.user().is_authenticated() => {
                    return Box::pin(self.0.call(request)); // upstream guest redirect
                }
                Some(auth) if auth.user().username().as_deref() == Some(OPERATOR) => {
                    return Box::pin(self.0.call(request));
                }
                _ => "Operator access required."
                    .with_status(StatusCode::FORBIDDEN)
                    .with_header("cache-control", "private, no-store")
                    .into_response(),
            };
            return Box::pin(ready(response));
        }
        Box::pin(self.0.call(request))
    }
}
