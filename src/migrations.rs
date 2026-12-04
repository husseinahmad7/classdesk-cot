//! List of migrations for the current app.
pub mod m_0001_initial;
pub mod m_0002_quiz_schema;

pub const MIGRATIONS: &[&::cot::db::migrations::SyncDynMigration] =
    &[&m_0001_initial::Migration, &m_0002_quiz_schema::QuizSchema];
