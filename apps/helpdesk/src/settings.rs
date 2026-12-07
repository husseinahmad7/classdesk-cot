use std::{env, io, path::Path};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode {
    Demo,
    Configured,
}

pub const DEMO_ACCOUNTS: [(&str, &str, bool); 3] = [
    ("requester-a", "HELPDESK_REQUESTER_A_PASSWORD", false),
    ("requester-b", "HELPDESK_REQUESTER_B_PASSWORD", false),
    ("agent", "HELPDESK_AGENT_PASSWORD", true),
];

pub fn invalid(message: &'static str) -> cot::Error {
    io::Error::new(io::ErrorKind::InvalidInput, message).into()
}

impl Mode {
    pub fn load() -> cot::Result<Self> {
        match env::var("HELPDESK_MODE").as_deref() {
            Ok("demo") => Ok(Self::Demo),
            Ok("configured") => {
                if DEMO_ACCOUNTS
                    .iter()
                    .any(|(_, variable, _)| env::var_os(variable).is_some())
                {
                    return Err(invalid(
                        "Demo password variables are forbidden in configured mode",
                    ));
                }
                Ok(Self::Configured)
            }
            _ => Err(invalid(
                "Set HELPDESK_MODE explicitly to demo or configured",
            )),
        }
    }

    pub fn database_url(self) -> cot::Result<String> {
        let Some(path) = env::var_os("HELPDESK_DB_FILE") else {
            return match self {
                Self::Demo => Ok("sqlite://helpdesk.sqlite3?mode=rwc".into()),
                Self::Configured => Err(invalid("Configured mode requires HELPDESK_DB_FILE")),
            };
        };
        let path = absolute_file_path(&path)?;
        let access = match self {
            Self::Demo => "rwc",
            Self::Configured if Path::new(path).is_file() => "rw",
            Self::Configured => return Err(invalid("Configured SQLite file must already exist")),
        };
        Ok(format!("sqlite://{path}?mode={access}"))
    }
}

pub(crate) fn absolute_file_path(path: &std::ffi::OsStr) -> cot::Result<&str> {
    let path = path
        .to_str()
        .ok_or_else(|| invalid("HELPDESK_DB_FILE must be a UTF-8 path"))?;
    // Restrict path segments to avoid SQLite URL delimiters or ambiguous path normalization.
    if !path.starts_with('/')
        || path[1..].split('/').any(|part| {
            part.is_empty()
                || matches!(part, "." | "..")
                || !part
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'-' | b'_'))
        })
    {
        return Err(invalid(
            "HELPDESK_DB_FILE must be an absolute, normalized SQLite file path",
        ));
    }
    Ok(path)
}
