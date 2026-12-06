//! Migrations shipped with a new standalone app.
pub mod m_0001_initial;

pub const MIGRATIONS: &[&::cot::db::migrations::SyncDynMigration] =
    &[&m_0001_initial::Migration];
